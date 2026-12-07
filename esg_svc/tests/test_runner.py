"""Tests for sequencing, planning and log production.

The two ini files shipped with the software are read directly, so these tests
fail if the port's idea of the E4425B procedure lists drifts from the original.
"""

from __future__ import annotations

import io

import pytest

from esg_svc import runner as R
from esg_svc.cli import default_shaped_transport
from esg_svc.procedures.base import Outcome, ProcedureResult
from esg_svc.providers.base import MeasurementAborted, MeasurementProvider
from esg_svc.providers.manual import ManualProvider
from esg_svc.report import RunHeader
from esg_svc.transport.base import DryRunTransport

HP_SVC = "../HP_SVC/ESG_APDP"
DP = f"{HP_SVC}/DP"
TEST_INI = f"{HP_SVC}/Test.ini"
ADJ_INI = f"{HP_SVC}/Adjust.ini"

E4425B_TESTS = [
    "PFMACCY",
    "PFMDIST",
    "PAMACCY",
    "PAMDIST",
    "PPMACCY",
    "PPMDIS",
    "PFMFRSP",
    "PAMFRSP",
    "PPMFRSP",
    "PDCFM",
    "PHAR",
    "PNHAR",
    "PPLA_VSA",
    "PPLS",
    "PRSEFALL",
    "PSAMYO",
    "PFRACN",
    "UABUS",
]

E4425B_ADJUSTMENTS = [
    "AABUSCAL",
    "APRETUNE",
    "AVCOBIAS",
    "AINTSRC",
    "AKVFRQ",
    "ATBASE",
    "AFMOFS",
    "AFMPATH",
    "AFMBNDOF",
    "AFMINV",
    "AFMRTO",
    "AMDSRCGN",
    "AFMLORTE",
    "AYOFREQ",
    "ADCFM",
    "ALFOUT",
    "APKDET",
    "AAUDPTH",
    "ABRSTMD",
    "AVBLOMX",
    "AGAIN",
    "ALNFGAIN",
    "AALCBIAS",
    "AALCADJ",
    "APLA_VSA",
    "ALVLMTR",
    "AALCFLT",
    "AAMGN",
]


class TestIniReading:
    def test_test_ini_lists_eighteen_procedures_in_order(self):
        section = R.read_section(TEST_INI, "E4425B")
        assert R.procedure_names(section) == E4425B_TESTS

    def test_adjust_ini_lists_twenty_eight_in_order(self):
        section = R.read_section(ADJ_INI, "E4425B")
        assert R.procedure_names(section) == E4425B_ADJUSTMENTS

    def test_datapack_map_covers_every_name(self):
        section = R.read_section(TEST_INI, "E4425B")
        datapacks = R.datapacks_for(section)
        for name in E4425B_TESTS:
            assert datapacks[name], name

    def test_every_datapack_file_exists(self):
        from pathlib import Path

        for ini, names in ((TEST_INI, E4425B_TESTS), (ADJ_INI, E4425B_ADJUSTMENTS)):
            section = R.read_section(ini, "E4425B")
            datapacks = R.datapacks_for(section)
            for name in names:
                path = Path(DP) / datapacks[name]
                assert path.is_file(), f"{name} -> {path}"

    def test_descriptions_come_from_the_ini(self):
        section = R.read_section(TEST_INI, "E4425B")
        descriptions = R.descriptions_for(section)
        assert descriptions["PHAR"] == "HARMONICS"
        assert descriptions["PSAMYO"] == "SAMPLER/YO DRIVER BOARDS CHECK"

    def test_unknown_section_is_reported(self):
        with pytest.raises(KeyError, match="no section"):
            R.read_section(TEST_INI, "E4438C")

    def test_tests_key_is_used_when_present(self):
        assert R.procedure_names({"Tests": "A, B,C"}) == ["A", "B", "C"]

    def test_datapack_keys_give_the_order_when_tests_key_is_absent(self):
        section = {
            "Z datapack": "z.000",
            "A datapack": "a.000",
            "A description": "ignored",
        }
        assert R.procedure_names(section) == ["Z", "A"]

    def test_duplicate_datapack_keys_are_not_repeated(self):
        section = {"A datapack": "a.000", "A description": "x"}
        assert R.procedure_names(section) == ["A"]


