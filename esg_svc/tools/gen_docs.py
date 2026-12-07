"""Generate the procedure reference from the registry and the shipped datapacks.

The reference has to agree with the code and the datapacks, so it is generated
rather than written by hand.  ``--check`` fails when the committed file has
drifted, which is what makes the documentation testable.

Usage::

    python tools/gen_docs.py            # write docs/procedure-reference.md
    python tools/gen_docs.py --check    # exit 1 when the file is out of date
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from esg_svc.datapacks.parser import load  # noqa: E402
from esg_svc.procedures import REGISTRY  # noqa: E402
from esg_svc.procedures.base import is_setup_row  # noqa: E402

OUT = ROOT / "docs" / "procedure-reference.md"
DATAPACKS = ROOT.parent / "HP_SVC" / "ESG_APDP" / "DP"

#: Which task and which group each procedure belongs to, taken from Test.ini and
#: Adjust.ini so the order and the split match the original.
TESTS = [
    "PFMACCY", "PFMDIST", "PAMACCY", "PAMDIST", "PPMACCY", "PPMDIS",
    "PFMFRSP", "PAMFRSP", "PPMFRSP", "PDCFM", "PHAR", "PNHAR", "PPLA_VSA",
    "PPLS", "PRSEFALL", "PSAMYO", "PFRACN", "UABUS",
]
ADJUSTMENTS = [
    "AABUSCAL", "APRETUNE", "AVCOBIAS", "AINTSRC", "AKVFRQ", "ATBASE",
    "AFMOFS", "AFMPATH", "AFMBNDOF", "AFMINV", "AFMRTO", "AMDSRCGN",
    "AFMLORTE", "AYOFREQ", "ADCFM", "ALFOUT", "APKDET", "AAUDPTH",
    "ABRSTMD", "AVBLOMX", "AGAIN", "ALNFGAIN", "AALCBIAS", "AALCADJ",
    "APLA_VSA", "ALVLMTR", "AALCFLT", "AAMGN",
]

#: What the operator has to do by hand for each procedure when no test equipment
#: is available.  Keyed by procedure; a procedure without an entry is measured
#: from the datapack alone.
MANUAL_HINTS = {
    "PHAR": "Connect the spectrum analyser to the RF output. For each datapoint set the RF frequency, tune the analyser to 2x that frequency, and read the harmonic level in dBc.",
    "PNHAR": "Connect the spectrum analyser to the RF output. Set the RF frequency from the datapoint, tune to the spur frequency, and read the spur level in dBc.",
    "PPLS": "Connect the spectrum analyser to the RF output, enable pulse modulation, and read the on/off ratio in dB.",
    "PRSEFALL": "Connect the oscilloscope to the RF output. Trigger on the pulse envelope and read the rise or fall time between 10% and 90%.",
    "PPLA_VSA": "Connect the power meter to the RF output. Set the level and frequency from the datapoint and read the power in dBm.",
    "PSAMYO": "Measure the node named in the datapoint with the DVM, in DC volts, against the printed limits.",
    "PFRACN": "Measure the node named in the datapoint with the DVM, in DC volts, against the printed limits.",
    "UABUS": "No measurement: this procedure only drives the analog bus, then stores.",
}


def _summary(name: str) -> dict:
    cls = REGISTRY[name]
    datapack = load(DATAPACKS / cls.datapack_name)
    block = datapack.block
    setup = [dp for dp in block.datapoints if is_setup_row(dp)]
    measured = [dp for dp in block.datapoints if not is_setup_row(dp)]
    units = sorted({dp.units for dp in measured if dp.units})
    return {
        "name": name,
        "title": cls.title,
        "datapack": cls.datapack_name,
        "ete": cls.required_ete,
        "block": block,
        "setup": setup,
        "measured": measured,
        "units": units,
        "base": cls.__mro__[1].__name__,
        "checks": [dp for dp in block.datapoints if dp.name.strip().upper() == "ERROR CHECK"],
    }


def _limits(datapoint) -> str:
    if datapoint.ll is None and datapoint.ul is None:
        return "**"
    low = "**" if datapoint.ll is None else str(datapoint.ll)
    high = "**" if datapoint.ul is None else str(datapoint.ul)
    return f"{low} … {high}"


def _arg_columns(block) -> list:
    """Columns after the datapoint name, as (display name, lookup key) pairs.

    ``Datapoint.arg`` matches on ``Column.key`` (upper case, ``$`` and ``(unit)``
    stripped), not on the display name, so both are needed.
    """
    return [(column.name, column.key) for column in block.columns[1:]]


def _describe(name: str, group: str, index: int) -> list[str]:
    info = _summary(name)
    block = info["block"]
    out: list[str] = []
    out.append(f"### {name} — {info['title']}")
    out.append("")
    out.append(f"- **Group**: {group} #{index}")
    out.append(f"- **Datapack**: `{info['datapack']}` (test tag `{block.tag or '—'}`)")
    out.append(f"- **Datapoints**: {len(block.datapoints)} "
               f"({len(info['measured'])} measured, {len(info['setup'])} setup)")
    if info["units"]:
        out.append(f"- **Units**: {', '.join(info['units'])}")
    needed = ", ".join(info["ete"]) if info["ete"] else "none"
    out.append(f"- **Original required**: {needed}")
    out.append("")
    hint = MANUAL_HINTS.get(name)
    if hint:
        out.append(f"**Without test equipment**: {hint}")
    elif info["ete"]:
        out.append(
            "**Without test equipment**: this procedure needs "
            f"{' and '.join(info['ete']).lower()}. The manual provider asks for each "
            "reading with the datapoint name, the setup values and the printed limits."
        )
    else:
        out.append("**Without test equipment**: nothing to measure; the procedure is a driver sequence.")
    out.append("")
    columns = _arg_columns(block)
    out.append("| # | datapoint | " + " | ".join(name for name, _ in columns)
               + " | limits | units |")
    out.append("|---|-----------|" + "|".join("---" for _ in columns)
               + "|--------|-------|")
    for datapoint in block.datapoints:
        values = []
        for _name, key in columns:
            value = datapoint.arg(block.columns, key)
            values.append("" if value is None else str(value).replace("|", "\\|"))
        marker = " _(setup)_" if is_setup_row(datapoint) else ""
        name_cell = datapoint.name + marker
        out.append(
            f"| {datapoint.index} | `{name_cell}` | "
            + " | ".join(values)
            + f" | {_limits(datapoint)} | {datapoint.units or ''} |"
        )
    if info["checks"]:
        out.append("")
        out.append(
            "The `ERROR CHECK` row executes the unlock check: it enables the frequency "
            "questionable register and fails when anything is latched."
        )
    out.append("")
    return out


def render() -> str:
    lines: list[str] = []
    lines.append("# Procedure reference")
    lines.append("")
    lines.append(
        "All 18 performance tests and all 28 adjustments listed for the E4425B in "
        "`Test.ini` and `Adjust.ini`, in the original order. Every row below is read "
        "from the shipped datapack, so the limits and units here are the same bytes "
        "the original Test Executive loaded."
    )
    lines.append("")
    lines.append("Generated by `tools/gen_docs.py`; run it with `--check` in CI to catch drift.")
    lines.append("")
    lines.append("## Performance tests (18)")
    lines.append("")
    lines.append("The original runs a test only when its option tag is enabled on the "
                 "instrument; `ALL` rows always run.")
    lines.append("")
    for index, name in enumerate(TESTS, start=1):
        lines.extend(_describe(name, "Test", index))
    lines.append("## Adjustments (28)")
    lines.append("")
    lines.append(
        "An adjustment changes calibration data in the instrument. Run one at a time and "
        "check the result before starting the next; the original does the same, and it "
        "refuses to continue past a failed datapoint when `StopOnError` is set."
    )
    lines.append("")
    for index, name in enumerate(ADJUSTMENTS, start=1):
        lines.extend(_describe(name, "Adjustment", index))
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate the procedure reference")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)

    text = render()
    if args.check:
        if not args.out.exists():
            print(f"{args.out} is missing")
            return 1
        existing = args.out.read_text(encoding="utf-8")
        if existing != text:
            print(f"{args.out} is out of date")
            return 1
        print(f"{args.out} is current ({len(text.splitlines())} lines)")
        return 0
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    print(f"wrote {args.out} ({len(text.splitlines())} lines)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
