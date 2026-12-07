"""Log writer that reproduces the Test Executive report format.

The literal strings and the field widths below are recovered from
``testexec.exe``; the function that owns each one is cited inline.

Three functions produce the report:

* :func:`write_header` — ``LOG_REPORT_HEADER`` at ``1010:3b39`` (914 bytes)
* :func:`write_test_block` — ``LOG_TEST_REPORT`` at ``1010:4eb3`` (6650 bytes)
* :func:`write_summary` — ``LOG_WRITE_SUMMARY`` at ``1010:4256`` (2747 bytes)

Field widths come from the ``setw`` arguments in those functions: 80 for the
separator, 33 for the datapoint name, 6 for the datapoint number, 8 for the
verdict column and 9 for each limit column.  ``setfill('-')`` before the 80-wide
write is what produces the dashed rule, and ``"**"`` is what the original prints
in a numeric column that has no value.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, TextIO

# -- verbatim literals, with the owning segment-29 offset ---------------------

DATE_AND_TIME = "Date and Time:  "  # 0x56d
MODEL_NUMBER = "MODEL NUMBER:  "  # 0x582
SERIAL_NUMBER = "SERIAL NUMBER: "  # 0x594
SUMMARY = "SUMMARY"  # 0x5a9
SUMMARY_FILE = "summary.txt"  # 0x5b4, 0x5c0, 0x5d4
PASSED_COUNT = " PASSED: "  # 0x5e0, 0x61f
FAILED_COUNT = " FAILED: "  # 0x5ea, 0x628
TIME_LABEL = " TIME: "  # 0x5f4
TIME_LABEL_TIGHT = "TIME: "  # 0x631
VERDICT_FAILED = " FAILED."  # 0x5fc
VERDICT_PASSED = " PASSED."  # 0x606
VERDICT_ABORTED = " WAS ABORTED. "  # 0x610
VERDICT_INCOMPLETE = " ABORTED (INCOMPLETE)."  # 0x638

TEST_MARKER = "**** TEST: "  # 0x6b2
START_TIME = " START TIME: "  # 0x6be
INPUT_PARAMETERS = "TEST INPUT PARAMETERS:"  # 0x6cf
COL_DATAPOINT = "DATAPOINT"  # 0x658
COL_DATNUM = "DATNUM"  # 0x662
COL_VALUE = "VALUE"  # centred over the unlabelled measured column
COL_UNITS = "UNITS"  # 0x669
COL_LOWER = "LOWER"  # 0x66f
COL_UPPER = "UPPER"  # 0x675
NO_LIMIT = "**"  # 0x6fd, 0x704, 0x707, 0x70a

ROW_PASS = "  "  # 0x70d: two spaces then newline
ROW_FAIL = " *"  # 0x711: one space, an asterisk, then newline
#: Not in the original: the original always obtained a measurement, so it has
#: only the pass and fail markers above.  A port run with no measurement
#: provider, or a datapoint the original would skip, has to be distinguishable
#: from a failure, so a dash marks "no verdict".
ROW_SKIPPED = " -"

#: Verdict marker per outcome, keyed by the marker text itself so callers can
#: pass either an outcome or a marker through :func:`marker_for`.
MARKERS = {"pass": ROW_PASS, "fail": ROW_FAIL, "skip": ROW_SKIPPED}

#: A skipped datapoint has no value, so the measured cell is blank rather than
#: the ``"**"`` literal.  ``"**"`` at 0x6fd means "no measured value" in the
#: original, which always had one; using it for a skip would read as a missing
#: reading rather than a deliberate omission.
SKIPPED_VALUE = ""


def marker_for(value: str) -> str:
    """Map an outcome/marker name to the exact marker cell.

    Accepts ``"pass"``/``"fail"``/``"skip"`` and, for convenience, the
    uppercase :class:`esg_svc.procedures.base.Outcome` values.
    """
    key = value.strip().lower()
    try:
        return MARKERS[key]
    except KeyError:
        raise ValueError(
            f"unknown verdict {value!r}; expected one of {sorted(MARKERS)}"
        ) from None

RULE_WIDTH = 80  # setw(0x50) with setfill('-')
NAME_WIDTH = 33  # setw(0x21)
DATNUM_WIDTH = 6  # setw(6)
VALUE_WIDTH = 11  # measured value, precision 3
UNITS_WIDTH = 7
VERDICT_WIDTH = 8  # setw(8)
LIMIT_WIDTH = 9  # setw(9)

#: One space between the measured value and its unit.
#:
#: The original separates every column with a padding literal (30 spaces, then
#: 4, then 6) rather than with a field width, so the exact gap before the unit is
#: fixed by the literal rather than by the value's own width.  Right-aligning the
#: value in the full column and then left-aligning the unit puts them flush
#: together -- ``4.800VOLTS`` -- which is not what a log with a 4-space separator
#: ever produced.  Reserving one character keeps the total width identical and
#: makes the unit legible.
VALUE_UNIT_GAP = " "

#: The measured-value column has no header label in the original: the header
#: line carries only DATAPOINT, DATNUM, UNITS, LOWER and UPPER (segment 29
#: offsets 0x658-0x675).  The column still exists, because the row writer emits
#: a precision-3 value and falls back to the ``"**"`` literal at 0x6fd when
#: there is none.

#: Two spaces between the failed count and the ``TIME:`` label, which itself has
#: no leading space in the binary (0x631).
COUNT_TIME_GAP = "  "

# The original writes a newline literal through a stream insertion, so every
# such literal lands on disk with one MORE newline than the literal has.
# The constants below are the emitted bytes, not the literal text; the literal
# and its offset are named in the comment so the two stay comparable.
EMITTED_AFTER_DATE = "\n" * 4  # literal "\n\n\n" at 0x57e, plus the insertion
EMITTED_AFTER_MODEL = "\n" * 2  # literal "\n" at 0x592, plus the insertion
EMITTED_AFTER_SERIAL = "\n" * 4  # literal "\n\n\n" at 0x5a4, plus the insertion
EMITTED_AFTER_TEST_HEAD = "\n" * 2  # literal "\n" at 0x6e6, plus the insertion
EMITTED_AFTER_PARAMETERS = "\n" * 3  # literal "\n\n" at 0x6ea, plus the insertion
EMITTED_BEFORE_RULE = "\n" * 2  # literal "\n" at 0x6ed, plus the insertion
EMITTED_AFTER_RULE = "\n" * 2  # literal "\n" at 0x6f1, plus the insertion
EMITTED_AFTER_BLOCK = "\n"  # no literal; the block writer ends the line itself
EMITTED_AFTER_SUMMARY = "\n" * 4  # shares the 0x5a4 literal form


@dataclass(frozen=True)
class RunHeader:
    """The fields ``LOG_REPORT_HEADER`` writes."""

    model_number: str
    serial_number: str
    #: Defaults to "now" so a caller does not have to compute it.
    when: _dt.datetime | None = None

    def stamp(self) -> str:
        when = self.when or _dt.datetime.now()
        return when.strftime("%a %b %e %H:%M:%S %Y")


def _limit_cell(value: float | None) -> str:
    """Render one limit column, using ``"**"`` for an absent limit."""
    return NO_LIMIT if value is None else f"{value:g}"


def _rule(stream: TextIO) -> None:
    stream.write("-" * RULE_WIDTH + "\n")


def write_header(stream: TextIO, header: RunHeader) -> None:
    """Emit the report header exactly as ``LOG_REPORT_HEADER`` does."""
    stream.write(DATE_AND_TIME + header.stamp() + EMITTED_AFTER_DATE)
    stream.write(MODEL_NUMBER + header.model_number + EMITTED_AFTER_MODEL)
    stream.write(SERIAL_NUMBER + header.serial_number + EMITTED_AFTER_SERIAL)


@dataclass
class TestBlockReport:
    """Everything ``LOG_TEST_REPORT`` needs for one procedure."""

    #: Keep pytest's collector away from a dataclass that only happens to be
    #: named after the original's report function.
    __test__ = False

    name: str
    description: str
    started: _dt.datetime | None = None
    #: ``TEST INPUT PARAMETERS:`` payload, e.g. the transport resource string.
    parameters: str = ""
    #: One tuple per printed datapoint:
    #: ``(number, name, value, units, lower, upper, verdict)`` where verdict is
    #: ``"pass"``, ``"fail"`` or ``"skip"``.
    rows: list[
        tuple[int, str, float | None, str | None, float | None, float | None, str]
    ] = field(default_factory=list)
    passed: int = 0
    failed: int = 0
    skipped: int = 0
    elapsed_s: float = 0.0
    aborted: bool = False
    incomplete: bool = False

    @property
    def verdict(self) -> str:
        """The block's own verdict, as the log prints it.

        A skipped measurement means the procedure's result is unknown, so it is
        reported as incomplete rather than passed.  Printing ``PASSED.`` next to
        thirty-four skipped datapoints would read as evidence that the instrument
        was verified when nothing was measured at all.
        """
        if self.incomplete:
            return VERDICT_INCOMPLETE
        if self.aborted:
            return VERDICT_ABORTED
        if self.failed:
            return VERDICT_FAILED
        if self.skipped:
            return VERDICT_INCOMPLETE
        return VERDICT_PASSED


def _column_header(stream: TextIO) -> None:
    stream.write(
        f"{COL_DATAPOINT:<{NAME_WIDTH}s}"
        f"{COL_DATNUM:>{DATNUM_WIDTH}s}"
        f"{COL_VALUE:^{VALUE_WIDTH}s}"
        f"{COL_UNITS:<{UNITS_WIDTH}s}"
        f"{COL_LOWER:>{LIMIT_WIDTH}s}"
        f"{COL_UPPER:>{LIMIT_WIDTH}s}\n"
    )


def write_test_block(stream: TextIO, block: TestBlockReport) -> None:
    """Emit one test block exactly as ``LOG_TEST_REPORT`` does."""
    started = block.started or _dt.datetime.now()
    stream.write(
        f"{TEST_MARKER}{block.name}  {block.description}" + EMITTED_AFTER_TEST_HEAD
    )
    stream.write(START_TIME + started.strftime("%H:%M:%S") + EMITTED_AFTER_TEST_HEAD)
    stream.write(INPUT_PARAMETERS + block.parameters + EMITTED_AFTER_PARAMETERS)
    stream.write(EMITTED_BEFORE_RULE)
    _rule(stream)
    _column_header(stream)
    _rule(stream)
    for number, name, value, units, ll, ul, verdict in block.rows:
        skipped = verdict.strip().lower() == "skip"
        if skipped:
            value_cell = SKIPPED_VALUE
            units_cell, ll_cell, ul_cell = "", "", ""
        else:
            value_cell = NO_LIMIT if value is None else f"{value:.3f}"
            units_cell = units or ""
            ll_cell = _limit_cell(ll)
            ul_cell = _limit_cell(ul)
        stream.write(
            f"{name:<{NAME_WIDTH}.{NAME_WIDTH}s}"
            f"{number:>{DATNUM_WIDTH}d}"
            f"{value_cell:>{VALUE_WIDTH - len(VALUE_UNIT_GAP)}s}"
            f"{VALUE_UNIT_GAP}"
            f"{units_cell:<{UNITS_WIDTH}.{UNITS_WIDTH}s}"
            f"{ll_cell:>{LIMIT_WIDTH}s}"
            f"{ul_cell:>{LIMIT_WIDTH}s}"
            f"{marker_for(verdict)}\n"
        )
    _rule(stream)
    stream.write(
        f"{PASSED_COUNT}{block.passed}{FAILED_COUNT}{block.failed}"
        f"{TIME_LABEL}{block.elapsed_s:.1f}s{block.verdict}\n"
    )
    stream.write(EMITTED_AFTER_BLOCK)


def write_summary(stream: TextIO, blocks: Iterable[TestBlockReport]) -> None:
    """Emit the ``SUMMARY`` block exactly as ``LOG_WRITE_SUMMARY`` does."""
    blocks = list(blocks)
    stream.write(SUMMARY + EMITTED_AFTER_SUMMARY)
    for block in blocks:
        stream.write(
            f"{block.name:<{NAME_WIDTH}s}"
            f"{PASSED_COUNT}{block.passed}{FAILED_COUNT}{block.failed}"
            f"{COUNT_TIME_GAP}{TIME_LABEL_TIGHT}{block.elapsed_s:.1f}s"
            f"{block.verdict}\n"
        )
    total_passed = sum(b.passed for b in blocks)
    total_failed = sum(b.failed for b in blocks)
    total_time = sum(b.elapsed_s for b in blocks)
    stream.write("\n")
    stream.write(
        f"{'TOTAL':<{NAME_WIDTH}s}"
        f"{PASSED_COUNT}{total_passed}{FAILED_COUNT}{total_failed}"
        f"{COUNT_TIME_GAP}{TIME_LABEL_TIGHT}{total_time:.1f}s\n"
    )


@dataclass
class Report:
    """A rendered run report, held in memory and optionally written to disk."""

    header: RunHeader
    blocks: list[TestBlockReport] = field(default_factory=list)

    def render(self) -> str:
        import io

        stream = io.StringIO()
        write_header(stream, self.header)
        for block in self.blocks:
            write_test_block(stream, block)
        write_summary(stream, self.blocks)
        return stream.getvalue()

    def write(self, path: str | Path, *, summary_path: str | Path | None = None) -> None:
        """Write the report, and by default ``summary.txt`` beside it.

        The original keeps a second copy of the summary block in
        ``summary.txt`` (segment 29 offsets 0x5b4, 0x5c0, 0x5d4 and 0x4478).
        """
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.render(), encoding="latin-1")
        if summary_path is None:
            summary_path = target.with_name(SUMMARY_FILE)
        else:
            summary_path = Path(summary_path)
        import io

        stream = io.StringIO()
        write_summary(stream, self.blocks)
        Path(summary_path).write_text(stream.getvalue(), encoding="latin-1")

    @property
    def passed(self) -> bool:
        return all(not b.failed and not b.incomplete for b in self.blocks)