class TestPlan:
    def test_plan_preserves_ini_order(self):
        items = R.plan(TEST_INI, "E4425B")
        assert [i.name for i in items] == E4425B_TESTS

    def test_plan_carries_the_datapack_name(self):
        items = {i.name: i for i in R.plan(TEST_INI, "E4425B")}
        assert items["PHAR"].datapack_name == "PHAR.014"
        assert items["PPLS"].datapack_name == "PPLS.003"
        assert items["PSAMYO"].datapack_name == "PSAMYO.000"

    def test_plan_carries_the_description(self):
        items = {i.name: i for i in R.plan(TEST_INI, "E4425B")}
        assert items["PFRACN"].description == "FRAC N BOARD CHECK"

    def test_only_filter_keeps_order(self):
        items = R.plan(TEST_INI, "E4425B", only=["UABUS", "PHAR"])
        assert [i.name for i in items] == ["PHAR", "UABUS"]

    def test_only_filter_is_case_insensitive(self):
        items = R.plan(TEST_INI, "E4425B", only=["phar"])
        assert [i.name for i in items] == ["PHAR"]

    def test_only_filter_can_select_nothing(self):
        assert R.plan(TEST_INI, "E4425B", only=["NOPE"]) == []


class PassingProvider(MeasurementProvider):
    """Returns a value inside every limit the datapacks use."""

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def measure(self, request):  # noqa: ANN001 - protocol signature
        self.prompts.append(request.datapoint.name)
        datapoint = request.datapoint
        if datapoint.ll is not None and datapoint.ul is not None:
            return (datapoint.ll + datapoint.ul) / 2
        if datapoint.ll is not None:
            return datapoint.ll + 1.0
        if datapoint.ul is not None:
            return datapoint.ul - 1.0
        return 1.0


class AbortingProvider(MeasurementProvider):
    def measure(self, request):  # noqa: ANN001
        raise MeasurementAborted("operator pressed cancel")


class TestBuild:
    def test_build_returns_the_registered_class(self):
        item = R.RunItem("PHAR", "PHAR.014", "HARMONICS")
        procedure = R.build(item, DP, DryRunTransport())
        assert type(procedure).__name__ == "Phar"
        # The class attribute is the shipped lowercase filename.
        assert procedure.datapack_name == "phar.014"

    def test_build_passes_the_provider_through(self):
        item = R.RunItem("PSAMYO", "PSAMYO.000", "")
        provider = PassingProvider()
        procedure = R.build(item, DP, DryRunTransport(), provider)
        assert procedure.provider is provider

    def test_unknown_procedure_is_reported(self):
        item = R.RunItem("PBRST", "PBRST.000", "")
        with pytest.raises(KeyError, match="no ported procedure"):
            R.build(item, DP, DryRunTransport())

    def test_missing_datapack_is_reported(self):
        item = R.RunItem("PHAR", "does-not-exist.014", "")
        with pytest.raises(FileNotFoundError):
            R.build(item, DP, DryRunTransport())


