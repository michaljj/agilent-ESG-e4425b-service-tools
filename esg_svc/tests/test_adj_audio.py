"""Tests for the eight audio/level/gain adjustments (t14)."""

from __future__ import annotations

import dataclasses
import pathlib

import pytest

from esg_svc.datapacks.parser import load
from esg_svc.procedures.adj_audio import (
    Aaudpth,
    Abrstmd,
    Again,
    Alfout,
    Alnfgain,
    Alvlmtr,
    Apkdet,
    Avblomx,
)
from esg_svc.providers.base import FixedProvider, MeasurementUnavailable
from esg_svc.transport.base import DryRunTransport

DP = pathlib.Path(__file__).resolve().parents[2] / "HP_SVC" / "ESG_APDP" / "DP"

ALL = (Alfout, Apkdet, Aaudpth, Abrstmd, Avblomx, Again, Alnfgain, Alvlmtr)


def make(cls, provider=None):
    datapack = load(DP / cls.datapack_name)
    transport = DryRunTransport()
    return cls(datapack, transport, provider), transport


def fixed(cls, **values):
    return FixedProvider({(cls.name, k): v for k, v in values.items()})


# -- dispatch tables ----------------------------------------------------------


@pytest.mark.parametrize("cls", ALL)
def test_dispatch_table_is_contiguous_from_one(cls):
    enums = sorted(cls.ACTION_ENUM.values())
    assert enums == list(range(1, len(enums) + 1)), cls.name


@pytest.mark.parametrize("cls", ALL)
def test_every_enum_has_a_kind(cls):
    for enum in cls.ACTION_ENUM.values():
        assert enum in cls.ENUM_KIND, f"{cls.name} enum {enum} has no kind"


@pytest.mark.parametrize("cls", ALL)
def test_dispatch_source_names_the_dll(cls):
    assert cls.DISPATCH_SOURCE.startswith(cls.name + ".DLL"), cls.name


@pytest.mark.parametrize("cls", ALL)
def test_every_datapack_action_is_in_the_table(cls):
    procedure, _ = make(cls)
    for point in procedure.points:
        assert point.action in cls.ACTION_ENUM


@pytest.mark.parametrize("cls", ALL)
def test_unknown_action_is_rejected(cls):
    datapack = load(DP / cls.datapack_name)
    block = datapack.block
    block.datapoints[0] = dataclasses.replace(
        block.datapoints[0], name="NOT_AN_ACTION"
    )
    with pytest.raises(ValueError, match="not in the recovered dispatch table"):
        cls(datapack, DryRunTransport())


# -- exact dispatch values ----------------------------------------------------


def test_alfout_enums():
    assert Alfout.ACTION_ENUM == {"LF_OUTPUT_HKUP": 1, "LF_OUTPUT_CAL": 2, "STORE": 3}


def test_apkdet_enums():
    assert Apkdet.ACTION_ENUM == {
        "EXT_INPUT_PK_DET_HKUP": 1,
        "EXT1_PEAK_DET_CAL": 2,
        "EXT2_PEAK_DET_CAL": 3,
        "STORE": 4,
    }


def test_aaudpth_enums():
    assert Aaudpth.ACTION_ENUM == {
        "AM_AUD_PATH_HKUP": 1,
        "LIN_AM_OFST": 2,
        "LIN_BURST_OFST": 3,
        "LOG_BURST_OFST": 4,
        "STORE": 5,
    }


def test_abrstmd_enums():
    assert Abrstmd.ACTION_ENUM == {
        "BURST_MOD_HKUP": 1,
        "BURST_LIN_CAL": 2,
        "STORE": 3,
    }


def test_avblomx_enums():
    assert Avblomx.ACTION_ENUM == {
        "VBLO_BIAS_HKUP": 1,
        "VBLO_MIXER_BIAS_CAL": 2,
        "STORE": 3,
    }


def test_again_enums():
    assert Again.ACTION_ENUM == {
        "GAIN_ADJUST_HKUP": 1,
        "GAIN_ADJUST_CAL": 2,
        "STORE": 3,
    }


def test_alnfgain_enums():
    assert Alnfgain.ACTION_ENUM == {"HOOKUP": 1, "GAIN_ADJUST": 2, "STORE": 3}


def test_alvlmtr_enums():
    assert Alvlmtr.ACTION_ENUM == {
        "LVL_MTR_HKUP": 1,
        "LEVEL_METER_CAL": 2,
        "STORE": 3,
    }


# -- exact SCPI sequences -----------------------------------------------------

PREAMBLE = [":POW:ATT 0dB", ":COUP DC"]


def test_alfout_sequence():
    procedure, transport = make(Alfout)
    procedure.execute()
    assert transport.trace.texts() == PREAMBLE + [":SOUR:LFO:FUNC:SHAP SINE"]


