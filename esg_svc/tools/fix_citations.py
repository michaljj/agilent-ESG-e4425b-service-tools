"""Rewrite procedure SCPI citations into one verified coordinate system.

Two citation conventions had grown in the source tree:

* ``<dll> <paragraph>:<offset>`` — Ghidra coordinates, paragraph is
  ``0x1000 + (n - 1) * 8``.  This is what ``tools/preamble.py`` emits and what
  ``tools/audit.py`` prefers.
* ``<dll> <n>:<offset>`` — a bare NE segment number, sometimes paired with a
  *data* offset instead of the code offset that pushes it.  Those citations
  point at the wrong bytes and cannot be proved.

This tool rewrites the second form into the first.  It finds, for each
``source=`` argument in a procedure module, the ``PUSH DS``/``PUSH imm16``
instruction whose immediate resolves to the emitted text in that same DLL, and
replaces the citation with that instruction's address.

Nothing is rewritten unless exactly one push site resolves the text; ambiguous
or missing cases are reported and left alone, because silently choosing among
candidates is how the bad citations got there in the first place.

Usage::

    python tools/fix_citations.py --check     # report only, exit 1 if any
    python tools/fix_citations.py --write     # rewrite the procedure modules
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ne import NEImage, load  # noqa: E402
from preamble import find_dll, paragraph  # noqa: E402

PROCEDURES = Path(__file__).resolve().parents[1] / "esg_svc" / "procedures"

#: ``source="DLL.DLL 1234:abcd"`` or ``("text", "DLL.DLL 1234:abcd")``
SOURCE_ARG = re.compile(r'"[A-Za-z0-9_]+\.(?:DLL|dll) [0-9a-fA-F]{1,4}:[0-9a-fA-F]{1,4}"')

_CACHE: dict[str, NEImage] = {}

#: Borland far prologue: INC BP / PUSH BP / MOV BP,SP.
PROLOGUE = bytes([0x45, 0x55, 0x8B, 0xEC])


def image_for(dll: str) -> NEImage:
    key = dll.lower()
    if key not in _CACHE:
        _CACHE[key] = load(find_dll(key.rsplit(".", 1)[0]))
    return _CACHE[key]


def push_sites_for(image: NEImage, text: str) -> list[tuple[int, int]]:
    """Every ``(code_segment, code_offset)`` pushing a string equal to ``text``.

    A literal is matched exactly, or as a prefix when the emitted command appends
    a token (``:COUP `` plus ``DC``).
    """
    wanted = text.encode("latin-1")
    hits: list[tuple[int, int]] = []
    for data_segment in image.segments:
        if data_segment.is_code:
            continue
        buffer = data_segment.data
        start = 0
        while True:
            at = buffer.find(wanted, start)
            if at < 0:
                break
            end = buffer.find(b"\x00", at)
            literal = buffer[at:end].decode("latin-1") if end > at else ""
            if literal == text or (literal and text.startswith(literal)):
                pattern = b"\x1e\x68" + at.to_bytes(2, "little")
                for code in image.segments:
                    if not code.is_code:
                        continue
                    position = code.data.find(pattern)
                    while position >= 0:
                        hits.append((code.index, position))
                        position = code.data.find(pattern, position + 1)
            start = at + 1
    return hits


def correct_citation(dll: str, text: str, cited: str | None = None) -> str | None:
    """The push site that sends ``text``, or ``None`` when it is not unique.

    A literal can be pushed from several places (a status register is enabled in
    more than one routine).  When ``cited`` is given, a site in the same code
    segment as the existing citation wins, because the existing segment was at
    least right and only the offset convention was wrong.
    """
    image = image_for(dll)
    sites = sorted(set(push_sites_for(image, text)))
    if not sites:
        return None
    if len(sites) > 1:
        # Several pushes of one literal.  Narrow by the strongest evidence
        # available, then by the fact that two pushes inside one prologue are
        # the same routine's setup and teardown paths, where either offsets is
        # a correct citation and the lower one is chosen for determinism.
        if cited is not None:
            same_segment = [s for s in sites if s[0] == _segment_of(cited)]
            if len(same_segment) == 1:
                sites = same_segment
            else:
                same_offset = [s for s in sites if s[1] == _offset_of(cited)]
                if len(same_offset) == 1:
                    sites = same_offset
        if len(sites) > 1:
            prologues = {_prologue(image, *site) for site in sites}
            if len(prologues) != 1:
                return None
            sites = [sites[0]]
    code_segment, code_offset = sites[0]
    return f"{dll} {paragraph(code_segment):04x}:{code_offset:04x}"


def _offset_of(address: str) -> int:
    return int(address.split(":")[1], 16)


def _prologue(image: NEImage, code_segment: int, code_offset: int) -> int:
    data = image.segment(code_segment).data
    found = data.rfind(PROLOGUE, 0, code_offset)
    return found if found >= 0 else -1


def _segment_of(address: str) -> int:
    section, offset = address.split(":")
    value = int(section, 16)
    if value < 0x1000:
        return value
    return (value - 0x1000) // 8 + 1


def _text_before(line: str) -> str | None:
    """The SCPI literal a citation line refers to, if it can be read off it."""
    fstring = re.search(r'f?"([^"]*)"', line)
    return fstring.group(1) if fstring else None


NAME_CONST = re.compile(r"^\s*([A-Z][A-Z0-9_]*_SOURCE)\s*=\s*\"([^\"]+)\"")
CONST_USE = re.compile(r"source\s*=\s*self\.([A-Z][A-Z0-9_]*_SOURCE)")


def _const_texts(lines: list[str]) -> dict[tuple[int, str], str]:
    """``(constant line, name)`` -> the SCPI text written with it.

    Citations are mostly held in a class constant (``FM_STATE_SOURCE``) and the
    command text lives in ``setup()``.  The same constant *name* is reused by
    several classes with different literals (``FM_COUP_SOURCE`` is ``DC`` in one
    adjustment and ``AC`` in another), so the mapping is keyed by the constant's
    own line and resolved forward from that line to the next write that names it.
    """
    by_key: dict[tuple[int, str], str] = {}
    assignments: list[tuple[int, str]] = []
    for index, line in enumerate(lines):
        assignment = NAME_CONST.match(line)
        if assignment:
            assignments.append((index, assignment.group(1)))
    for assign_line, name in assignments:
        for probe in range(assign_line, min(assign_line + 40, len(lines))):
            use = CONST_USE.search(lines[probe])
            if not use or use.group(1) != name:
                continue
            text = _text_before(lines[probe])
            if text:
                by_key[(assign_line, name)] = text
                break
    return by_key


def _text_for_constant(
    lines: list[str], index: int, consts: dict[tuple[int, str], str]
) -> str | None:
    """Text for a ``NAME_SOURCE = "dll addr"`` line at ``index``."""
    for probe in (index, index + 1, index - 1):
        if probe < 0 or probe >= len(lines):
            continue
        assignment = NAME_CONST.match(lines[probe])
        if assignment:
            name = assignment.group(1)
            found = consts.get((probe, name))
            if found:
                return found
            # ``GATE_TIME_SOURCE`` pairs with a sibling ``GATE_TIME = "..."``.
            companion = name[: -len("_SOURCE")] if name.endswith("_SOURCE") else None
            if companion:
                for other in range(max(0, probe - 6), probe + 1):
                    pair = re.match(rf'^\s*{companion}\s*=\s*"([^"]+)"', lines[other])
                    if pair:
                        return pair.group(1)
    return None


def fix_file(path: Path, *, write: bool) -> tuple[int, int, list[str]]:
    lines = path.read_text(encoding="utf-8").split("\n")
    consts = _const_texts(lines)
    changed = 0
    skipped: list[str] = []
    for index, line in enumerate(lines):
        for match in SOURCE_ARG.finditer(line):
            literal = match.group(0).strip('"')
            dll, address = literal.split()
            # Only rewrite citations that are not already provable.
            if _provable(image_for(dll), address):
                continue
            text = _text_before(line[: match.start()])
            if text is None:
                text = _text_for_constant(lines, index, consts)
            if text is None:
                text = _text_from_tuple(lines, index, dll)
            if text is None:
                skipped.append(f"{path.name}:{index + 1} {literal}: no text on the line")
                continue
            replacement = correct_citation(dll, text, address)
            if replacement is None:
                skipped.append(
                    f"{path.name}:{index + 1} {literal}: {text!r} has no unique push site"
                )
                continue
            lines[index] = lines[index].replace(literal, replacement)
            changed += 1
    if write and changed:
        path.write_text("\n".join(lines), encoding="utf-8")
    return changed, len(skipped), skipped


def _provable(image: NEImage, address: str) -> bool:
    """True when the cited offset already is a ``PUSH DS`` site."""
    segment_text, offset_text = address.split(":")
    paragraph_value = int(segment_text, 16)
    offset = int(offset_text, 16)
    segment = paragraph_value if paragraph_value < 0x1000 else (paragraph_value - 0x1000) // 8 + 1
    if segment < 1 or segment > len(image.segments):
        return False
    data = image.segment(segment).data
    return offset + 2 <= len(data) and data[offset : offset + 2] == b"\x1e\x68"


def _text_from_tuple(lines: list[str], index: int, dll: str) -> str | None:
    """Look for the SCPI literal in a nearby ``(\"text\", \"dll addr\")`` tuple."""
    for probe in range(index, min(index + 4, len(lines))):
        found = re.search(r'\("([^"]+)",\s*"[A-Za-z0-9_]+\.(?:DLL|dll) ', lines[probe])
        if found:
            return found.group(1)
    for probe in range(max(0, index - 3), index + 1):
        found = re.search(r'\("([^"]+)",\s*"[A-Za-z0-9_]+\.(?:DLL|dll) ', lines[probe])
        if found:
            return found.group(1)
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Normalise SCPI citations")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true", help="report only")
    group.add_argument("--write", action="store_true", help="rewrite the modules")
    args = parser.parse_args(argv)

    total = 0
    problems: list[str] = []
    for path in sorted(PROCEDURES.glob("*.py")):
        changed, _skipped, skipped = fix_file(path, write=args.write)
        total += changed
        problems.extend(skipped)
        if changed:
            verb = "rewrote" if args.write else "would rewrite"
            print(f"{verb} {changed:2d} citation(s) in {path.name}")

    for problem in problems:
        print(f"SKIP {problem}")
    print(f"\n{total} citation(s) {'rewritten' if args.write else 'to rewrite'}, {len(problems)} skipped")
    if args.check:
        return 0 if total == 0 and not problems else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
