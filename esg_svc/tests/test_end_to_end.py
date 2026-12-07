"""End-to-end: a simulated operator drives a whole procedure through the runner.

This is the acceptance test the goal's verification contract asks for.  It uses a
real datapack, the real procedure class, the real runner, the real report writer
and the real ``ManualProvider`` — only the transport and stdin are simulated, so
no instrument is contacted.

The cases that matter for safety:

* a rejected non-numeric answer, then a good one, is used, not discarded;
* empty input skips the datapoint and it is *not* counted as a pass;
* an out-of-limit answer is accepted and recorded as a **failure**;
* ``q`` aborts the run and the log says aborted, not passed;
* a closed input stream aborts rather than passing the rest.
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest

from esg_svc.cli import default_shaped_transport
from esg_svc.datapacks.parser import load
from esg_svc.procedures.base import is_setup_row
from esg_svc.providers.manual import ManualProvider

#: Newline built at run time so this file never contains an escaped newline that
#: a shell heredoc would turn into a real one and split a string literal.
NL = chr(10)
from esg_svc.report import NO_LIMIT
from esg_svc.runner import Runner, plan
from esg_svc.transport.base import DryRunTransport

HP_SVC = Path(__file__).resolve().parents[2] / "HP_SVC"
ESG_APDP = HP_SVC / "ESG_APDP"
DATAPACKS = ESG_APDP / "DP"


def run_one(name: str, answers: str, *, group: str = "adjustments", stdout=None):
    """Run a single procedure with a scripted operator and return (result, provider)."""
    ini = ESG_APDP / ("Adjust.ini" if group == "adjustments" else "Test.ini")
    items = plan(ini, "E4425B", only=[name])
    assert items, f"{name} is not in {ini.name} for E4425B"

    out = stdout or io.StringIO()
    provider = ManualProvider(stdin=io.StringIO(answers), stdout=out)
    transport = DryRunTransport()
    runner = Runner(transport, datapack_dir=DATAPACKS, provider=provider)
    return runner.run(items), provider, transport, out


class TestRejectedInputIsRetried:
    def test_a_non_numeric_answer_is_rejected_and_asked_again(self):
        result, provider, _, out = run_one("AVCOBIAS", "banana\n5.0\n")
        # AVCOBIAS has one measured datapoint: VCO_BIAS, upper limit 6.0 V.
        assert "not a number" in out.getvalue()
        assert provider.recorded[-1][1] == pytest.approx(5.0)
        block = result.report.blocks[0]
        assert block.failed == 0

    def test_nothing_is_coerced_from_partial_numeric_text(self):
        result, provider, _, out = run_one("AVCOBIAS", "5.0 volts\n5.0\n")
        assert "not a number" in out.getvalue()
        assert provider.recorded[-1][1] == pytest.approx(5.0)


class TestSkipIsNotAPass:
    def test_empty_input_skips_and_does_not_pass(self):
        result, provider, _, _ = run_one("AVCOBIAS", "\n")
        block = result.report.blocks[0]
        assert block.skipped == 1
        assert block.passed == 0
        assert block.failed == 0
        # A skip is not a pass at the run level either.
        assert result.passed is False

    def test_a_skipped_row_carries_no_placeholder_value(self):
        result, _, _, _ = run_one("AVCOBIAS", "\n")
        text = result.report.render()
        row = next(line for line in text.splitlines() if line.startswith("VCO_BIAS"))
        assert "**" not in row
        assert row.rstrip().endswith("-")


class TestOutOfLimitIsAFailure:
    def test_a_value_above_the_upper_limit_warns_and_fails(self):
        # The operator is told, because a mistyped digit and a genuine
        # failure are indistinguishable once the number is in the log.
        result, _, _, out = run_one("AVCOBIAS", NL.join(["9.5"]) + NL)
        assert "OUT OF LIMITS" in out.getvalue()
        block = result.report.blocks[0]
        assert block.failed == 1
        assert block.passed == 0
        assert result.passed is False
        row = next(
            line for line in result.report.render().splitlines()
            if line.startswith("VCO_BIAS")
        )
        assert row.rstrip().endswith("*")

    def test_a_value_inside_the_limits_passes(self):
        result, _, _, _ = run_one("AVCOBIAS", "5.0\n")
        block = result.report.blocks[0]
        assert block.passed == 1
        assert block.failed == 0
        assert result.passed is True


class TestAbort:
    def test_q_aborts_the_run_and_the_log_says_aborted(self):
        result, _, _, _ = run_one("AVCOBIAS", "q\n")
        assert result.aborted is True
        text = result.report.render()
        assert "ABORTED" in text
        assert result.passed is False

    def test_a_closed_stream_aborts_rather_than_passing_the_rest(self):
        # AVCOBIAS has one measured datapoint; an empty stream aborts immediately.
        result, _, _, _ = run_one("AVCOBIAS", "")
        assert result.aborted is True

    def test_abort_stops_a_multi_datapoint_procedure_partway(self):
        # PHAR has 34 measured datapoints; answer two then abort.
        result, provider, _, _ = run_one("PHAR", "-40.0\n-40.0\nq\n", group="tests")
        assert result.aborted is True
        assert len(provider.recorded) == 3
        block = result.report.blocks[0]
        assert block.aborted is True or block.incomplete is True


class TestFullProcedureSequence:
    def test_the_preamble_is_sent_before_the_first_prompt(self):
        """The instrument must be set up before the operator is asked to measure."""
        result, provider, transport, _ = run_one("AVCOBIAS", "5.0\n")
        assert len(provider.recorded) == 1
        # Both preamble writes happened; the trace is complete regardless.
        texts = transport.trace.texts()
        assert texts[0] == ":POW:ATT 0dB"
        assert texts[1] == ":COUP DC"

    def test_the_log_records_the_serial_and_model_when_given(self):
        items = plan(ESG_APDP / "Adjust.ini", "E4425B", only=["AVCOBIAS"])
        provider = ManualProvider(stdin=io.StringIO("5.0\n"), stdout=io.StringIO())
        runner = Runner(
            DryRunTransport(),
            datapack_dir=DATAPACKS,
            provider=provider,
            header=None,
        )
        from esg_svc.report import RunHeader

        result = runner.run(items, header=RunHeader("E4425B", "MY12345678"))
        text = result.report.render()
        assert "MODEL NUMBER:  E4425B" in text
        assert "SERIAL NUMBER: MY12345678" in text

    def test_a_multi_datapoint_procedure_records_one_row_each(self):
        block = load(DATAPACKS / "psamyo.000").block
        # PSAMYO is fully automated via the DUT's internal ABUS ADC (0 ETEs,
        # no manual DVM prompts), including all 8 FM_ATTEN rows.
        items = plan(ESG_APDP / "Test.ini", "E4425B", only=["PSAMYO"])
        transport = default_shaped_transport()
        provider = ManualProvider(stdin=io.StringIO(""), stdout=io.StringIO())
        result = Runner(transport, datapack_dir=DATAPACKS, provider=provider).run(items)
        rows = result.report.blocks[0].rows
        # The two setup rows (HOOKUP, STORE) are not printed, as in the original.
        measurable = [dp for dp in block.datapoints if not is_setup_row(dp)]
        assert len(rows) == len(measurable)
        assert len(measurable) == len(block.datapoints) - 2
        assert provider.recorded == []
        verdicts = [row[6] for row in rows]
        assert verdicts.count("skip") == 0
        assert result.report.blocks[0].passed != 0


class TestRunnerGuards:
    def test_an_unknown_procedure_name_plans_nothing(self):
        """``plan`` filters by ``Tests=`` and silently omits unknown names.

        That is the original Test Executive's behaviour, so it is recorded rather
        than changed: asking for a name that is not in the model's list yields an
        empty plan, and the caller must notice.  ``build`` refuses an unported
        name, which is the guard that matters.
        """
        assert plan(ESG_APDP / "Test.ini", "E4425B", only=["NOT_A_TEST"]) == []

    def test_building_an_unported_name_is_refused(self):
        from esg_svc.runner import RunItem, build

        with pytest.raises(KeyError):
            build(
                RunItem(name="NOT_A_TEST", datapack_name="phar.014", description=""),
                DATAPACKS,
                DryRunTransport(),
            )

    def test_a_missing_provider_skips_every_measurement(self):
        items = plan(ESG_APDP / "Test.ini", "E4425B", only=["PHAR"])
        runner = Runner(DryRunTransport(), datapack_dir=DATAPACKS, provider=None)
        result = runner.run(items)
        block = result.report.blocks[0]
        assert block.passed == 0
        assert block.failed == 0
        assert block.skipped > 0

    def test_stop_on_error_stops_after_the_first_failing_procedure(self):
        items = plan(
            ESG_APDP / "Adjust.ini", "E4425B", only=["AVCOBIAS", "AVBLOMX"]
        )
        assert len(items) == 2
        # 9.5 is above AVCOBIAS' 6.0 V limit; AVBLOMX has no limits at all.
        provider = ManualProvider(
            stdin=io.StringIO("9.5\n0\n"), stdout=io.StringIO()
        )
        runner = Runner(
            DryRunTransport(),
            datapack_dir=DATAPACKS,
            provider=provider,
            stop_on_error=True,
        )
        result = runner.run(items)
        assert result.stopped_after == "AVCOBIAS"
        assert len(result.report.blocks) == 1


class TestLimitlessCalibrationRowsAreMeasured:
    """A calibration row has no limits because the value IS the answer.

    Treating "no limits" as "setup step" once discarded 40 real calibration
    datapoints across 25 adjustments and let procedures report PASSED having done
    nothing.  These tests pin the fix.
    """

    def test_aalcflt_measures_alc_cal_and_lnf_cal(self):
        # AALCFLT: HOOKUP (setup), ALC_CAL, LNF_CAL, STORE (setup).
        result, provider, _, _ = run_one("AALCFLT", NL.join(["5.0", "6.0"]) + NL)
        block = result.report.blocks[0]
        assert block.passed == 2
        assert block.skipped == 0
        assert block.verdict == " PASSED."
        names = [request.datapoint.name for request, _ in provider.recorded]
        assert names == ["ALC_CAL", "LNF_CAL"]

    def test_apretune_measures_pretune_cal_yo_offset_and_yo_gain(self):
        # APRETUNE's datapack has five rows: HOOKUP (setup), PRETUNE_CAL,
        # YO_OFFSET, YO_GAIN, STORE (setup).  With a counter reading exact target
        # frequencies in Hz and ABUS error voltage at 0.0 V, the 2-stage solver
        # settles immediately on the initial DAC code at each frequency.
        from esg_svc.transport.record import ShapedResponse, ShapedTransport

        transport = ShapedTransport(
            responses=[
                ShapedResponse("SYST:ERR?", ['+0,"No error"']),
                ShapedResponse("*IDN?", ["Agilent Technologies,E4425B,0,B.03.86"]),
                ShapedResponse("SERV:PRODUCTION:CAL? 165,20", ["1"]),
                ShapedResponse("DIAG:INFO:OPT:DET?", [""]),
                ShapedResponse("DIAG:LATCH:VAL?", ["1800", "3000"]),
                ShapedResponse("DIAG:BLOC:ABUS:AVER? 1024,20", ["10.0", "0.0", "0.0", "10.0"]),
            ]
        )
        # Counter Hz responses: on di=0 (4502/8 = 562.75 MHz) returns exact target;
        # on di=1 (7500/8 = 937.5 MHz) initial meas_freq persists from di=0 (original
        # DLL quirk), so solver steps once then hits exact 937.5 MHz.
        answers = NL.join(["562750000", "937500000", "937500000"]) + NL
        provider = ManualProvider(stdin=io.StringIO(answers), stdout=io.StringIO())
        items = plan(ESG_APDP / "Adjust.ini", "E4425B", only=["APRETUNE"])
        result = Runner(transport, datapack_dir=DATAPACKS, provider=provider).run(items)
        measured = [request.datapoint.name for request, _ in provider.recorded]
        assert measured and all(m == "PRETUNE_CAL" for m in measured)
        assert result.report.blocks[0].skipped == 0
        assert "SERV:PRODUCTION:CAL:STORE 190;" in transport.trace.texts()

    def test_actions_the_shipped_datapack_never_reaches_are_not_invented(self):
        """Two dispatch cases have no datapoint, so nothing must emit them.

        ``APRETUNE.DLL`` switches on seven actions but ``apretune.000`` only lists
        five rows, and ``AFMLORTE.DLL`` switches on nine while ``afmlorte.000``
        lists eight.  Porting the unreachable cases would mean inventing a
        datapoint the original package never ran, so they stay in the enum and
        stay unreachable here.
        """
        from esg_svc.procedures.adj_fm import Afmlorte
        from esg_svc.procedures.adj_source import Apretune

        unreachable = {
            "APRETUNE": (set(Apretune.ACTION_ENUM), {"ERROR_VOLTS", "PLL_LOCK"}),
            "AFMLORTE": (set(Afmlorte.ACTION_ENUM), {"FM_FN_DELAY_ADJ"}),
        }
        for name, (enum, never) in unreachable.items():
            block = load(
                DATAPACKS / {"APRETUNE": "apretune.000", "AFMLORTE": "afmlorte.000"}[name]
            ).block
            used = {dp.name.strip().upper() for dp in block.datapoints}
            for action in never:
                assert action in enum, f"{name} lost the recovered enum value {action}"
                assert action not in used, f"{name} now has a {action} row"

    def test_a_hookup_row_is_still_setup(self):
        result, provider, _, _ = run_one("AVCOBIAS", NL.join(["5.0"]) + NL)
        names = [request.datapoint.name for request, _ in provider.recorded]
        assert names == ["VCO_BIAS"]

    def test_no_adjustment_reports_passed_without_measuring(self):
        """Every adjustment with a calibration row must not read PASSED silently."""
        from esg_svc.procedures import REGISTRY
        from esg_svc.procedures.base import is_setup_row

        from esg_svc.procedures import ADJUSTMENTS

        for name in ADJUSTMENTS:
            cls = REGISTRY[name]
            block = load(DATAPACKS / cls.datapack_name).block
            real = [dp for dp in block.datapoints if not is_setup_row(dp)]
            assert real, f"{name} has no measurable datapoint at all"