def test_apkdet_sequence_is_preamble_only():
    procedure, transport = make(Apkdet)
    procedure.execute()
    assert transport.trace.texts() == PREAMBLE


def test_aaudpth_sends_the_recovered_burst_block():
    procedure, transport = make(Aaudpth)
    procedure.execute()
    assert transport.trace.texts() == PREAMBLE + [
        "DIAG:BLOCK:BURS:STAT OFF",
        "SOUR:AM1:STAT ON",
        "DIAG:BLOC:BURST:SOUR EXT",
        "DIAG:BLOCK:BURST:STAT ON",
        "DIAG:BLOCK:BURST:SOUR INT",
        "DIAG:BLOCK:BURST:STAT ON",
    ]


def test_aaudpth_preserves_the_original_spelling():
    """BURS / BLOC / BURST are inconsistent in the binary; keep them verbatim."""
    texts = [c for c, _ in Aaudpth.BURST_BLOCK]
    assert "DIAG:BLOCK:BURS:STAT OFF" in texts
    assert "DIAG:BLOC:BURST:SOUR EXT" in texts
    assert "DIAG:BLOCK:BURST:STAT ON" in texts
    assert not any("BURST:STAT OFF" in t for t in texts)


def test_aaudpth_burst_block_has_six_entries():
    assert len(Aaudpth.BURST_BLOCK) == 6


def test_abrstmd_sequence():
    procedure, transport = make(Abrstmd)
    procedure.execute()
    assert transport.trace.texts() == PREAMBLE + [
        "DIAG:BLOC:BURS:STAT ON",
        "DIAG:BLOC:BURS:SOUR INT",
    ]


def test_avblomx_sequence():
    procedure, transport = make(Avblomx)
    procedure.execute()
    assert transport.trace.texts() == PREAMBLE + [
        "DIAG:BLOC:ABUS OP_POW_REF_1",
        "DIAG:BLOC:ABUS ABUS_DISABLE;",
    ]


def test_avblomx_disable_command_keeps_its_semicolon():
    procedure, transport = make(Avblomx)
    procedure.execute()
    assert transport.trace.texts()[-1].endswith(";")


def test_again_brackets_with_iq_auto():
    procedure, transport = make(Again)
    procedure.execute()
    assert transport.trace.texts() == PREAMBLE + [
        "DIAG:BLOC:IQ:ATT:AUTO OFF",
        "DIAG:BLOC:IQ:ATT:AUTO ON",
    ]


def test_alnfgain_brackets_with_iq_auto():
    procedure, transport = make(Alnfgain)
    procedure.execute()
    assert transport.trace.texts() == PREAMBLE + [
        "DIAG:BLOC:IQ:ATT:AUTO OFF",
        "DIAG:BLOC:IQ:ATT:AUTO ON",
    ]


def test_alvlmtr_sequence_is_preamble_only():
    procedure, transport = make(Alvlmtr)
    procedure.execute()
    assert transport.trace.texts() == PREAMBLE


@pytest.mark.parametrize("cls", ALL)
def test_every_command_carries_a_source(cls):
    procedure, transport = make(cls)
    procedure.execute()
    for entry in transport.trace:
        assert entry.source, entry.text


# -- unresolved commands are declared, not invented ---------------------------


def test_alfout_declares_three_unresolved_commands():
    assert len(Alfout.UNRESOLVED) == 3
    assert all("sprintf" in u for u in Alfout.UNRESOLVED)


def test_abrstmd_declares_four_unresolved_cale_commands():
    assert len(Abrstmd.UNRESOLVED) == 4
    assert all("CALE,%lf,DBM" in u for u in Abrstmd.UNRESOLVED)


def test_again_declares_two_unresolved_atten_commands():
    assert len(Again.UNRESOLVED) == 2
    assert all("ATTEN" in u for u in Again.UNRESOLVED)


def test_alnfgain_uses_att_not_atten():
    """ALNFGAIN spells the command differently from AGAIN; both are verbatim."""
    assert all("I:ATT " in u or "Q:ATT " in u for u in Alnfgain.UNRESOLVED)
    assert not any("ATTEN" in u for u in Alnfgain.UNRESOLVED)


def test_procedures_without_unresolved_do_not_define_the_attribute():
    for cls in (Apkdet, Aaudpth, Avblomx, Alvlmtr):
        assert not hasattr(cls, "UNRESOLVED"), cls.name


def test_avblomx_records_both_refusal_messages():
    assert len(Avblomx.REFUSALS) == 2
    assert "adjusment" in Avblomx.REFUSALS[0]  # misspelling is in the original
    assert "H99 rev B" in Avblomx.REFUSALS[1]


def test_alnfgain_records_low_range_message():
    assert Alnfgain.LOW_RANGE_MESSAGE == "DAC Low end range at %lf Mhz"


# -- limits come from the datapack -------------------------------------------


