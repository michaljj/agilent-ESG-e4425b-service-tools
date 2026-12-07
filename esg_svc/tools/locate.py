"""Find where a literal really lives and which instruction pushes it.

The audit proved that several ``source`` citations were derived from the wrong
DLL or written in the wrong coordinate system.  Guessing a replacement would be
worse than the bug, so this tool answers two questions from the bytes:

* which data segment offset holds the string, and
* which code offsets ``PUSH DS`` that offset (``1e 68 <off>``).

Both answers are reported raw so a citation can be rewritten only from them.

Usage::

    python tools/locate.py PHAR.DLL "FM:STATE OFF"
    python tools/locate.py --all            # every citation in the trace file
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit import paragraph_to_segment  # noqa: E402
from ne import NEImage, load  # noqa: E402

HP_SVC = Path(__file__).resolve().parents[2] / "HP_SVC"
TRACE = Path(__file__).resolve().parents[1] / "re" / "expected_traces.json"

SEARCH_DIRS = ("ESG_APDP/Perf", "ESG_APDP/Adj", "DRIVERS", "BIN", ".")
_CACHE: dict[str, NEImage] = {}


def find_dll(name: str) -> Path:
    wanted = name.lower()
    for directory in SEARCH_DIRS:
        base = HP_SVC / directory
        if not base.is_dir():
            continue
        for candidate in base.iterdir():
            if candidate.is_file() and candidate.name.lower() == wanted:
                return candidate
    raise FileNotFoundError(f"{name}: not found under {HP_SVC}")


def image_for(dll: str) -> NEImage:
    key = dll.lower()
    if key not in _CACHE:
        _CACHE[key] = load(find_dll(dll))
    return _CACHE[key]


def find_strings(image: NEImage, text: str) -> list[tuple[int, int]]:
    """Every ``(ne_segment, data_offset)`` holding ``text`` as a C string."""
    needle = text.encode("latin-1")
    hits: list[tuple[int, int]] = []
    for segment in image.segments:
        data = segment.data
        start = 0
        while True:
            at = data.find(needle, start)
            if at < 0:
                break
            # Require a NUL immediately after so a longer string is not matched.
            end = at + len(needle)
            if end < len(data) and data[end] == 0:
                hits.append((segment.index, at))
            start = at + 1
    return hits


def find_pushes(image: NEImage, data_segment: int, offset: int) -> list[tuple[int, int]]:
    """Every ``(code_segment, code_offset)`` of ``PUSH DS`` / ``PUSH imm16``.

    The immediate is compared as ``offset & 0xFFFF`` because a Borland far
    pointer is a segment immediate plus this 16-bit offset; a false positive
    from an unrelated constant is possible, so the caller must read the
    surrounding code before trusting a hit.
    """
    pattern = b"\x1e\x68" + (offset & 0xFFFF).to_bytes(2, "little")
    hits: list[tuple[int, int]] = []
    for segment in image.segments:
        if not segment.is_code:
            continue
        data = segment.data
        start = 0
        while True:
            at = data.find(pattern, start)
            if at < 0:
                break
            hits.append((segment.index, at))
            start = at + 1
    return hits


def as_source(dll: str, ne_segment: int, offset: int) -> str:
    """Render a citation in Ghidra's coordinate system.

    Ghidra addresses these NE programs by paragraph, not by NE segment index,
    so a source string is ``<dll> <paragraph>:<offset>`` where the paragraph is
    ``0x1000 + (ne_segment - 1) * 8``.
    """
    paragraph = 0x1000 + (ne_segment - 1) * 8
    return f"{dll} {paragraph:04x}:{offset:04x}"


def locate(dll: str, text: str, *, show_pushes: bool = True) -> dict:
    image = image_for(dll)
    strings = find_strings(image, text)
    pushes: list[tuple[int, int, int]] = []
    if show_pushes:
        for segment, offset in strings:
            for code_segment, code_offset in find_pushes(image, segment, offset):
                pushes.append((segment, code_segment, code_offset))
    return {
        "dll": dll,
        "text": text,
        "strings": [
            {
                "ne_segment": segment,
                "offset": offset,
                "source": as_source(dll, segment, offset),
            }
            for segment, offset in strings
        ],
        "pushes": [
            {
                "data_segment": segment,
                "code_segment": code_segment,
                "code_offset": code_offset,
                "source": as_source(dll, code_segment, code_offset),
            }
            for segment, code_segment, code_offset in pushes
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Locate a literal and the code pushing it")
    parser.add_argument("dll", nargs="?", help="binary name, e.g. PHAR.DLL")
    parser.add_argument("text", nargs="?", help="literal to locate")
    parser.add_argument("--all", action="store_true", help="verify every trace citation")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    if args.all:
        return _verify_all(args.json)

    if not args.dll or args.text is None:
        parser.error("give a DLL and a literal, or --all")

    result = locate(args.dll, args.text)
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    if not result["strings"]:
        print(f"{args.dll}: {args.text!r} not found as a C string")
        return 1
    for hit in result["strings"]:
        print(f"string  {hit['source']}")
    if not result["pushes"]:
        print("no PUSH DS of that offset in code")
    for hit in result["pushes"]:
        print(f"push    {hit['source']}  (data segment {hit['data_segment']})")
    return 0


def _verify_all(as_json: bool) -> int:
    """Check every citation in the trace file and propose a correct one."""
    trace = json.loads(TRACE.read_text(encoding="utf-8"))
    seen: dict[tuple[str, str], dict] = {}
    for entries in trace.values():
        for entry in entries:
            text = entry.get("text", "")
            source = entry.get("source") or ""
            parts = source.split()
            if len(parts) != 2 or ":" not in parts[1]:
                continue
            dll, address = parts
            key = (dll, text)
            if key in seen:
                continue
            seen[key] = locate(dll, text)

    report = []
    for (dll, text), result in sorted(seen.items()):
        report.append(
            {
                "dll": dll,
                "text": text,
                "found": bool(result["strings"]),
                "strings": [s["source"] for s in result["strings"]],
                "pushes": [p["source"] for p in result["pushes"]],
            }
        )
    missing = [r for r in report if not r["found"]]

    if as_json:
        print(json.dumps({"total": len(report), "missing": missing, "all": report}, indent=2))
    else:
        for row in report:
            if row["found"]:
                continue
            print(f"MISSING {row['dll']:<16} {row['text']!r}")
        print(f"\n{len(report)} distinct citations, {len(missing)} not found in the cited DLL")
    return 0 if not missing else 1


if __name__ == "__main__":
    raise SystemExit(main())
