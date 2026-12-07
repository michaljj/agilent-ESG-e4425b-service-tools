"""Tests for the ALC / AM-gain / power-level adjustments (t15)."""

from __future__ import annotations

import dataclasses
import io
from pathlib import Path

import pytest

from esg_svc.datapacks.parser import load
from esg_svc.procedures.adj_alc import (
    Aalcbias,
    Aalcadj,
    Aalcflt,
    Aamgn,
    AplaVsa,
)
from esg_svc.providers.base import MeasurementAborted, MeasurementUnavailable
from esg_svc.providers.manual import ManualProvider
from esg_svc.transport.base import DryRunTransport

DATAPACKS = Path(__file__).resolve().parents[2] / "HP_SVC" / "ESG_APDP" / "DP"

ALL = (Aalcbias, Aalcadj, AplaVsa, Aalcflt, Aamgn)


def make(cls, provider=None):
    return cls(load(DATAPACKS / cls.datapack_name), DryRunTransport(), provider)


class Fixed:
    """Provider that returns one value for every request."""

    def __init__(self, value):
        self.value = value
        self.requests = []

    def measure(self, request):
        self.requests.append(request)
        return self.value


# -- dispatch tables --------------------------------------------------------


@pytest.mark.parametrize("cls", [c for c in ALL if c is not AplaVsa])
def test_dispatch_enum_is_contiguous_from_one(cls):
    values = sorted(cls.ACTION_ENUM.values())
    assert values[0] == 1
    for previous, current in zip(values, values[1:]):
        assert current == previous + 1, f"{cls.__name__} has a gap at {current}"


def test_apla_vsa_enum_is_deliberately_not_contiguous():
    """APLA_VSA assigns 1, 2 then 8; enums 3-7 are never assigned."""
    values = sorted(AplaVsa.ACTION_ENUM.values())
    assert values == [1, 2, 8]
    assert set(range(3, 8)) == set(AplaVsa.UNUSED_ENUMS)


@pytest.mark.parametrize("cls", ALL)
def test_every_enum_has_a_kind(cls):
    assert set(cls.ACTION_ENUM.values()) == set(cls.ENUM_KIND)


@pytest.mark.parametrize("cls", ALL)
def test_dispatch_source_names_the_dll(cls):
    assert cls.DISPATCH_SOURCE.startswith(cls.name + ".DLL")


@pytest.mark.parametrize("cls", ALL)
def test_every_datapack_action_is_in_the_table(cls):
    procedure = make(cls)
    for point in procedure.points:
        assert point.action in cls.ACTION_ENUM


@pytest.mark.parametrize("cls", ALL)
def test_unknown_action_is_rejected(cls):
    datapack = load(DATAPACKS / cls.datapack_name)
    block = datapack.block
    broken = dataclasses.replace(block.datapoints[0], name="NOT_AN_ACTION")
    patched = dataclasses.replace(
        block, datapoints=[broken] + list(block.datapoints[1:])
    )
    with pytest.raises(ValueError, match="not in the recovered dispatch table"):
        cls(dataclasses.replace(datapack, blocks=[patched]), DryRunTransport())


# -- exact enum tables ------------------------------------------------------


def test_aalcbias_enum():
    assert Aalcbias.ACTION_ENUM == {
        "ALC_DRVR_BIAS_HKUP": 1,
        "ALC_MOD_DRIVER_BIAS_CAL": 2,
        "STORE": 3,
    }


def test_aalcadj_enum():
    assert Aalcadj.ACTION_ENUM == {
        "ALC_HKUP": 1,
        "ALC_CALIBRATION": 2,
        "STORE": 3,
    }


def test_apla_vsa_store_is_enum_eight_not_three():
    assert AplaVsa.ACTION_ENUM == {"HOOKUP": 1, "MEASPWR": 2, "STORE": 8}
    assert AplaVsa.UNUSED_ENUMS == (3, 4, 5, 6, 7)


def test_aalcflt_enum():
    assert Aalcflt.ACTION_ENUM == {
        "HOOKUP": 1,
        "ALC_CAL": 2,
        "LNF_CAL": 3,
        "STORE": 4,
    }


def test_aamgn_enum():
    assert Aamgn.ACTION_ENUM == {
        "AM_GAIN_HKUP": 1,
        "AM_DAC_1_GAIN": 2,
        "AM_DAC_2_GAIN": 3,
        "STORE": 4,
    }


# -- preamble ---------------------------------------------------------------


