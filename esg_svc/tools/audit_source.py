"""Source-level provenance audit.

``tools/audit.py`` proves the citations that appear in a dry-run trace.  A dry
run cannot reach every command: a branch behind a measurement never runs without
a provider, so a citation for a command that never appears in a trace would go
unchecked.

This audit reads the Python source instead and checks every point where the
instrument transport is written to:

1. every call passes a ``source=`` citation — a command with no citation fails;
2. the citation resolves in the named binary, either to a ``PUSH DS``/``PUSH
   imm16`` site whose immediate is the command, or to the command's own bytes;
3. formatting specifiers are compared after normalisation, because the DLL
   builds ``%lf`` where the port has already formatted the number;
4. a command table (``SETUP_COMMANDS = (("cmd", "dll addr"), ...)``) is audited
   entry by entry, since the loop that sends it passes a variable.

Commands the original assembles with ``sprintf`` are the one legitimate
exception: they are listed in a class-level ``UNRESOLVED`` tuple and are never
emitted.  Those are reported separately so they stay visible.

Usage::

    python tools/audit_source.py            # human summary
    python tools/audit_source.py --json     # machine-readable
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit import FORMAT_RE, normalise, resolve_many  # noqa: E402

DEFAULT_PACKAGE = Path(__file__).resolve().parents[1] / "esg_svc"

#: Calls that send bytes to an instrument.
SENDERS = {"write", "query", "query_float"}

#: The attribute every instrument session is held under.  A bare ``.write``
#: would also match a log stream, a report file or the console.
INSTRUMENT = {"transport", "_transport"}

#: Citations chosen at run time from a table that is itself audited.  The
#: preamble sites are proved independently by ``tools/preamble.py``.
DYNAMIC_SOURCES = {
    "_pow_att", "_coup", "_pow_att_site", "_coup_site",
    "WRITE_SOURCE", "READ_SOURCE",
}

#: Files that only *define* a transport: the last mile to the hardware has no
#: binary to cite, and an abstract transport has no body at all.
TRANSPORT_FILES = {"base.py", "pyvisa_transport.py"}

#: Verdicts that count as proved.
PASSING = {"ok", "push", "format", "string", "multi", "dynamic"}


# ---------------------------------------------------------------------------
# AST helpers
# ---------------------------------------------------------------------------


def _keyword(call: ast.Call, name: str) -> ast.expr | None:
    for keyword in call.keywords:
        if keyword.arg == name:
            return keyword.value
    return None


def _literal_text(node: ast.expr | None) -> str | None:
    """Static text of a command argument.

    An f-string's interpolations become ``%s`` so the result can be compared
    with the DLL's ``printf`` format.
    """
    if node is None:
        return None
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        text = ""
        for part in node.values:
            if isinstance(part, ast.Constant):
                text += str(part.value)
            else:
                text += "%s"
        return text
    return None


def _assignments(body: list[ast.stmt]) -> dict[str, str]:
    """``NAME = "..."`` string assignments directly in ``body``."""
    found: dict[str, str] = {}
    for statement in body:
        target = None
        value = None
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target, value = statement.targets[0], statement.value
        elif isinstance(statement, ast.AnnAssign):
            target, value = statement.target, statement.value
        if isinstance(target, ast.Name) and isinstance(value, ast.Constant):
            if isinstance(value.value, str):
                found.setdefault(target.id, value.value)
    return found


def _constants_at(tree: ast.Module, lineno: int) -> dict[str, str]:
    """Constants visible at ``lineno``: innermost enclosing class, then module.

    The scope matters: ``FM_COUP_SOURCE`` is ``AFMPATH``'s ``DC`` site in one
    adjustment and ``AFMLORTE``'s ``AC`` site in another, so a module-wide map
    would attribute every class's call to whichever class was parsed first.
    """
    merged = _assignments(tree.body)
    best_span: int | None = None
    best: dict[str, str] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        start = node.lineno
        end = getattr(node, "end_lineno", start) or start
        if start <= lineno <= end:
            span = end - start
            if best_span is None or span < best_span:
                best, best_span = _assignments(node.body), span
    merged.update(best)
    return merged


def _source_text(tree: ast.Module, node: ast.expr | None, lineno: int) -> str | None:
    """Static text of a ``source=`` argument, including ``self.NAME``."""
    literal = _literal_text(node)
    if literal is not None:
        return literal
    constants = _constants_at(tree, lineno)
    if isinstance(node, ast.Attribute):
        return constants.get(node.attr)
    if isinstance(node, ast.Name):
        return constants.get(node.id)
    return None


def _command_text(tree: ast.Module, call: ast.Call, lineno: int) -> str | None:
    if not call.args:
        return None
    text = _literal_text(call.args[0])
    if text is not None:
        return text
    constants = _constants_at(tree, lineno)
    argument = call.args[0]
    if isinstance(argument, ast.Name):
        return constants.get(argument.id)
    if isinstance(argument, ast.Attribute):
        return constants.get(argument.attr)
    return None


def _calls(tree: ast.Module) -> list[tuple[ast.Call, int]]:
    """Every instrument send call with its line."""
    found: list[tuple[ast.Call, int]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Attribute) or func.attr not in SENDERS:
            continue
        receiver = func.value
        name = receiver.attr if isinstance(receiver, ast.Attribute) else getattr(receiver, "id", None)
        if name not in INSTRUMENT:
            continue
        found.append((node, node.lineno))
    return sorted(found, key=lambda pair: pair[1])


def _is_table_loop(call: ast.Call) -> bool:
    """True for ``for text, source in TABLE: transport.write(text, source=source)``."""
    if not call.args:
        return False
    first = call.args[0]
    source = _keyword(call, "source")
    if isinstance(first, ast.Name) and isinstance(source, ast.Name):
        return True
    if isinstance(first, ast.Attribute) and isinstance(source, ast.Attribute):
        return first.attr == source.attr
    return False


def _covers(literal: str, text: str) -> bool:
    """True when the port's template is the stored literal with fields filled in.

    ``APRETUNE.DLL`` stores one ``DIAG:BLOC:ABUS SMP_YO_PHSLK`` literal because it
    only ever sends that node, while the port takes the node as an argument.
    Matching the literal's fixed head and tail against the port's template proves
    the command family, which is the strongest claim the bytes support.
    """
    template = normalise(text)
    if "%s" not in template:
        return False
    head, _, tail = template.partition("%s")
    if not literal.startswith(head):
        return False
    if tail and not literal.endswith(tail.split("%s")[-1]):
        return False
    return True


# ---------------------------------------------------------------------------
# One call
# ---------------------------------------------------------------------------


def _check_many(text: str | None, citations: list, record: dict) -> dict:
    """A write carrying several commands: every cited literal must appear."""
    if text is None:
        record["verdict"] = "unknown-command"
        record["detail"] = "multi-address write with unreadable text"
        return record
    remaining = text
    for citation in citations:
        literal = citation.pushed or citation.literal or ""
        if not literal:
            record["verdict"] = "unresolved"
            record["detail"] = "one address holds no literal"
            return record
        position = remaining.find(literal)
        if position < 0:
            record["verdict"] = "mismatch"
            record["detail"] = f"{literal!r} is not in the emitted text"
            return record
        remaining = remaining[position + len(literal) :]
    record["verdict"] = "multi"
    record["detail"] = f"{len(citations)} literals, in order"
    return record


def _format_matches(fmt: str, text: str) -> bool:
    import re

    parts = FORMAT_RE.split(fmt)
    pattern = ""
    for position, part in enumerate(parts):
        pattern += re.escape(part)
        if position != len(parts) - 1:
            pattern += ".*?"
    return re.fullmatch(pattern, text, re.DOTALL) is not None


def check_call(tree: ast.Module, call: ast.Call, path: Path, line: int) -> dict:
    """Verify one send call's citation."""
    text = _command_text(tree, call, line)
    source_node = _keyword(call, "source")
    source = _source_text(tree, source_node, line)
    record = {
        "file": path.name,
        "line": line,
        "command": text,
        "source": source,
        "verdict": "ok",
        "detail": "",
    }
    if source_node is None:
        record["verdict"] = "uncited"
        record["detail"] = "no source= argument"
        return record
    name = source_node.attr if isinstance(source_node, ast.Attribute) else getattr(source_node, "id", "")
    if name in DYNAMIC_SOURCES:
        record["verdict"] = "dynamic"
        record["detail"] = "chosen at run time from an audited table"
        return record
    if source is None:
        record["verdict"] = "uncited"
        record["detail"] = "source= is not a citation"
        return record
    if text is None:
        record["verdict"] = "unknown-command"
        record["detail"] = "command text is not statically readable"
        return record

    citations = resolve_many(source)
    broken = [c for c in citations if c.error]
    if broken:
        record["verdict"] = "unresolved"
        record["detail"] = broken[0].error or ""
        return record
    if len(citations) > 1:
        return _check_many(text, citations, record)

    citation = citations[0]
    if citation.pushed is not None:
        pushed = citation.pushed
        if normalise(pushed) == normalise(text) or text.startswith(pushed):
            record["verdict"] = "push"
            record["detail"] = f"pushes {pushed!r}"
            return record
        if _covers(pushed, text):
            record["verdict"] = "push"
            record["detail"] = f"pushes {pushed!r}, port substitutes a field"
            return record
        if FORMAT_RE.search(pushed) and _format_matches(normalise(pushed), normalise(text)):
            record["verdict"] = "format"
            record["detail"] = f"pushes format {pushed!r}"
            return record
        record["verdict"] = "mismatch"
        record["detail"] = f"pushes {pushed!r}"
        return record

    literal = citation.literal or ""
    if normalise(literal) == normalise(text) or (literal and text.startswith(literal)):
        record["verdict"] = "string"
        return record
    if _covers(literal, text):
        record["verdict"] = "string"
        record["detail"] = f"holds {literal!r}, port substitutes a field"
        return record
    record["verdict"] = "mismatch"
    record["detail"] = f"binary holds {literal!r}"
    return record


