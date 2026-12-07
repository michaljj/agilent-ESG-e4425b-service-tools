"""Provenance audit.

Every command the port emits carries a ``source`` of the form
``"<DLL> <seg>:<offset>"``.  This tool proves each citation against the shipped
binary instead of trusting the comment:

1. load the NE image the citation names;
2. read the literal at that ``seg:offset``;
3. check that the emitted command text is consistent with it.

Two conventions are in use and both are proved from the bytes:

* ``push`` — the offset is a ``PUSH DS`` / ``PUSH imm16`` instruction
  (``1e 68 <imm16>``) and ``imm16`` resolves to the command in the same DLL's
  data segments.  This is the preferred citation because it proves the command
  is actually sent, not merely that the text exists somewhere in the file.
* ``string`` — the offset itself holds the command bytes, for cases where the
  push site could not be isolated.

A ``string`` citation that resolves through a ``printf`` format rather than the
finished bytes is reported as ``format``: the format's literal parts must
appear in the command, in order.

A citation that cannot be resolved is a failure, not a warning.  The audit's
whole point is that a wrong address on an expensive instrument is a bug.

Ghidra segment numbering is ``0x1000 + (n - 1) * 8``; the ``seg`` in a source
string is that paragraph value, so ``1000`` is NE segment 1 and ``1020`` is
NE segment 5.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ne import NEImage, load  # noqa: E402

HP_SVC = Path(__file__).resolve().parents[2] / "HP_SVC"

SOURCE_RE = re.compile(r"^(?P<dll>[A-Za-z0-9_.-]+)\s+(?P<seg>[0-9a-fA-F]{4}):(?P<off>[0-9a-fA-F]{4})$")

#: Format specifiers that may appear in a recovered format string.
FORMAT_RE = re.compile(r"%[-+ #0]*[0-9]*(?:\.[0-9]+)?(?:l|lh|h)?[diouxXeEfgGscp]")

#: Terminators a stored command carries but the emitted text never does.
STRIP = chr(13) + chr(10) + chr(9)


def paragraph_to_segment(paragraph: int) -> int:
    """Invert Ghidra's NE placement: paragraph -> NE segment index.

    Values below ``0x1000`` are accepted as a bare NE segment number, which is
    the other citation style this repository grew.  Both are unambiguous and
    both are checked; the audit reports which one it read so a citation can be
    normalised later without guessing.
    """
    if paragraph < 0x1000:
        return paragraph
    return (paragraph - 0x1000) // 8 + 1


def find_dll(name: str) -> Path:
    """Locate a shipped binary by name, case-insensitively."""
    wanted = name.lower()
    for directory in ("ESG_APDP/Perf", "ESG_APDP/Adj", "DRIVERS", "BIN", "."):
        base = HP_SVC / directory
        if not base.is_dir():
            continue
        for candidate in base.iterdir():
            if candidate.is_file() and candidate.name.lower() == wanted:
                return candidate
    raise FileNotFoundError(f"{name}: not found under {HP_SVC}")


@dataclass
class Citation:
    """One ``source`` string, resolved against the binary."""

    dll: str
    paragraph: int
    offset: int
    #: Bytes from the offset up to the terminating NUL.
    literal: str | None = None
    error: str | None = None
    #: Set when the offset is a ``PUSH DS``/``PUSH imm16`` instruction: the
    #: string that immediate resolves to.
    pushed: str | None = None

    @property
    def segment(self) -> int:
        return paragraph_to_segment(self.paragraph)

    def render(self) -> str:
        return f"{self.dll} {self.paragraph:04x}:{self.offset:04x}"


_CACHE: dict[str, NEImage] = {}


def image_for(dll: str) -> NEImage:
    key = dll.lower()
    if key not in _CACHE:
        _CACHE[key] = load(find_dll(dll))
    return _CACHE[key]


#: Any printf conversion, which the port may render itself instead.
_SPEC = re.compile(r"%[-+ #0]*[0-9]*(?:\.[0-9]+)?(?:l|lh|h)?[diouxXeEfgGscp]")


def normalise(text: str) -> str:
    """Collapse every formatting specifier to one placeholder.

    The DLL builds a command with ``printf`` (``%lf``, ``%d``); the port builds
    the same text in Python (``%s`` for an already-formatted number).  The bytes
    on the wire are the same command, so the specifier itself carries no
    meaning for provenance.
    """
    return _SPEC.sub("%s", text)


def _decode_literal(raw: bytes) -> str:
    """Decode a stored command, dropping the terminator it is stored with.

    Every command literal in these DLLs ends with a newline because it is handed
    straight to the send helper; the emitted text never contains one, because the
    transport appends it.
    """
    return raw.decode("latin-1").rstrip(STRIP)



def resolve_many(source: str) -> list[Citation]:
    """Resolve a citation naming one or more addresses.

    One write can carry two commands joined on the wire (the latch write sends
    ``DIAG:LATCH:SEL ...;`` and ``DIAG:LATCH:VAL n;`` in a single send), and each
    half is pushed from its own address.  ``"dll 1234:5678+9abc"`` names both.
    """
    head, _, tail = source.strip().partition("+")
    if not tail:
        return [resolve(head)]
    match = SOURCE_RE.match(head.strip())
    if not match:
        return [Citation("", 0, 0, error=f"unparseable source {source!r}")]
    second = f"{match.group('dll')} {match.group('seg')}:{tail.strip()}"
    return [resolve(head.strip()), resolve(second)]


def resolve(source: str) -> Citation:
    """Read the C string a source string points at."""
    match = SOURCE_RE.match(source.strip())
    if not match:
        return Citation("", 0, 0, error=f"unparseable source {source!r}")
    dll = match.group("dll")
    paragraph = int(match.group("seg"), 16)
    offset = int(match.group("off"), 16)
    citation = Citation(dll=dll, paragraph=paragraph, offset=offset)
    try:
        image = image_for(dll)
    except FileNotFoundError as exc:
        citation.error = str(exc)
        return citation
    try:
        segment = paragraph_to_segment(paragraph)
        if segment < 1 or segment > len(image.segments):
            citation.error = (
                f"paragraph {paragraph:04x} maps to segment {segment}, "
                f"outside 1..{len(image.segments)}"
            )
            return citation
        data = image.seg_bytes(segment)
    except Exception as exc:  # noqa: BLE001 - reported per citation
        citation.error = f"{type(exc).__name__}: {exc}"
        return citation
    if offset >= len(data):
        citation.error = f"offset {offset:04x} outside segment {segment} ({len(data):#x} bytes)"
        return citation
    # A ``PUSH DS`` / ``PUSH imm16`` at the cited offset resolves through the
    if data[offset : offset + 2] == b"\x1e\x68" and offset + 4 <= len(data):
        immediate = int.from_bytes(data[offset + 2 : offset + 4], "little")
        for other in image.segments:
            if other.is_code or immediate >= len(other.data):
                continue
            stop = other.data.find(b"\x00", immediate)
            if stop > immediate:
                # Command literals carry their terminator; the emitted text
                # never does, because the transport appends it.
                citation.pushed = _decode_literal(other.data[immediate:stop])
                return citation

    end = data.find(b"\x00", offset)
    if end < 0:
        citation.error = "no terminator before the end of the segment"
        return citation
    citation.literal = _decode_literal(data[offset:end])
    return citation


@dataclass
class AuditItem:
    """One emitted command and the verdict on its citation."""

    procedure: str
    index: int
    direction: str
    text: str
    source: str | None
    verdict: str
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.verdict in ("literal", "format", "prefix", "push")


def _format_matches(fmt: str, text: str) -> bool:
    """True when ``text`` could have been produced by ``fmt``.

    The literal parts of the format must appear in order; the specifiers may
    stand for anything.  Anchored at both ends so an unrelated command that
    merely shares a word does not pass.
    """
    parts = FORMAT_RE.split(fmt)
    pattern = ""
    for position, part in enumerate(parts):
        pattern += re.escape(part)
        if position != len(parts) - 1:
            pattern += ".*?"
    return re.fullmatch(pattern, text, re.DOTALL) is not None


def audit_trace(
    procedure: str, entries: list[dict], *, allow_prefix: bool = True
) -> list[AuditItem]:
    """Audit every entry of one procedure's expected trace."""
    items: list[AuditItem] = []
    for entry in entries:
        text = str(entry.get("text", ""))
        source = entry.get("source")
        if source is None:
            items.append(
                AuditItem(
                    procedure, entry.get("index", -1), entry.get("direction", ""),
                    text, None, "uncited", "no source recorded",
                )
            )
            continue
        citation = resolve(str(source))
        if citation.error:
            items.append(
                AuditItem(
                    procedure, entry.get("index", -1), entry.get("direction", ""),
                    text, str(source), "unresolved", citation.error,
                )
            )
            continue
        if citation.pushed is not None:
            pushed = citation.pushed
            if pushed == text:
                items.append(
                    AuditItem(
                        procedure, entry.get("index", -1), entry.get("direction", ""),
                        text, str(source), "push", f"pushes {pushed!r}",
                    )
                )
                continue
            if text.startswith(pushed):
                items.append(
                    AuditItem(
                        procedure, entry.get("index", -1), entry.get("direction", ""),
                        text, str(source), "prefix",
                        f"pushes {pushed!r}, token appended",
                    )
                )
                continue
            if FORMAT_RE.search(pushed) and _format_matches(normalise(pushed), normalise(text)):
                items.append(
                    AuditItem(
                        procedure, entry.get("index", -1), entry.get("direction", ""),
                        text, str(source), "format",
                        f"pushes format {pushed!r}",
                    )
                )
                continue
            items.append(
                AuditItem(
                    procedure, entry.get("index", -1), entry.get("direction", ""),
                    text, str(source), "mismatch", f"pushes {pushed!r}",
                )
            )
            continue

        literal = citation.literal or ""
        if literal == text:
            verdict, detail = "literal", ""
        elif FORMAT_RE.search(literal) and _format_matches(literal, text):
            verdict, detail = "format", f"expanded from {literal!r}"
        elif allow_prefix and literal and text.startswith(literal):
            verdict, detail = "prefix", f"literal part {literal!r}"
        else:
            verdict = "mismatch"
            detail = f"binary holds {literal!r}"
        items.append(
            AuditItem(
                procedure, entry.get("index", -1), entry.get("direction", ""),
                text, str(source), verdict, detail,
            )
        )
    return items


