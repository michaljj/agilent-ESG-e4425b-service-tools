"""Extract the SCPI surface of every E4425B procedure DLL.

For each DLL this reports:

* every SCPI-looking string with its address,
* every datapoint ACTION/NODE name the DLL compares against (the strings that
  ``FUN_*_049c``-style mappers ``_stricmp``), and
* the datapack column names the DLL knows.

The point is to bound the work: a procedure's SCPI surface is the set of
strings it can emit, and its ACTION surface is the set of names it can
dispatch on.  Anything not in these sets cannot be part of the port.

Usage::

    python tools/extract_surface.py            # all E4425B DLLs
    python tools/extract_surface.py PHAR       # one
"""

from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RE = ROOT / "re"
HP_SVC = ROOT.parent / "HP_SVC"

#: The 18 performance-test DLLs and 28 adjustment DLLs for E4425B.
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

#: A string is SCPI if it starts with ':' or '*' and looks like a command.
SCPI_RE = re.compile(r"^[:*][A-Za-z][A-Za-z0-9:_.*?%\[\] ]*$")

#: Datapoint ACTION/NODE names are upper-case with underscores or digits.
NAME_RE = re.compile(r"^[A-Z][A-Z0-9_+./-]{2,30}$")

#: Datapack column names end with '$' or are a known bare column.
COLUMN_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_$()/ .]{1,30}$")


def strings_csv(name: str) -> Path:
    return RE / f"{name.lower()}_strings.csv"


def load_strings(name: str) -> list[tuple[str, str, int, str]]:
    path = strings_csv(name)
    if not path.exists():
        return []
    rows = list(csv.reader(path.open(encoding="utf-8")))[1:]
    return [(r[0], r[1], int(r[2]), r[3]) for r in rows]


def classify(rows):
    scpi, names, columns = [], [], []
    for addr, seg, off, text in rows:
        if SCPI_RE.match(text):
            scpi.append({"address": addr, "text": text})
        elif NAME_RE.match(text):
            names.append({"address": addr, "text": text})
        elif COLUMN_RE.match(text) and ("$" in text or text.isupper()):
            columns.append({"address": addr, "text": text})
    return scpi, names, columns


def main(argv: list[str]) -> int:
    wanted = [a.upper() for a in argv[1:]] or (TEST_DLLS + ADJ_DLLS)
    out = {}
    for name in wanted:
        rows = load_strings(name)
        if not rows:
            out[name] = {"error": "no string dump; run tools/strings.py first"}
            continue
        scpi, names, columns = classify(rows)
        out[name] = {
            "string_count": len(rows),
            "scpi": scpi,
            "scpi_count": len(scpi),
            "names": names,
            "name_count": len(names),
            "columns": columns,
        }
    dest = RE / "surface.json"
    dest.write_text(json.dumps(out, indent=2), encoding="utf-8")

    print(f"{'DLL':<12s} {'strings':>8s} {'scpi':>6s} {'names':>7s}")
    print("-" * 36)
    for name in wanted:
        d = out[name]
        if "error" in d:
            print(f"{name:<12s} {d['error']}")
            continue
        print(
            f"{name:<12s} {d['string_count']:>8d} {d['scpi_count']:>6d} "
            f"{d['name_count']:>7d}"
        )
    print(f"\nwrote {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