class TestBlockFromResult:
    def test_setup_rows_are_omitted(self):
        item = R.RunItem("PHAR", "PHAR.014", "HARMONICS")
        procedure = R.build(item, DP, DryRunTransport())
        result = procedure.execute()
        block = R.block_from_result(item, result, 1.0)
        # HARM_HKUP has PRT "**", so it is a setup step and never appears.
        assert not any(row[1] == "HARM_HKUP" for row in block.rows)
        assert block.rows

    def test_measured_rows_are_kept(self):
        item = R.RunItem("PHAR", "PHAR.014", "HARMONICS")
        procedure = R.build(item, DP, DryRunTransport())
        block = R.block_from_result(item, procedure.execute(), 1.0)
        assert any(row[1] == "HARM" for row in block.rows)

    def test_counts_come_from_the_result(self):
        result = ProcedureResult(name="X", title="Y")
        from esg_svc.procedures.base import DatapointResult
        from esg_svc.datapacks.parser import Datapoint

        def point(index: int):
            return Datapoint(
                index=index,
                name="HARM",
                args=(),
                ll=None,
                ul=-30.0,
                units="dBc",
                prt="ALL",
                rdc=None,
                option="ALL",
                raw="",
            )

        result.results.append(DatapointResult(point(1), Outcome.PASS, -40.0, "dBc"))
        result.results.append(DatapointResult(point(2), Outcome.FAIL, -20.0, "dBc"))
        result.results.append(DatapointResult(point(3), Outcome.SKIPPED, None, "dBc"))
        block = R.block_from_result(R.RunItem("X", "x.000", "T"), result, 2.5)
        assert (block.passed, block.failed, block.skipped) == (1, 1, 1)
        assert block.elapsed_s == 2.5

    def test_error_marks_the_block_incomplete(self):
        result = ProcedureResult(name="X", title="Y")
        result.error = "boom"
        block = R.block_from_result(R.RunItem("X", "x.000", "T"), result, 0.0)
        assert block.aborted and block.incomplete


def _midgen_transport():
    """Node-aware dry-run transport returning 10.0 V on CPU_P10V_REF and 1.0 V else."""
    base = default_shaped_transport()
    state = {"node": ""}
    orig_write = base._write
    orig_query = base._query

    def _write(text: str) -> None:
        up = text.strip().upper()
        if up.startswith("DIAG:BLOC:ABUS ") and ":" not in up[15:]:
            state["node"] = up.split(None, 1)[1].rstrip(";").strip()
        orig_write(text)

    def _query(text: str) -> str:
        if text.strip().upper().startswith("DIAG:BLOC:ABUS:AVER?"):
            ans = "10.0" if state["node"] == "CPU_P10V_REF" else "1.0"
            base.answers.append((text, ans))
            return ans
        return orig_query(text)

    base._write = _write
    base._query = _query
    return base