def audit_file(path: Path) -> list[AuditItem]:
    """Audit a ``trace-all`` JSON file."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    items: list[AuditItem] = []
    for procedure, entries in payload.items():
        if entries and "error" in entries[0]:
            items.append(
                AuditItem(
                    procedure, -1, "", "", None, "error",
                    str(entries[0]["error"]),
                )
            )
            continue
        items.extend(audit_trace(procedure, entries))
    return items


def summarise(items: list[AuditItem]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in items:
        counts[item.verdict] = counts.get(item.verdict, 0) + 1
    return dict(sorted(counts.items()))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit SCPI provenance against the binaries")
    parser.add_argument(
        "trace",
        nargs="?",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "re" / "expected_traces.json",
        help="trace-all JSON file",
    )
    parser.add_argument("--json", action="store_true", help="emit machine-readable results")
    parser.add_argument(
        "--fail-on",
        default="unresolved,mismatch,uncited,error",
        help="comma-separated verdicts that make the audit fail",
    )
    parser.add_argument(
        "--show-ok", action="store_true", help="also print the passing citations"
    )
    args = parser.parse_args(argv)

    items = audit_file(args.trace)
    failing = {v.strip() for v in args.fail_on.split(",") if v.strip()}
    bad = [i for i in items if i.verdict in failing]

    if args.json:
        print(
            json.dumps(
                {
                    "summary": summarise(items),
                    "failures": [
                        {
                            "procedure": i.procedure,
                            "index": i.index,
                            "text": i.text,
                            "source": i.source,
                            "verdict": i.verdict,
                            "detail": i.detail,
                        }
                        for i in bad
                    ],
                },
                indent=2,
            )
        )
    else:
        for item in items:
            if item.ok and not args.show_ok:
                continue
            mark = "ok  " if item.ok else "FAIL"
            print(f"{mark} {item.procedure:<10} {item.index:3d} {item.verdict:<10} {item.text}")
            print(f"     source {item.source}  {item.detail}")
        print()
        for verdict, count in summarise(items).items():
            print(f"{verdict:<12} {count}")
        print(f"\n{len(items)} citations, {len(bad)} failing")
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