@pytest.mark.parametrize("cls", ALL)
def test_preamble_is_zero_attenuator_then_coupling(cls):
    procedure = make(cls)
    procedure.setup()
    texts = procedure.transport.trace.texts()
    assert texts[:2] == [":POW:ATT 0dB", ":COUP DC"]


@pytest.mark.parametrize("cls", ALL)
def test_preamble_carries_driver_sources(cls):
    procedure = make(cls)
    procedure.setup()
    for entry in list(procedure.transport.trace)[:2]:
        # The preamble literal lives in this procedure's own DLL, not in the
        # driver: every procedure DLL carries its own copy because the Borland
        # segment immediate must point at the caller's data segment.
        dll, address = entry.source.split()
        # The DLL name is the procedure's own, e.g. APLA_VSA.DLL for AplaVsa.
        assert dll.upper() == f"{cls.datapack_name.split('.')[0].upper()}.DLL"
        assert ":" in address



# -- AALCBIAS ---------------------------------------------------------------


def test_aalcbias_setup_sequence_is_exact():
    procedure = make(Aalcbias)
    procedure.setup()
    texts = procedure.transport.trace.texts()
    assert texts == [
        ":POW:ATT 0dB",
        ":COUP DC",
        "DIAG:BLOC:LNF:AUTO OFF",
        "DIAG:BLOC:ABUS OP_LOOP_INT;",
        "DIAG:BLOC:IQ:ATTEN:AUTO OFF;",
        "DIAG:BLOC:ABUS OP_POW_REF_1;",
    ]


def test_aalcbias_teardown_sequence_is_exact():
    procedure = make(Aalcbias)
    procedure.teardown()
    assert procedure.transport.trace.texts() == [
        "DIAG:BLOC:IQ:ATT:AUTO ON;",
        "DIAG:BLOC:ABUS ABUS_DISABLE;",
    ]


def test_aalcbias_keeps_the_atten_spelling_difference():
    """OFF uses IQ:ATTEN:AUTO, ON uses IQ:ATT:AUTO.  Both are in the binary."""
    setup = [text for text, _ in Aalcbias.SETUP_COMMANDS]
    teardown = [text for text, _ in Aalcbias.TEARDOWN_COMMANDS]
    assert "DIAG:BLOC:IQ:ATTEN:AUTO OFF;" in setup
    assert "DIAG:BLOC:IQ:ATT:AUTO ON;" in teardown
    assert "DIAG:BLOC:IQ:ATT:AUTO OFF;" not in setup
    assert "DIAG:BLOC:IQ:ATTEN:AUTO ON;" not in teardown


def test_aalcbias_records_the_unreachable_jump_table():
    joined = " ".join(Aalcbias.UNRESOLVED)
    assert "I:ATTEN" in joined
    assert "Q:ATTEN" in joined
    assert "jump-table" in joined


# -- AALCADJ ----------------------------------------------------------------


def test_aalcadj_has_no_complete_dut_command():
    """Only the prompt literal 'CAL' is a complete send in the whole DLL."""
    assert not hasattr(Aalcadj, "SETUP_COMMANDS")
    assert not hasattr(Aalcadj, "TEARDOWN_COMMANDS")


def test_aalcadj_records_the_out_of_spec_message():
    assert "out-of-spec" in Aalcadj.OUT_OF_SPEC_MESSAGE
    assert "ALC Reference Dac Sensitivity" in Aalcadj.OUT_OF_SPEC_MESSAGE


def test_aalcadj_records_the_sprintf_commands():
    joined = " ".join(Aalcadj.UNRESOLVED)
    assert "ALC_DET,%10.10lf" in joined


# -- APLA_VSA ---------------------------------------------------------------


def test_apla_vsa_setup_and_teardown():
    procedure = make(AplaVsa)
    procedure.setup()
    procedure.teardown()
    assert procedure.transport.trace.texts() == [
        ":POW:ATT 0dB",
        ":COUP DC",
        "DIAG:BLOC:LNF:AUTO OFF",
        "DIAG:BLOC:LNF:AUTO ON",
    ]


def test_apla_vsa_analyser_commands_are_recorded_but_not_emitted():
    procedure = make(AplaVsa)
    procedure.setup()
    procedure.teardown()
    emitted = procedure.transport.trace.texts()
    for command, _ in AplaVsa.ANALYSER_COMMANDS:
        assert command not in emitted


def test_apla_vsa_analyser_command_list_is_complete():
    texts = [text for text, _ in AplaVsa.ANALYSER_COMMANDS]
    assert "INSTRUMENT MODE=SCALAR" in texts
    assert "MARKER TO REFERENCE=TRACE 1" in texts
    assert "CALC1:MARK:MAX:TRAC ON" in texts
    assert len(texts) == 16


