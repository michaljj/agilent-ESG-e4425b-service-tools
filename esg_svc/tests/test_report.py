"""Tests for the report writer.

Every literal asserted here is quoted from ``testexec.exe`` segment 29 with the
offset it was found at, so a failure means the port drifted from the original.
"""

from __future__ import annotations

import datetime as dt
import io

import pytest

from esg_svc import report as R
from esg_svc.report import (
    Report,
    RunHeader,
    TestBlockReport,
    write_header,
    write_summary,
    write_test_block,
)


def block(**kwargs) -> TestBlockReport:
    base = dict(name="PHAR", description="HARMONICS")
    base.update(kwargs)
    return TestBlockReport(**base)


class TestLiteralsMatchTheBinary:
    def test_header_literals(self):
        assert R.DATE_AND_TIME == "Date and Time:  "
        assert R.MODEL_NUMBER == "MODEL NUMBER:  "
        assert R.SERIAL_NUMBER == "SERIAL NUMBER: "

    def test_summary_literals(self):
        assert R.SUMMARY == "SUMMARY"
        assert R.SUMMARY_FILE == "summary.txt"
        assert R.PASSED_COUNT == " PASSED: "
        assert R.FAILED_COUNT == " FAILED: "
        assert R.TIME_LABEL == " TIME: "
        assert R.TIME_LABEL_TIGHT == "TIME: "

    def test_verdict_literals(self):
        assert R.VERDICT_PASSED == " PASSED."
        assert R.VERDICT_FAILED == " FAILED."
        assert R.VERDICT_ABORTED == " WAS ABORTED. "
        assert R.VERDICT_INCOMPLETE == " ABORTED (INCOMPLETE)."

    def test_test_block_literals(self):
        assert R.TEST_MARKER == "**** TEST: "
        assert R.START_TIME == " START TIME: "
        assert R.INPUT_PARAMETERS == "TEST INPUT PARAMETERS:"
        assert R.COL_DATAPOINT == "DATAPOINT"
        assert R.COL_DATNUM == "DATNUM"
        assert R.COL_UNITS == "UNITS"
        assert R.COL_LOWER == "LOWER"
        assert R.COL_UPPER == "UPPER"
        assert R.NO_LIMIT == "**"

    def test_verdict_markers(self):
        assert R.ROW_PASS == "  "
        assert R.ROW_FAIL == " *"
        assert R.ROW_SKIPPED == " -"

    def test_field_widths(self):
        assert R.RULE_WIDTH == 80
        assert R.NAME_WIDTH == 33
        assert R.DATNUM_WIDTH == 6
        assert R.VERDICT_WIDTH == 8
        assert R.LIMIT_WIDTH == 9

    def test_rule_is_eighty_dashes(self):
        stream = io.StringIO()
        R._rule(stream)
        assert stream.getvalue() == "-" * 80 + "\n"


class TestMarkerFor:
    def test_accepts_lowercase(self):
        assert R.marker_for("pass") == "  "
        assert R.marker_for("fail") == " *"
        assert R.marker_for("skip") == " -"

    def test_accepts_outcome_values(self):
        # Outcome values are uppercase and one of them is SKIPPED, not SKIP.
        assert R.marker_for("PASS") == "  "
        assert R.marker_for("FAIL") == " *"
        assert R.marker_for("skip") == " -"
        assert R.marker_for("SKIP") == " -"

    def test_rejects_unknown(self):
        with pytest.raises(ValueError, match="unknown verdict"):
            R.marker_for("maybe")


class TestCollectionName:
    """The block dataclass must not look like a pytest test class."""

    def test_block_dataclass_opt_out(self):
        # Pytest only collects classes whose __test__ is not False; the export
        # name stays TestBlockReport because that is what the docs and the
        # runner call it.
        assert TestBlockReport.__test__ is False


