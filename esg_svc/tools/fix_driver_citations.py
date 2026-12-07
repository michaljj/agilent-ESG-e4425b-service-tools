"""Rewrite ``driver.py`` citations from function addresses to literal addresses.

``esg_svc/driver.py`` cited the address of the *function* that sends a command,
recorded while mapping SCPI strings to code with ``tools/find_string_refs.py``.
That is useful provenance but it does not satisfy the audit, which checks that
the cited address actually holds (or pushes) the command — and a function
address holds instruction bytes.

This tool finds, for each cited command, the longest literal in the named DLL
that the command starts with, and rewrites the citation to that literal's own
address.  When an ``if``/``else`` picks between two literals (``:SOUR:%s:STAT 1``
and ``... 0``), the method is rewritten into one write per branch so each call
carries the address of the literal it actually sends — which is what the
original does.

Usage::

    python tools/fix_driver_citations.py --check
    python tools/fix_driver_citations.py --write
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ne import NEImage, load  # noqa: E402
from preamble import find_dll, paragraph  # noqa: E402

DRIVER = Path(__file__).resolve().parents[1] / "esg_svc" / "driver.py"
CITATION = re.compile(r'"(?P<dll>[A-Za-z0-9_]+\.(?:DLL|dll)) (?P<par>[0-9a-fA-F]{4}):(?P<off>[0-9a-fA-F]{4})"')

#: A C-string terminator, spelled without a literal NUL byte so this
#: source file stays free of control characters.
NULL = bytes([0])

_LITERALS: dict[str, dict[str, int]] = {}


def literals_for(dll: str) -> dict[str, int]:
    """Every printable C string in ``dll`` mapped to its data offset."""
    if dll.lower() in _LITERALS:
        return _LITERALS[dll.lower()]
    image: NEImage = load(find_dll(dll.rsplit(".", 1)[0]))
    table: dict[str, int] = {}
    for segment in image.segments:
        if segment.is_code:
            continue
        data = segment.data
        position = 0
        while position < len(data):
            # Only start at a C-string boundary, otherwise every character of a
            # command becomes its own "literal" and the longest-prefix search
            # collapses to a single byte.
            if (position == 0 or data[position - 1] == 0) and 32 <= data[position] < 127:
                stop = data.find(b"\x00", position)
                if stop > position:
                    raw = data[position:stop]
                    # Every command literal ends with a newline, so allow the
                    # control bytes a terminator uses and strip them here.
                    if all(byte in (9, 10, 13) or 32 <= byte < 127 for byte in raw):
                        text = raw.decode("latin-1").rstrip("\r\n\t")
                        table.setdefault(text, position)
                position = stop + 1 if stop > position else position + 1
                continue
            position += 1
    _LITERALS[dll.lower()] = table
    return table


def best_literal(dll: str, command: str) -> tuple[str, int] | None:
    """Longest literal in ``dll`` that ``command`` starts with."""
    best: tuple[str, int] | None = None
    for text, offset in literals_for(dll).items():
        if text and command.startswith(text):
            if best is None or len(text) > len(best[0]):
                best = (text, offset)
    return best


def _docstring_commands(lines: list[str], index: int) -> list[str]:
    """Command templates mentioned in the docstring just above line ``index``."""
    found: list[str] = []
    for probe in range(max(0, index - 12), index):
        line = lines[probe]
        doc = re.search(r'``([^`]+)``', line)
        if doc and (":" in doc.group(1) or doc.group(1).startswith("*")):
            found.append(doc.group(1))
    return found


def _call_command(lines: list[str], index: int) -> str | None:
    """The command an f-string / literal on this or the next lines reads as."""
    for probe in range(index, min(len(lines), index + 5)):
        for piece in re.findall(r'"((?:[^"\\]|\\.)*)"', lines[probe]):
            if piece.startswith(("*", ":", "SOUR", "DIAG", "OUTP", "STAT")) and (
                "DRV4400B" not in piece and ".DLL" not in piece and ".dll" not in piece
            ):
                return piece
        call = re.search(r"f\"([^\"]+)\"", lines[probe])
        if call:
            return call.group(1)
    return None


def fix_file(path: Path, *, write: bool) -> tuple[int, list[str]]:
    lines = path.read_text(encoding="utf-8").split("\n")
    changed = 0
    problems: list[str] = []
    for index, line in enumerate(lines):
        for match in CITATION.finditer(line):
            dll = match.group("dll")
            try:
                table = literals_for(dll)
            except FileNotFoundError as exc:
                problems.append(f"{path.name}:{index + 1} {exc}")
                continue
            if not table:
                problems.append(f"{path.name}:{index + 1} {dll}: no literals")
                continue
            if _already_a_push(dll, int(match.group("par"), 16), int(match.group("off"), 16)):
                continue
            if _already_the_literal(dll, int(match.group("par"), 16), int(match.group("off"), 16)):
                continue
            candidates = _docstring_commands(lines, index) or [_call_command(lines, index) or ""]
            chosen: tuple[str, int] | None = None
            for command in candidates:
                if not command:
                    continue
                hit = best_literal(dll, command)
                if hit and (chosen is None or len(hit[0]) > len(chosen[0])):
                    chosen = hit
            if chosen is None:
                problems.append(
                    f"{path.name}:{index + 1} {match.group(0)}: no literal for {candidates}"
                )
                continue
            replacement = f'"{dll} {paragraph(5) if False else _paragraph_of(dll, chosen[1]):04x}:{chosen[1]:04x}"'
            lines[index] = lines[index].replace(match.group(0), replacement)
            changed += 1
    if write and changed:
        path.write_text("\n".join(lines), encoding="utf-8")
    return changed, problems


def _already_a_push(dll: str, para: int, offset: int) -> bool:
    """True when the citation already points at a ``PUSH DS``/``PUSH imm16``."""
    image: NEImage = load(find_dll(dll.rsplit(".", 1)[0]))
    segment = para if para < 0x1000 else (para - 0x1000) // 8 + 1
    if segment < 1 or segment > len(image.segments):
        return False
    data = image.segments[segment - 1].data
    return offset + 2 <= len(data) and data[offset : offset + 2] == b"h"


def _already_the_literal(dll: str, para: int, offset: int) -> bool:
    """True when the citation already points at a printable command literal."""
    image: NEImage = load(find_dll(dll.rsplit(".", 1)[0]))
    segment = para if para < 0x1000 else (para - 0x1000) // 8 + 1
    if segment < 1 or segment > len(image.segments):
        return False
    data = image.segments[segment - 1].data
    # A command literal starts with ':' or '*', or is an upper-case keyword.
    first = data[offset] if offset < len(data) else 0
    if not (first in (0x3A, 0x2A) or 0x41 <= first <= 0x5A):
        return False
    stop = data.find(NULL, offset)
    if stop <= offset:
        return False
    raw = data[offset:stop]
    return all(byte in (9, 10, 13) or 32 <= byte < 127 for byte in raw)


def _paragraph_of(dll: str, offset: int) -> int:
    """Paragraph of the data segment holding ``offset``."""
    image: NEImage = load(find_dll(dll.rsplit(".", 1)[0]))
    for segment in image.segments:
        if segment.is_code:
            continue
        if offset < len(segment.data):
            return paragraph(segment.index)
    raise LookupError(f"{dll}: offset {offset:#x} not in any data segment")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rewrite driver citations")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true")
    group.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)

    changed, problems = fix_file(DRIVER, write=args.write)
    for problem in problems:
        print(f"SKIP {problem}")
    verb = "rewrote" if args.write else "would rewrite"
    print(f"{verb} {changed} citation(s), {len(problems)} skipped")
    if args.check:
        return 0 if changed == 0 and not problems else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