# -- AALCFLT ----------------------------------------------------------------


def test_aalcflt_setup_sequence_is_exact():
    procedure = make(Aalcflt)
    procedure.setup()
    assert procedure.transport.trace.texts() == [
        ":POW:ATT 0dB",
        ":COUP DC",
        "DIAG:BLOC:LNF:AUTO OFF",
        "DIAG:BLOC:LNF:AUTO ON",
        "DIAG:BLOC:IQ:ATT:AUTO ON;",
        "DIAG:BLOC:LNF:AUTO ON",
        "DIAG:BLOC:IQ:ATTEN:AUTO OFF;",
    ]


def test_aalcflt_sends_lnf_auto_on_twice():
    """The DLL really does send LNF:AUTO ON at 0x04b1 and again at 0x053b."""
    texts = [text for text, _ in Aalcflt.SETUP_COMMANDS]
    assert texts.count("DIAG:BLOC:LNF:AUTO ON") == 2


def test_aalcflt_records_the_sprintf_commands():
    joined = " ".join(Aalcflt.UNRESOLVED)
    assert "I:ATTEN" in joined
    assert "Q:ATTEN" in joined


# -- AAMGN ------------------------------------------------------------------


def test_aamgn_has_no_complete_dut_command():
    assert not hasattr(Aamgn, "SETUP_COMMANDS")
    assert not hasattr(Aamgn, "TEARDOWN_COMMANDS")


def test_aamgn_limits_come_from_the_datapack():
    procedure = make(Aamgn)
    gains = [p for p in procedure.points if p.kind.value == "dac"]
    assert len(gains) == 2
    for point in gains:
        assert point.datapoint.ll == pytest.approx(-10.1)
        assert point.datapoint.ul == pytest.approx(-9.9)
        assert point.datapoint.units == "DBM"


# -- run behaviour ----------------------------------------------------------


def test_apla_vsa_in_limits_passes():
    procedure = make(AplaVsa, Fixed(0.75))
    result = procedure.execute()
    measured = [r for r in result.results if r.outcome.value == "PASS"]
    assert len(measured) == 1


def test_apla_vsa_out_of_limits_fails():
    procedure = make(AplaVsa, Fixed(0.2))
    result = procedure.execute()
    assert result.failed_count == 1


def test_aamgn_in_limits_passes():
    procedure = make(Aamgn, Fixed(-10.0))
    result = procedure.execute()
    assert result.passed_count == 2


def test_aamgn_out_of_limits_fails():
    procedure = make(Aamgn, Fixed(-9.0))
    result = procedure.execute()
    assert result.failed_count == 2


@pytest.mark.parametrize("cls", ALL)
def test_setup_rows_are_skipped_not_measured(cls):
    procedure = make(cls, Fixed(1.0))
    result = procedure.execute()
    for point, outcome in zip(procedure.points, result.results):
        if point.kind.value == "setup":
            assert outcome.outcome.value == "SKIPPED"
            assert outcome.note == "setup step"


@pytest.mark.parametrize("cls", ALL)
def test_missing_provider_skips_rather_than_passes(cls):
    procedure = make(cls, None)
    result = procedure.execute()
    assert result.passed_count == 0
    assert result.failed_count == 0


def test_provider_unavailable_skips_with_the_message():
    class Unavailable:
        def measure(self, request):
            raise MeasurementUnavailable("no meter attached")

    procedure = make(Aamgn, Unavailable())
    result = procedure.execute()
    skipped = [r for r in result.results if r.outcome.value == "SKIPPED"]
    assert any("no meter attached" in (r.note or "") for r in skipped)


def test_abort_propagates_out_of_execute():
    class Aborting:
        def measure(self, request):
            raise MeasurementAborted("operator stopped")

    procedure = make(Aamgn, Aborting())
    with pytest.raises(MeasurementAborted):
        procedure.execute()


def test_manual_prompt_names_action_and_limits(capsys, monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    procedure = make(Aamgn, ManualProvider())
    with pytest.raises(MeasurementAborted):
        procedure.run()
    out = capsys.readouterr().out
    assert "AM_DAC_1_GAIN" in out
    assert "-10.1" in out
    assert "-9.9" in out
    assert "DBM" in out


def test_result_renders_every_datapoint():
    procedure = make(Aalcflt, Fixed(1.0))
    result = procedure.execute()
    rendered = result.render()
    for point in procedure.points:
        assert point.action in rendered
