"""Extract printable strings from NE segments with Ghidra-compatible addresses.

Ghidra imports segment N at linear base (0x1000 + (N - 1) * 8) << 16, so a
string at segment 3 offset 0x1234 is reported as 1010:1234.  The 8-paragraph
stride is what Ghidra's NE loader uses; it is NOT one paragraph per segment.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import ne

PRINTABLE = re.compile(rb"[\x20-\x7e]{4,}")


def ghidra_addr(seg_index: int, offset: int) -> str:
    return f"{0x1000 + (seg_index - 1) * 8:04x}:{offset:04x}"


def extract(path: str | Path, min_len: int = 4):
    img = ne.load(path)
    out = []
    for seg in img.segments:
        for m in PRINTABLE.finditer(seg.data):
            s = m.group()
            if len(s) < min_len:
                continue
            out.append(
                (
                    ghidra_addr(seg.index, m.start()),
                    seg.index,
                    m.start(),
                    s.decode("latin-1"),
                )
            )
    return img, out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--min-len", type=int, default=4)
    ap.add_argument("--grep", default=None, help="case-insensitive substring filter")
    ap.add_argument("--csv", default=None, help="write CSV to this path")
    args = ap.parse_args()

    img, rows = extract(args.path, args.min_len)
    if args.grep:
        needle = args.grep.lower()
        rows = [r for r in rows if needle in r[3].lower()]

    if args.csv:
        import csv

        with open(args.csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["addr", "segment", "offset", "text"])
            w.writerows(rows)
        print(f"{len(rows)} strings -> {args.csv}")
        return

    for addr, seg, off, text in rows:
        print(f"{addr}  {text}")


if __name__ == "__main__":
    main()
