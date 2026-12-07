"""Find which code references each string, without Ghidra.

In 16-bit Borland code a string in a data segment is loaded with
``PUSH imm16`` (opcode 0x68) where the immediate is the *segment-relative*
offset of the string.  Scanning code segments for ``68 xx xx`` and matching
the immediate against the string table therefore recovers, for every string,
the code offsets that reference it.

This is a heuristic: it can produce false positives when an unrelated 16-bit
constant happens to equal a string offset, and it misses references made
through a register or a relocation.  It is used to *locate* candidate code,
which is then confirmed by reading the surrounding bytes.  It never claims a
reference is real on its own.

Usage::

    python tools/find_string_refs.py PAMACCY
    python tools/find_string_refs.py --all
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from pathlib import Path

import ne

ROOT = Path(__file__).resolve().parent.parent
RE = ROOT / "re"
HP_SVC = ROOT.parent / "HP_SVC"

TEST_DLLS = [
    "PFMACCY", "PFMDIST", "PAMACCY", "PAMDIST", "PPMACCY", "PPMDIS",
    "PFMFRSP", "PAMFRSP", "PPMFRSP", "PDCFM", "PHAR", "PNHAR",
    "PPLA_VSA", "PPLS", "PRSEFALL", "PSAMYO", "PFRACN", "UABUS",
]
ADJ_DLLS = [
    "AABUSCAL", "APRETUNE", "AVCOBIAS", "AINTSRC", "AKVFRQ", "ATBASE",
    "AFMOFS", "AFMPATH", "AFMBNDOF", "AFMINV", "AFMRTO", "AMDSRCGN",
    "AFMLORTE", "AYOFREQ", "ADCFM", "ALFOUT", "APKDET", "AAUDPTH",
    "ABRSTMD", "AVBLOMX", "AGAIN", "ALNFGAIN", "AALCBIAS", "AALCADJ",
    "APLA_VSA", "ALVLMTR", "AALCFLT", "AAMGN",
]

#: A Borland far prologue: INC BP / PUSH BP / MOV BP,SP
PROLOGUE = b"\x45\x55\x8b\xec"


def dll_path(name: str) -> Path:
    for sub in ("ESG_APDP/Perf", "ESG_APDP/Adj", "DRIVERS", "BIN", ""):
        for ext in (".DLL", ".dll", ".exe"):
            p = HP_SVC / sub / f"{name}{ext}" if sub else HP_SVC / f"{name}{ext}"
            if p.exists():
                return p
    raise FileNotFoundError(name)


def load_strings(name: str) -> list[tuple[int, int, str]]:
    """Return (segment, offset, text) for the DLL's string dump."""
    path = RE / f"{name.lower()}_strings.csv"
    if not path.exists():
        return []
    out = []
    for row in list(csv.reader(path.open(encoding="utf-8")))[1:]:
        out.append((int(row[1]), int(row[2]), row[3]))
    return out


def scan_pushes(img: ne.NEImage) -> dict[int, list[tuple[int, int]]]:
    """Map immediate value -> [(segment, offset)] of ``PUSH imm16`` sites."""
    hits: dict[int, list[tuple[int, int]]] = {}
    for seg in img.segments:
        if not seg.is_code:
            continue
        data = seg.data
        for i in range(len(data) - 2):
            if data[i] != 0x68:
                continue
            imm = data[i + 1] | (data[i + 2] << 8)
            hits.setdefault(imm, []).append((seg.index, i))
    return hits


def enclosing_function(img: ne.NEImage, seg_index: int, offset: int) -> int | None:
    """Walk backwards to the nearest Borland prologue in the same segment."""
    data = img.segment(seg_index).data
    limit = max(0, offset - 0x2000)
    for i in range(offset, limit, -1):
        if data[i : i + 4] == PROLOGUE:
            return i
    return None


def analyse(name: str) -> dict:
    img = ne.load(dll_path(name))
    strings = load_strings(name)
    pushes = scan_pushes(img)

    by_offset: dict[int, list[tuple[int, int]]] = {}
    for seg, off, text in strings:
        by_offset.setdefault(off, []).append((seg, text))

    refs = []
    for imm, sites in sorted(pushes.items()):
        if imm not in by_offset:
            continue
        for seg, text in by_offset[imm]:
            for code_seg, code_off in sites:
                fn = enclosing_function(img, code_seg, code_off)
                refs.append(
                    {
                        "text": text,
                        "string_segment": seg,
                        "string_offset": imm,
                        "code_segment": code_seg,
                        "code_offset": code_off,
                        "function_offset": fn,
                    }
                )
    refs.sort(key=lambda r: (r["code_segment"], r["code_offset"]))
    return {"dll": name, "refs": refs}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*")
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()

    names = args.names or (TEST_DLLS + ADJ_DLLS if args.all else [])
    if not names:
        ap.error("give a DLL name or --all")

    out = {}
    for name in names:
        try:
            out[name] = analyse(name)
        except FileNotFoundError:
            out[name] = {"dll": name, "error": "not found"}
        n = len(out[name].get("refs", []))
        print(f"{name:<12s} {n:>4d} string references")

    dest = RE / "string_refs.json"
    dest.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"\nwrote {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