# ---------------------------------------------------------------------------
# Command tables and UNRESOLVED lists
# ---------------------------------------------------------------------------


#: Tables whose commands are addressed to another instrument and are recorded for
#: reference only.  The port does not send them, so they carry no DUT citation.
RECORD_ONLY = {"ANALYSER_COMMANDS", "SCOPE_COMMANDS", "ete_commands"}


def _table_value(statement: ast.stmt) -> ast.expr | None:
    if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
        if isinstance(statement.value, (ast.Tuple, ast.List)):
            return statement.value
    if isinstance(statement, ast.AnnAssign) and isinstance(statement.value, (ast.Tuple, ast.List)):
        return statement.value
    return None


def _table_name(statement: ast.stmt) -> str:
    if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
        target = statement.targets[0]
    else:
        target = getattr(statement, "target", None)
    return getattr(target, "id", "") or getattr(target, "attr", "")


def tuple_tables(tree: ast.Module, path: Path) -> list[dict]:
    """Audit ``(("command", "dll addr"), ...)`` class tables entry by entry.

    The loop that sends such a table passes a variable, so the citation cannot be
    read at the call site; auditing the table covers the same commands.
    """
    records: list[dict] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        for statement in node.body:
            value = _table_value(statement)
            if value is None:
                continue
            name = _table_name(statement)
            if name in RECORD_ONLY:
                bare = [
                    element.value
                    for element in value.elts
                    if isinstance(element, ast.Constant) and isinstance(element.value, str)
                ]
                for text in bare:
                    records.append(
                        {
                            "file": path.name,
                            "line": statement.lineno,
                            "command": text,
                            "source": None,
                            "verdict": "recorded",
                            "detail": f"{node.name}.{name}: sent to another instrument, not the DUT",
                        }
                    )
                continue
            for element in value.elts:
                if not isinstance(element, (ast.Tuple, ast.List)) or len(element.elts) != 2:
                    continue
                text_node = element.elts[0]
                if not (isinstance(text_node, ast.Constant) and isinstance(text_node.value, str)):
                    continue
                source_node = element.elts[1]
                fake = ast.Call(
                    func=ast.Attribute(value=ast.Name(id="transport"), attr="write"),
                    args=[text_node],
                    keywords=[ast.keyword(arg="source", value=source_node)],
                )
                ast.copy_location(fake, text_node)
                record = check_call(tree, fake, path, statement.lineno)
                record["detail"] = f"{node.name}.{name}"
                records.append(record)
    return records