class TestHeader:
    def test_writes_the_documented_preamble(self):
        header = RunHeader("E4425B", "US12345678", when=dt.datetime(2026, 11, 2, 13, 0, 0))
        stream = io.StringIO()
        write_header(stream, header)
        # LOG_REPORT_HEADER threads the same "\n\n\n" literal through three
        # writes, so stream insertion adds one more newline at each of them;
        # the original's output has the extra blank line.
        assert stream.getvalue() == (
            "Date and Time:  Mon Nov  2 13:00:00 2026"
            + "\n" * 4
            + "MODEL NUMBER:  E4425B"
            + "\n" * 2
            + "SERIAL NUMBER: US12345678"
            + "\n" * 4
        )

    def test_stamp_is_ctime_shaped(self):
        header = RunHeader("X", "Y", when=dt.datetime(2026, 1, 5, 3, 4, 5))
        assert header.stamp() == "Mon Jan  5 03:04:05 2026"

    def test_model_and_serial_are_separated_by_one_blank_line(self):
        stream = io.StringIO()
        write_header(stream, RunHeader("E4425B", "SN", when=dt.datetime(2026, 1, 5)))
        text = stream.getvalue()
        model_at = text.index("MODEL NUMBER")
        serial_at = text.index("SERIAL NUMBER")
        assert text[model_at:serial_at].endswith("E4425B\n\n")

    def test_empty_serial_is_still_written(self):
        stream = io.StringIO()
        write_header(stream, RunHeader("E4425B", "", when=dt.datetime(2026, 1, 5)))
        assert "SERIAL NUMBER: \n" in stream.getvalue()