class TestRunner:
    def test_dry_run_of_all_tests_produces_no_errors(self):
        transport = _midgen_transport()
        runner = R.Runner(transport, datapack_dir=DP)
        outcome = runner.run(R.plan(TEST_INI, "E4425B"))
        assert [r.error for r in outcome.results] == [None] * 18
        assert len(outcome.report.blocks) == 18

    def test_dry_run_of_all_adjustments_produces_no_errors(self):
        runner = R.Runner(_midgen_transport(), datapack_dir=DP)
        outcome = runner.run(R.plan(ADJ_INI, "E4425B"))
        assert [r.error for r in outcome.results] == [None] * 28

    def test_dry_run_emits_the_preamble_for_every_procedure(self):
        transport = _midgen_transport()
        runner = R.Runner(transport, datapack_dir=DP)
        runner.run(R.plan(TEST_INI, "E4425B"))
        texts = transport.trace.texts()
        # PSAMYO and PFRACN are ported 1-to-1 and omit the unreachable dead-code
        # :POW:ATT 0dB / :COUP DC helpers; the other 16 tests still emit them.
        assert texts.count(":POW:ATT 0dB") == 16
        assert texts.count(":COUP DC") >= 16

    def test_no_provider_means_every_measurement_is_skipped(self):
        # PHAR has 34 measurable datapoints; with no provider every one is skipped.
        runner = R.Runner(DryRunTransport(), datapack_dir=DP)
        outcome = runner.run(R.plan(TEST_INI, "E4425B", only=["PHAR"]))
        block = outcome.report.blocks[0]
        assert block.passed == 0 and block.failed == 0
        assert block.skipped == 34

    def test_a_setup_only_procedure_passes_with_no_measurements(self):
        # UABUS is a driver sequence: its two rows are setup steps, so nothing is
        # skipped and nothing fails.  Counting setup rows as skips would have
        # reported 2 here and called a working procedure incomplete.
        runner = R.Runner(DryRunTransport(), datapack_dir=DP)
        outcome = runner.run(R.plan(TEST_INI, "E4425B", only=["UABUS"]))
        block = outcome.report.blocks[0]
        assert block.passed == 0 and block.failed == 0
        assert block.skipped == 0
        assert outcome.passed is True

    def test_provider_supplies_values(self):
        provider = PassingProvider()
        runner = R.Runner(DryRunTransport(), datapack_dir=DP, provider=provider)
        outcome = runner.run(R.plan(TEST_INI, "E4425B", only=["PHAR"]))
        block = outcome.report.blocks[0]
        assert block.passed > 0
        assert provider.prompts, "the provider was never asked"

    def test_stop_on_error_halts_after_the_first_failure(self):
        class AlwaysFail(MeasurementProvider):
            def measure(self, request):  # noqa: ANN001
                ul = request.datapoint.ul
                return (ul + 100.0) if ul is not None else 1e9

        runner = R.Runner(
            DryRunTransport(),
            datapack_dir=DP,
            provider=AlwaysFail(),
            stop_on_error=True,
        )
        outcome = runner.run(R.plan(TEST_INI, "E4425B", only=["PHAR", "PPLS", "UABUS"]))
        assert outcome.stopped_after is not None
        assert len(outcome.results) == 1

    def test_without_stop_on_error_every_procedure_runs(self):
        runner = R.Runner(default_shaped_transport(), datapack_dir=DP, stop_on_error=False)
        outcome = runner.run(R.plan(TEST_INI, "E4425B", only=["PSAMYO", "PHAR", "UABUS"]))
        assert len(outcome.results) == 3

    def test_operator_abort_ends_the_session(self):
        runner = R.Runner(
            DryRunTransport(), datapack_dir=DP, provider=AbortingProvider()
        )
        outcome = runner.run(R.plan(TEST_INI, "E4425B"))
        assert outcome.aborted
        assert not outcome.passed
        # The aborted procedure still gets a block, marked incomplete.
        assert outcome.report.blocks[-1].incomplete

    def test_header_is_used_for_the_report(self):
        runner = R.Runner(DryRunTransport(), datapack_dir=DP)
        outcome = runner.run(
            R.plan(TEST_INI, "E4425B", only=["UABUS"]),
            header=RunHeader("E4425B", "US99999999"),
        )
        text = outcome.report.render()
        assert "MODEL NUMBER:  E4425B" in text
        assert "SERIAL NUMBER: US99999999" in text

    def test_default_header_is_empty_but_present(self):
        runner = R.Runner(DryRunTransport(), datapack_dir=DP)
        outcome = runner.run(R.plan(TEST_INI, "E4425B", only=["UABUS"]))
        assert "MODEL NUMBER:  \n" in outcome.report.render()

    def test_elapsed_time_uses_the_injected_clock(self):
        ticks = iter([0.0, 2.0, 2.0, 5.0])
        runner = R.Runner(
            DryRunTransport(), datapack_dir=DP, clock=lambda: next(ticks)
        )
        outcome = runner.run(R.plan(TEST_INI, "E4425B", only=["UABUS", "PHAR"]))
        assert [b.elapsed_s for b in outcome.report.blocks] == [2.0, 3.0]

    def test_conversion_failure_becomes_a_reported_error(self, monkeypatch):
        def explode(*args, **kwargs):
            raise RuntimeError("conversion failed")

        monkeypatch.setattr(R, "build", explode)
        runner = R.Runner(DryRunTransport(), datapack_dir=DP)
        outcome = runner.run(R.plan(TEST_INI, "E4425B", only=["PHAR"]))
        assert "conversion failed" in outcome.results[0].error
        assert outcome.report.blocks[0].incomplete


class TestDryRunHelper:
    def test_dry_run_returns_a_result(self):
        outcome = R.dry_run(TEST_INI, "E4425B", DP, only=["UABUS"])
        assert len(outcome.report.blocks) == 1
        assert not outcome.aborted

    def test_dry_run_writes_a_log(self, tmp_path):
        outcome = R.dry_run(TEST_INI, "E4425B", DP, only=["PHAR", "PPLS"])
        log = tmp_path / "run.log"
        outcome.report.write(log)
        text = log.read_text(encoding="latin-1")
        assert "**** TEST: PHAR  HARMONICS" in text
        assert "**** TEST: PPLS" in text
        assert text.rstrip().endswith("s") or "TOTAL" in text