def unresolved_lists(tree: ast.Module) -> list[dict]:
    """Class-level ``UNRESOLVED`` tuples, so they stay visible."""
    out: list[dict] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        for statement in node.body:
            value = _table_value(statement)
            if value is None or _table_name(statement) != "UNRESOLVED":
                continue
            items = [
                element.value
                for element in value.elts
                if isinstance(element, ast.Constant) and isinstance(element.value, str)
            ]
            out.append({"class": node.name, "line": statement.lineno, "items": items})
    return out


# ---------------------------------------------------------------------------
# Package
# ---------------------------------------------------------------------------


def audit_package(root: Path) -> tuple[list[dict], list[dict]]:
    records: list[dict] = []
    unresolved: list[dict] = []
    for path in sorted(root.rglob("*.py")):
        if path.name in TRANSPORT_FILES:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except SyntaxError as exc:
            records.append(
                {
                    "file": path.name,
                    "line": exc.lineno or 0,
                    "command": None,
                    "source": None,
                    "verdict": "syntax-error",
                    "detail": str(exc),
                }
            )
            continue
        covered = {(r["command"], r["source"]) for r in tuple_tables(tree, path)}
        records.extend(tuple_tables(tree, path))
        for call, line in _calls(tree):
            if _is_table_loop(call):
                continue
            record = check_call(tree, call, path, line)
            if (record["command"], record["source"]) in covered:
                continue
            records.append(record)
        for group in unresolved_lists(tree):
            group["file"] = path.name
            unresolved.append(group)
    return records, unresolved


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit every send call's citation")
    parser.add_argument("--package", type=Path, default=DEFAULT_PACKAGE)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--fail-on", default="uncited,unresolved,mismatch,unknown-command,syntax-error")
    args = parser.parse_args(argv)

    records, unresolved = audit_package(args.package)
    failing = {v.strip() for v in args.fail_on.split(",") if v.strip()}
    bad = [r for r in records if r["verdict"] in failing]

    counts: dict[str, int] = {}
    for record in records:
        counts[record["verdict"]] = counts.get(record["verdict"], 0) + 1

    if args.json:
        print(
            json.dumps(
                {
                    "summary": dict(sorted(counts.items())),
                    "send_calls": len(records),
                    "failures": bad,
                    "unresolved_commands": unresolved,
                },
                indent=2,
            )
        )
        return 0 if not bad else 1

    for record in bad:
        print(f"FAIL {record['file']}:{record['line']} {record['verdict']} ({record['detail']})")
        print(f"     command {record['command']!r}")
        print(f"     source  {record['source']}")
    if bad:
        print()
    for verdict, count in sorted(counts.items()):
        print(f"{verdict:<16} {count}")
    print()
    print(f"{len(records)} citation(s), {len(bad)} failing")
    if unresolved:
        print()
        print("Not emitted because the original builds them with sprintf:")
        for group in unresolved:
            print(f"  {group['class']} ({group['file']}:{group['line']})")
            for item in group["items"]:
                print(f"    {item}")
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