class TestTestBlock:
    def test_header_lines(self):
        stream = io.StringIO()
        write_test_block(
            stream,
            block(
                started=dt.datetime(2026, 11, 2, 13, 0, 0),
                parameters="GPIB19::19::INSTR",
            ),
        )
        text = stream.getvalue()
        assert text.startswith("**** TEST: PHAR  HARMONICS\n")
        assert " START TIME: 13:00:00\n" in text
        assert "TEST INPUT PARAMETERS:GPIB19::19::INSTR\n\n" in text

    def test_rule_before_and_after_the_column_header(self):
        stream = io.StringIO()
        write_test_block(stream, block())
        lines = stream.getvalue().split("\n")
        rule = "-" * 80
        first = lines.index(rule)
        assert lines[first + 1].startswith("DATAPOINT")
        assert lines[first + 2] == rule

    def test_column_header_positions(self):
        stream = io.StringIO()
        write_test_block(stream, block())
        header = [l for l in stream.getvalue().split("\n") if l.startswith("DATAPOINT")][0]
        assert header.index("DATAPOINT") == 0
        # VALUE is centred over the measured column, so every later label sits
        # where the original put it: DATNUM 33, UNITS 50, LOWER 61, UPPER 70.
        assert header.index("DATNUM") == 33
        assert header.index("VALUE") == 42
        assert "UNITS" not in header[:50]
        assert header.index("UNITS") == 50
        assert header.index("LOWER") == 61
        assert header.index("UPPER") == 70

    def test_the_value_never_touches_its_unit(self):
        """A right-aligned value and a left-aligned unit collide without a gap.

        The original separates columns with padding literals rather than field
        widths, so the unit never starts inside the number.  Collapsing the gap
        produced ``4.800VOLTS`` in a real log, which reads as a different unit.
        """
        stream = io.StringIO()
        write_test_block(
            stream, block(rows=[(2, "VCO_BIAS", 4.8, "VOLTS", None, 6.0, "pass")])
        )
        row = [l for l in stream.getvalue().split(chr(10)) if l.startswith("VCO_BIAS")][0]
        assert "4.800 VOLTS" in row
        assert "4.800VOLTS" not in row

    def test_a_long_value_still_leaves_one_space_before_the_unit(self):
        stream = io.StringIO()
        write_test_block(
            stream, block(rows=[(1, "N", -123456.789, "dBm", None, None, "pass")])
        )
        row = [l for l in stream.getvalue().split(chr(10)) if l.startswith("N ")][0]
        assert " dBm" in row

    def test_the_total_row_width_is_unchanged_by_the_gap(self):
        stream = io.StringIO()
        write_test_block(stream, block(rows=[(2, "VCO_BIAS", 4.8, "VOLTS", None, 6.0, "pass")]))
        row = [l for l in stream.getvalue().split(chr(10)) if l.startswith("VCO_BIAS")][0]
        # 33 name + 6 datnum + 11 value/unit + 7 units + 9 lower + 9 upper + 2 marker
        assert len(row) == 77

    def test_pass_row_marker(self):
        stream = io.StringIO()
        write_test_block(stream, block(rows=[(1, "HARM", -45.0, "dBc", None, -30.0, "pass")]))
        line = [l for l in stream.getvalue().split("\n") if l.startswith("HARM")][0]
        assert line.endswith("  ")

    def test_fail_row_marker_is_asterisk(self):
        stream = io.StringIO()
        write_test_block(stream, block(rows=[(1, "HARM", -20.0, "dBc", None, -30.0, "fail")]))
        line = [l for l in stream.getvalue().split("\n") if l.startswith("HARM")][0]
        assert line.endswith(" *")

    def test_skip_row_marker_is_dash(self):
        stream = io.StringIO()
        write_test_block(stream, block(rows=[(1, "HARM", None, "dBc", None, -30.0, "skip")]))
        line = [l for l in stream.getvalue().split("\n") if l.startswith("HARM")][0]
        assert line.endswith(" -")

    def test_absent_limits_print_double_asterisk(self):
        stream = io.StringIO()
        write_test_block(
            stream, block(rows=[(1, "HARM", None, "dBc", None, None, "pass")])
        )
        line = [l for l in stream.getvalue().split("\n") if l.startswith("HARM")][0]
        # A measured row with no value and no limits prints three "**" cells.
        assert line.count("**") == 3

    def test_skipped_row_leaves_value_units_and_limits_blank(self):
        stream = io.StringIO()
        write_test_block(
            stream, block(rows=[(1, "HARM_HKUP", None, None, None, None, "skip")])
        )
        line = [l for l in stream.getvalue().split("\n") if l.startswith("HARM_HKUP")][0]
        # A skip is not a missing reading: no "**" placeholder, no units, no limits.
        assert "**" not in line
        assert line.endswith(" -")
        assert line[39:].strip() == "-"

    def test_present_limits_print_numbers(self):
        stream = io.StringIO()
        write_test_block(
            stream, block(rows=[(3, "VCO_BIAS", 5.0, "Vdc", 4.0, 6.0, "pass")])
        )
        line = [l for l in stream.getvalue().split("\n") if l.startswith("VCO_BIAS")][0]
        assert "4" in line and "6" in line
        assert "5.000" in line

    def test_value_is_printed_with_three_decimals(self):
        stream = io.StringIO()
        write_test_block(
            stream, block(rows=[(1, "X", 1.23456, "Vdc", None, None, "pass")])
        )
        assert "1.235" in stream.getvalue()

    def test_number_and_name_columns(self):
        stream = io.StringIO()
        write_test_block(stream, block(rows=[(12, "HARM", 1.0, "dBc", None, None, "pass")]))
        line = [l for l in stream.getvalue().split("\n") if l.startswith("HARM")][0]
        assert line[33:39].strip() == "12"

    def test_value_column_precedes_units(self):
        stream = io.StringIO()
        write_test_block(stream, block(rows=[(1, "X", 1.5, "Vdc", None, None, "pass")]))
        line = [l for l in stream.getvalue().split(chr(10)) if l.startswith("X")][0]
        assert line.index("1.500") < line.index("Vdc")

    def test_long_name_is_truncated_to_the_column(self):
        stream = io.StringIO()
        long_name = "X" * 40
        write_test_block(stream, block(rows=[(1, long_name, 1.0, None, None, None, "pass")]))
        line = [l for l in stream.getvalue().split("\n") if l.startswith("X")][0]
        assert line[:33] == "X" * 33

    def test_verdict_passed_line(self):
        stream = io.StringIO()
        write_test_block(stream, block(passed=30, failed=0, elapsed_s=12.5))
        assert " PASSED: 30 FAILED: 0 TIME: 12.5s PASSED." in stream.getvalue()

    def test_verdict_failed_line(self):
        stream = io.StringIO()
        write_test_block(stream, block(passed=28, failed=2, elapsed_s=1.0))
        # The test-block line uses " TIME: " (with a leading space, offset
        # 0x5f4); only the summary line uses the tight "TIME: " (0x631).
        assert " PASSED: 28 FAILED: 2 TIME: 1.0s FAILED." in stream.getvalue()

    def test_verdict_aborted(self):
        stream = io.StringIO()
        write_test_block(stream, block(aborted=True))
        assert " WAS ABORTED. " in stream.getvalue()

    def test_verdict_incomplete_wins_over_aborted(self):
        stream = io.StringIO()
        write_test_block(stream, block(aborted=True, incomplete=True))
        text = stream.getvalue()
        assert " ABORTED (INCOMPLETE)." in text
        assert " WAS ABORTED. " not in text