def test_alfout_cal_range_is_upper_half():
    procedure, _ = make(Alfout)
    cal = [p for p in procedure.points if p.action == "LF_OUTPUT_CAL"][0]
    assert (cal.datapoint.ll, cal.datapoint.ul) == (2000.0, 4095.0)
    assert cal.datapoint.units == "DAC #"


def test_apkdet_ranges_are_narrow():
    procedure, _ = make(Apkdet)
    for point in procedure.points:
        if point.action.endswith("_CAL"):
            assert (point.datapoint.ll, point.datapoint.ul) == (20.0, 200.0)


def test_aaudpth_offsets_are_signed():
    procedure, _ = make(Aaudpth)
    for point in procedure.points:
        if point.action.endswith("_OFST"):
            assert (point.datapoint.ll, point.datapoint.ul) == (-50.0, 50.0)


def test_abrstmd_cal_is_a_flag():
    procedure, _ = make(Abrstmd)
    cal = [p for p in procedure.points if p.action == "BURST_LIN_CAL"][0]
    assert cal.datapoint.ll == 0.5
    assert cal.datapoint.ul is None
    assert cal.datapoint.units == "P/F"


def test_avblomx_has_no_limits():
    procedure, _ = make(Avblomx)
    for point in procedure.points:
        assert point.datapoint.ll is None
        assert point.datapoint.ul is None


def test_again_has_no_limits():
    procedure, _ = make(Again)
    for point in procedure.points:
        assert point.datapoint.ll is None


def test_alnfgain_has_no_limits():
    procedure, _ = make(Alnfgain)
    for point in procedure.points:
        assert point.datapoint.ll is None


def test_alvlmtr_has_no_limits():
    procedure, _ = make(Alvlmtr)
    for point in procedure.points:
        assert point.datapoint.ll is None


def test_alnfgain_rows_are_printed():
    """ALNFGAIN is the only adjustment in this group with PRT=ALL."""
    procedure, _ = make(Alnfgain)
    for point in procedure.points:
        assert point.datapoint.prt == "ALL"


def test_other_audio_adjustments_are_not_printed():
    for cls in (Alfout, Apkdet, Aaudpth, Abrstmd, Avblomx, Again, Alvlmtr):
        procedure, _ = make(cls)
        for point in procedure.points:
            assert point.datapoint.prt == "NON", f"{cls.name} {point.action}"


# -- evaluation ---------------------------------------------------------------


def test_in_limits_passes():
    procedure, _ = make(Alfout, fixed(Alfout, LF_OUTPUT_CAL=3000))
    result = procedure.execute()
    cal = [r for r in result.results if r.datapoint.name == "LF_OUTPUT_CAL"][0]
    assert cal.outcome == "PASS"
    assert cal.measured == 3000.0


def test_out_of_limits_fails():
    procedure, _ = make(Alfout, fixed(Alfout, LF_OUTPUT_CAL=1000))
    result = procedure.execute()
    cal = [r for r in result.results if r.datapoint.name == "LF_OUTPUT_CAL"][0]
    assert cal.outcome == "FAIL"


def test_negative_offset_passes_inside_signed_range():
    procedure, _ = make(Aaudpth, fixed(Aaudpth, LIN_AM_OFST=-30))
    result = procedure.execute()
    row = [r for r in result.results if r.datapoint.name == "LIN_AM_OFST"][0]
    assert row.outcome == "PASS"


def test_setup_rows_are_skipped():
    procedure, _ = make(Abrstmd, fixed(Abrstmd, BURST_LIN_CAL=1.0))
    result = procedure.execute()
    for row in result.results:
        if row.datapoint.name in ("BURST_MOD_HKUP", "STORE"):
            assert row.outcome == "SKIPPED"
            assert row.note == "setup step"


def test_missing_measurement_skips():
    procedure, _ = make(Alfout)
    result = procedure.execute()
    cal = [r for r in result.results if r.datapoint.name == "LF_OUTPUT_CAL"][0]
    assert cal.outcome == "SKIPPED"
    assert "needs a measurement provider" in cal.note


def test_provider_unavailable_skips():
    class Unavailable(FixedProvider):
        def measure(self, request):
            raise MeasurementUnavailable("no meter")

    procedure, _ = make(Alfout, Unavailable({}))
    result = procedure.execute()
    cal = [r for r in result.results if r.datapoint.name == "LF_OUTPUT_CAL"][0]
    assert cal.outcome == "SKIPPED"
    assert cal.note == "no meter"


# -- result rendering ---------------------------------------------------------


@pytest.mark.parametrize("cls", ALL)
def test_result_renders_every_datapoint(cls):
    procedure, _ = make(cls)
    result = procedure.execute()
    text = result.render()
    assert f"=== {cls.name}:" in text
    for point in procedure.points:
        assert point.action in text
