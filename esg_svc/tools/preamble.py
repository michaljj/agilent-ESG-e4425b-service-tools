"""Generate the per-procedure preamble citation tables.

``:POW:ATT 0dB`` and ``:COUP `` are not DRV4400B strings.  Each of the 46
procedure DLLs carries its own copy in a data segment and pushes it from a
shared preamble routine inside that DLL, because in the Borland small/medium
model the segment immediate passed to the driver must point at the caller's own
data segment.  A single constant would therefore cite the wrong DLL for 44 of
46 procedures.

This tool recovers, per DLL:

* the data offset holding the literal, and
* the ``PUSH DS`` / ``PUSH imm16`` site that sends it,

and renders the site in Ghidra's coordinate system
(``<dll> <paragraph>:<offset>`` where ``paragraph = 0x1000 + (n - 1) * 8``).

There can be several copies of a literal and several push sites.  The one that
matters is the one inside the preamble routine, which is identified by its
shape: two sends in a row, ``:POW:ATT 0dB`` then ``:COUP``.  When a DLL has
several candidates the tool prints all of them so the choice can be made from
evidence rather than by taking the first hit.

Usage::

    python tools/preamble.py            # table for all 46 procedures
    python tools/preamble.py PHAR       # one procedure
    python tools/preamble.py --python   # ready-to-paste dicts
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ne import NEImage, load  # noqa: E402

HP_SVC = Path(__file__).resolve().parents[2] / "HP_SVC"

TEST_DLLS = (
    "PAMACCY", "PAMDIST", "PAMFRSP", "PDCFM", "PFMACCY", "PFMDIST", "PFMFRSP",
    "PFRACN", "PHAR", "PNHAR", "PPLA_VSA", "PPLS", "PPMACCY", "PPMDIS",
    "PPMFRSP", "PRSEFALL", "PSAMYO", "UABUS",
)
ADJ_DLLS = (
    "AABUSCAL", "AALCADJ", "AALCBIAS", "AALCFLT", "AAMGN", "AAUDPTH",
    "ABRSTMD", "ADCFM", "AFMBNDOF", "AFMINV", "AFMLORTE", "AFMOFS", "AFMPATH",
    "AFMRTO", "AGAIN", "AINTSRC", "AKVFRQ", "ALFOUT", "ALNFGAIN", "ALVLMTR",
    "AMDSRCGN", "APKDET", "APLA_VSA", "APRETUNE", "ATBASE", "AVBLOMX",
    "AVCOBIAS", "AYOFREQ",
)
ALL = TEST_DLLS + ADJ_DLLS

POW_ATT = ":POW:ATT 0dB"
COUP = ":COUP "


def find_dll(name: str) -> Path:
    for directory in ("ESG_APDP/Perf", "ESG_APDP/Adj", "DRIVERS", "BIN", "."):
        base = HP_SVC / directory
        if not base.is_dir():
            continue
        for candidate in base.iterdir():
            if candidate.is_file() and candidate.name.lower() == f"{name.lower()}.dll":
                return candidate
    raise FileNotFoundError(name)


def paragraph(ne_segment: int) -> int:
    return 0x1000 + (ne_segment - 1) * 8


def string_offsets(image: NEImage, text: str) -> list[tuple[int, int]]:
    """``(data_segment, offset)`` of every exact C-string copy."""
    needle = text.encode("latin-1")
    hits: list[tuple[int, int]] = []
    for segment in image.segments:
        if segment.is_code:
            continue
        start = 0
        while True:
            at = segment.data.find(needle, start)
            if at < 0:
                break
            end = at + len(needle)
            if end < len(segment.data) and segment.data[end] == 0:
                hits.append((segment.index, at))
            start = at + 1
    return hits


def push_sites(image: NEImage, offset: int) -> list[tuple[int, int]]:
    """``(code_segment, code_offset)`` of every ``PUSH DS``/``PUSH imm16``."""
    pattern = b"\x1e\x68" + offset.to_bytes(2, "little")
    hits: list[tuple[int, int]] = []
    for segment in image.segments:
        if not segment.is_code:
            continue
        start = 0
        while True:
            at = segment.data.find(pattern, start)
            if at < 0:
                break
            hits.append((segment.index, at))
            start = at + 1
    return hits


def prologue_of(image: NEImage, code_segment: int, offset: int) -> int | None:
    """Offset of the enclosing ``INC BP / PUSH BP / MOV BP,SP`` prologue."""
    data = image.segment(code_segment).data
    found = data.rfind(b"\x45\x55\x8b\xec", 0, offset)
    return found if found >= 0 else None


def candidates(image: NEImage, text: str) -> list[dict]:
    out: list[dict] = []
    for data_segment, data_offset in string_offsets(image, text):
        for code_segment, code_offset in push_sites(image, data_offset):
            prologue = prologue_of(image, code_segment, code_offset)
            out.append(
                {
                    "data_segment": data_segment,
                    "data_offset": data_offset,
                    "code_segment": code_segment,
                    "code_offset": code_offset,
                    "prologue": prologue,
                    #: Distance from the prologue start: the shared preamble
                    #: routine has the same shape in every DLL, so a small and
                    #: consistent delta is the fingerprint of the real site.
                    "delta": None if prologue is None else code_offset - prologue,
                }
            )
    return out


def analyse(name: str) -> dict:
    image = load(find_dll(name))
    return {
        "name": name,
        "pow_att": candidates(image, POW_ATT),
        "coup": candidates(image, COUP),
    }


def citation(name: str, hit: dict) -> str:
    return f"{name}.DLL {paragraph(hit['code_segment']):04x}:{hit['code_offset']:04x}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Recover preamble citations")
    parser.add_argument("names", nargs="*", help="procedure names; default all 46")
    parser.add_argument("--python", action="store_true", help="emit ready-to-paste dicts")
    args = parser.parse_args(argv)

    names = [n.upper() for n in args.names] or list(ALL)
    rows = [analyse(n) for n in names]

    if args.python:
        print("POW_ATT_SITES: dict[str, str] = {")
        for row in rows:
            hit = _pick(row["pow_att"], row["coup"])
            if hit is not None:
                print(f'    "{row["name"]}": "{citation(row["name"], hit)}",')
        print("}")
        print()
        print("COUP_SITES: dict[str, str] = {")
        for row in rows:
            hit = _pick(row["pow_att"], row["coup"])
            if hit is None:
                continue
            coup = _nearest(row["coup"], hit)
            if coup is not None:
                print(f'    "{row["name"]}": "{citation(row["name"], coup)}",')
        print("}")
        return 0

    for row in rows:
        print(f"== {row['name']}")
        for label, hits in (("POW:ATT", row["pow_att"]), ("COUP", row["coup"])):
            for hit in hits:
                print(
                    f"   {label:<8} data seg{hit['data_segment']} "
                    f"0x{hit['data_offset']:04x}  push seg{hit['code_segment']} "
                    f"0x{hit['code_offset']:04x}  delta="
                    f"{'-' if hit['delta'] is None else hex(hit['delta'])}  "
                    f"-> {citation(row['name'], hit)}"
                )
            if not hits:
                print(f"   {label:<8} (no push site found)")
    return 0


def _pick(pow_hits: list[dict], coup_hits: list[dict]) -> dict | None:
    """The ``:POW:ATT`` push most likely to be the shared preamble routine.

    Preference: a site whose enclosing prologue is also the prologue of a
    ``:COUP`` push in the same code segment (both literals are sent from one
    routine), then the smallest prologue delta, then the first site.
    """
    def score(hit: dict) -> tuple[int, int]:
        shares = any(
            other["code_segment"] == hit["code_segment"]
            and other["prologue"] == hit["prologue"]
            for other in coup_hits
        )
        delta = hit["delta"] if hit["delta"] is not None else 1 << 20
        return (0 if shares else 1, delta)

    return min(pow_hits, key=score) if pow_hits else None


def _nearest(coup_hits: list[dict], anchor: dict) -> dict | None:
    same = [
        hit
        for hit in coup_hits
        if hit["code_segment"] == anchor["code_segment"]
        and hit["prologue"] == anchor["prologue"]
    ]
    pool = same or coup_hits
    return min(pool, key=lambda h: abs(h["code_offset"] - anchor["code_offset"])) if pool else None


if __name__ == "__main__":
    raise SystemExit(main())