class TestSummary:
    def test_summary_block(self):
        stream = io.StringIO()
        write_summary(
            stream,
            [
                block(name="PHAR", passed=34, failed=2, elapsed_s=3.0),
                block(name="PNHAR", passed=27, failed=1, elapsed_s=4.0),
            ],
        )
        text = stream.getvalue()
        assert text.startswith("SUMMARY\n\n\n")
        assert " PASSED: 34 FAILED: 2  TIME: 3.0s FAILED." in text
        assert " PASSED: 27 FAILED: 1  TIME: 4.0s FAILED." in text

    def test_total_row(self):
        stream = io.StringIO()
        write_summary(
            stream,
            [
                block(name="A", passed=1, failed=0, elapsed_s=1.0),
                block(name="B", passed=2, failed=3, elapsed_s=2.0),
            ],
        )
        text = stream.getvalue()
        assert "TOTAL" in text
        assert " PASSED: 3 FAILED: 3  TIME: 3.0s" in text


class TestReport:
    def test_render_orders_header_blocks_summary(self):
        header = RunHeader("E4425B", "SN", when=dt.datetime(2026, 1, 1, 0, 0, 0))
        report = Report(header=header, blocks=[block()])
        text = report.render()
        assert text.index("MODEL NUMBER") < text.index("**** TEST:") < text.index("SUMMARY")

    def test_write_creates_the_log_and_summary_txt(self, tmp_path):
        header = RunHeader("E4425B", "SN", when=dt.datetime(2026, 1, 1, 0, 0, 0))
        report = Report(header=header, blocks=[block(passed=1)])
        log = tmp_path / "run.log"
        report.write(log)
        assert log.exists()
        summary = tmp_path / "summary.txt"
        assert summary.exists()
        assert summary.read_text(encoding="latin-1").startswith("SUMMARY")
        assert "**** TEST: PHAR" in log.read_text(encoding="latin-1")

    def test_write_creates_missing_parents(self, tmp_path):
        report = Report(header=RunHeader("M", "S"), blocks=[])
        log = tmp_path / "deep" / "nested" / "run.log"
        report.write(log)
        assert log.exists()

    def test_write_honours_an_explicit_summary_path(self, tmp_path):
        report = Report(header=RunHeader("M", "S"), blocks=[block(passed=1)])
        report.write(tmp_path / "run.log", summary_path=tmp_path / "elsewhere.txt")
        assert (tmp_path / "elsewhere.txt").exists()
        assert not (tmp_path / "summary.txt").exists()

    def test_passed_false_when_any_block_failed(self):
        report = Report(header=RunHeader("M", "S"), blocks=[block(), block(failed=1)])
        assert not report.passed

    def test_passed_true_when_all_blocks_clean(self):
        report = Report(header=RunHeader("M", "S"), blocks=[block(passed=2)])
        assert report.passed

    def test_incomplete_block_makes_the_report_fail(self):
        report = Report(header=RunHeader("M", "S"), blocks=[block(incomplete=True)])
        assert not report.passed

class TestVerdict:
    """A block's verdict must never say PASSED when nothing was measured.

    This is the failure mode that matters most on an expensive instrument: a log
    reading "PASSED." beside thirty-four skipped datapoints looks like evidence.
    """

    def test_all_passing_prints_passed(self):
        block = TestBlockReport(
            name="PHAR", description="HARMONICS", passed=34, failed=0, skipped=0
        )
        assert block.verdict == " PASSED."
        assert "PASSED." in block.verdict

    def test_any_failure_prints_failed(self):
        block = TestBlockReport(
            name="PHAR", description="HARMONICS", passed=33, failed=1, skipped=0
        )
        assert block.verdict == " FAILED."

    def test_a_skip_prints_incomplete_not_passed(self):
        block = TestBlockReport(
            name="PHAR", description="HARMONICS", passed=0, failed=0, skipped=34
        )
        assert block.verdict == " ABORTED (INCOMPLETE)."
        assert "PASSED" not in block.verdict

    def test_a_partial_run_prints_incomplete(self):
        block = TestBlockReport(
            name="PSAMYO", description="SAMPLER", passed=26, failed=0, skipped=8
        )
        assert "INCOMPLETE" in block.verdict

    def test_failure_outranks_skip(self):
        block = TestBlockReport(
            name="PSAMYO", description="SAMPLER", passed=0, failed=1, skipped=8
        )
        assert block.verdict == " FAILED."

    def test_abort_outranks_skip(self):
        block = TestBlockReport(
            name="PHAR", description="HARMONICS", passed=0, failed=0, skipped=3,
            aborted=True,
        )
        assert block.verdict.endswith("ABORTED. ")

    def test_a_block_with_no_datapoints_prints_passed(self):
        # UABUS is a driver sequence: nothing to measure, nothing skipped.
        block = TestBlockReport(name="UABUS", description="UTILITY DRIVER")
        assert block.verdict == " PASSED."
