"""Tests for the nine FM/PM path adjustments (t13)."""

from __future__ import annotations

import dataclasses
import pathlib

import pytest

from esg_svc.datapacks.parser import load
from esg_svc.procedures.adj_fm import (
    Adcfm,
    Afmbndof,
    Afminv,
    Afmlorte,
    Afmofs,
    Afmpath,
    Afmrto,
    Amdsrcgn,
    Ayofreq,
)
from esg_svc.providers.base import FixedProvider, MeasurementUnavailable
from esg_svc.transport.base import DryRunTransport

DP = pathlib.Path(__file__).resolve().parents[2] / "HP_SVC" / "ESG_APDP" / "DP"

ALL = (Afmofs, Afmpath, Afmbndof, Afminv, Afmrto, Amdsrcgn, Afmlorte, Ayofreq, Adcfm)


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


def test_afmofs_enums():
    assert Afmofs.ACTION_ENUM == {"HOOKUP": 1, "CAL": 2, "VERIFY": 3, "STORE": 4}


def test_afmpath_enums():
    assert Afmpath.ACTION_ENUM == {
        "HOOKUP": 1,
        "FM1_EXT1_AC_": 2,
        "FM1_EXT1_DC_": 3,
        "FM1_EXT2_AC_": 4,
        "FM1_EXT2_DC_": 5,
        "FM1_INT_MOD_": 6,
        "FM1_OFF_OFST": 7,
        "FM2_EXT1_AC_": 8,
        "FM2_EXT1_DC_": 9,
        "FM2_EXT2_AC_": 10,
        "FM2_EXT2_DC_": 11,
        "FM2_INT_MOD_": 12,
        "STORE": 13,
    }


def test_afmbndof_enums():
    assert Afmbndof.ACTION_ENUM == {"HOOKUP": 1, "CAL": 2, "STORE": 3}


def test_afminv_enums():
    assert Afminv.ACTION_ENUM == {"HOOKUP": 1, "CAL": 2, "STORE": 3}


def test_afmrto_enums():
    assert Afmrto.ACTION_ENUM == {"HOOKUP": 1, "CAL": 2, "STORE": 3}


def test_amdsrcgn_enums():
    assert Amdsrcgn.ACTION_ENUM == {
        "HOOKUP": 1,
        "INT_MOD_CAL": 2,
        "EXT1_MOD_CAL": 3,
        "EXT2_MOD_CAL": 4,
        "OFF_MOD_CAL": 5,
        "STORE": 6,
    }


def test_afmlorte_enums():
    assert Afmlorte.ACTION_ENUM == {
        "HOOKUP": 1,
        "FM_FN_COARSE": 2,
        "FM_YO_COARSE": 3,
        "FM_FN_DELAY_ADJ": 4,
        "FM_FN_FINE": 5,
        "FM_YO_FINE": 6,
        "PM1_FN_NORMAL_BW": 7,
        "PM2_FN_WIDE_BW": 8,
        "STORE": 9,
    }


def test_afmlorte_enum_order_differs_from_datapack_order():
    procedure, _ = make(Afmlorte)
    names = [p.action for p in procedure.points]
    assert names.index("FM_FN_FINE") < names.index("FM_YO_FINE")
    assert Afmlorte.ACTION_ENUM["FM_FN_DELAY_ADJ"] < Afmlorte.ACTION_ENUM["FM_FN_FINE"]


def test_ayofreq_enums():
    assert Ayofreq.ACTION_ENUM == {
        "HOOKUP": 1,
        "YO_FREQ_COMP_CAL": 2,
        "FREQ_COMP_LO_ERROR": 3,
        "FREQ_COMP_HI_ERROR": 4,
        "STORE": 5,
    }


def test_adcfm_enums():
    assert Adcfm.ACTION_ENUM == {
        "DC_FM_HKUP": 1,
        "DCFM_CAL": 2,
        "DCFM_VERIFY": 3,
        "STORE": 4,
    }


# -- exact SCPI sequences -----------------------------------------------------


def test_afmofs_sequence():
    procedure, transport = make(Afmofs)
    procedure.execute()
    assert transport.trace.texts() == [":POW:ATT 0dB", ":COUP DC", ":FM:STATE ON"]


def test_afmpath_sequence():
    procedure, transport = make(Afmpath)
    procedure.execute()
    assert transport.trace.texts() == [
        ":POW:ATT 0dB",
        ":COUP DC",
        ":FM:EXT:COUP DC",
        ":FM:STATE ON",
    ]


def test_afmbndof_sequence():
    procedure, transport = make(Afmbndof)
    procedure.execute()
    assert transport.trace.texts() == [":POW:ATT 0dB", ":COUP DC", ":FM:STATE ON"]


def test_afminv_sequence():
    procedure, transport = make(Afminv)
    procedure.execute()
    assert transport.trace.texts() == [
        ":POW:ATT 0dB",
        ":COUP DC",
        ":FM:EXT:COUP DC",
        ":FM:STATE ON",
    ]


def test_afmrto_sequence():
    procedure, transport = make(Afmrto)
    procedure.execute()
    assert transport.trace.texts() == [
        ":POW:ATT 0dB",
        ":COUP DC",
        ":FM:EXT:COUP DC",
        ":FM:STATE ON",
    ]


def test_amdsrcgn_sequence_is_preamble_only():
    procedure, transport = make(Amdsrcgn)
    procedure.execute()
    assert transport.trace.texts() == [":POW:ATT 0dB", ":COUP DC"]


def test_afmlorte_uses_ac_coupling():
    procedure, transport = make(Afmlorte)
    procedure.execute()
    assert transport.trace.texts() == [
        ":POW:ATT 0dB",
        ":COUP DC",
        ":FM:EXT:COUP AC",
        ":PM:EXT:COUP AC",
    ]


def test_ayofreq_sequence_is_preamble_only():
    procedure, transport = make(Ayofreq)
    procedure.execute()
    assert transport.trace.texts() == [":POW:ATT 0dB", ":COUP DC"]


def test_adcfm_disables_second_fm_path():
    procedure, transport = make(Adcfm)
    procedure.execute()
    assert transport.trace.texts() == [
        ":POW:ATT 0dB",
        ":COUP DC",
        ":FM:EXT:COUP DC",
        ":FM:STATE ON",
        ":FM2:STATE OFF",
    ]


@pytest.mark.parametrize("cls", ALL)
def test_every_command_carries_a_source(cls):
    procedure, transport = make(cls)
    procedure.execute()
    for entry in transport.trace:
        assert entry.source, entry.text


# -- limits come from the datapack -------------------------------------------


def test_afmofs_limits():
    procedure, _ = make(Afmofs)
    by_name = {p.action: p.datapoint for p in procedure.points}
    assert (by_name["CAL"].ll, by_name["CAL"].ul) == (50.0, 205.0)
    assert by_name["CAL"].units == "DAC#"
    assert (by_name["VERIFY"].ll, by_name["VERIFY"].ul) == (-500.0, 500.0)
    assert by_name["VERIFY"].units == "Hz"


def test_afmpath_fm1_and_fm2_ranges_differ():
    procedure, _ = make(Afmpath)
    by_name = {p.action: p.datapoint for p in procedure.points}
    assert (by_name["FM1_EXT1_AC_"].ll, by_name["FM1_EXT1_AC_"].ul) == (50.0, 205.0)
    assert (by_name["FM2_EXT1_AC_"].ll, by_name["FM2_EXT1_AC_"].ul) == (-20.0, 20.0)


def test_afmbndof_is_twelve_bit():
    procedure, _ = make(Afmbndof)
    cal = [p for p in procedure.points if p.action == "CAL"][0]
    assert (cal.datapoint.ll, cal.datapoint.ul) == (0.0, 4095.0)


def test_afminv_is_signed():
    procedure, _ = make(Afminv)
    cal = [p for p in procedure.points if p.action == "CAL"][0]
    assert (cal.datapoint.ll, cal.datapoint.ul) == (-20.0, 20.0)


def test_amdsrcgn_off_source_has_wider_lower_bound():
    procedure, _ = make(Amdsrcgn)
    by_name = {p.action: p.datapoint for p in procedure.points}
    assert by_name["INT_MOD_CAL"].ll == 1.07
    assert by_name["OFF_MOD_CAL"].ll == 0.99
    for name in ("INT_MOD_CAL", "EXT1_MOD_CAL", "EXT2_MOD_CAL", "OFF_MOD_CAL"):
        assert by_name[name].ul == 1.20


def test_afmlorte_rows_are_flags():
    procedure, _ = make(Afmlorte)
    for point in procedure.points:
        if point.action in ("HOOKUP", "STORE"):
            continue
        assert point.datapoint.ll == 0.5
        assert point.datapoint.ul is None
        assert point.datapoint.units == "P/F"


def test_afmlorte_carries_rate_and_deviation():
    procedure, _ = make(Afmlorte)
    by_name = {p.action: p.datapoint for p in procedure.points}
    assert by_name["FM_FN_COARSE"].arg(procedure.block.columns, "RATE_KHZ") == "4"
    assert by_name["FM_FN_COARSE"].arg(procedure.block.columns, "DEV_KHZ_RAD") == "15"
    assert by_name["FM_YO_FINE"].arg(procedure.block.columns, "RATE_KHZ") == "100"
    assert by_name["FM_YO_FINE"].arg(procedure.block.columns, "DEV_KHZ_RAD") == "1000"


def test_ayofreq_error_limits_are_one_db():
    procedure, _ = make(Ayofreq)
    by_name = {p.action: p.datapoint for p in procedure.points}
    for name in ("FREQ_COMP_LO_ERROR", "FREQ_COMP_HI_ERROR"):
        assert (by_name[name].ll, by_name[name].ul) == (-1.0, 1.0)
        assert by_name[name].units == "dB"


def test_adcfm_verify_limit_is_tight():
    procedure, _ = make(Adcfm)
    verify = [p for p in procedure.points if p.action == "DCFM_VERIFY"][0]
    assert (verify.datapoint.ll, verify.datapoint.ul) == (-0.03, 0.03)
    assert verify.datapoint.units == "%ERR"


# -- evaluation ---------------------------------------------------------------


def test_in_limits_passes():
    procedure, _ = make(Afmbndof, fixed(Afmbndof, CAL=2048))
    result = procedure.execute()
    cal = [r for r in result.results if r.datapoint.name == "CAL"][0]
    assert cal.outcome == "PASS"
    assert cal.measured == 2048.0


def test_out_of_limits_fails():
    procedure, _ = make(Afmbndof, fixed(Afmbndof, CAL=5000))
    result = procedure.execute()
    cal = [r for r in result.results if r.datapoint.name == "CAL"][0]
    assert cal.outcome == "FAIL"


def test_negative_dac_passes_inside_signed_range():
    procedure, _ = make(Afminv, fixed(Afminv, CAL=-15))
    result = procedure.execute()
    cal = [r for r in result.results if r.datapoint.name == "CAL"][0]
    assert cal.outcome == "PASS"


def test_setup_rows_are_skipped():
    procedure, _ = make(Adcfm, fixed(Adcfm, DCFM_CAL=1.0, DCFM_VERIFY=0.0))
    result = procedure.execute()
    for row in result.results:
        if row.datapoint.name in ("DC_FM_HKUP", "STORE"):
            assert row.outcome == "SKIPPED"
            assert row.note == "setup step"


def test_missing_measurement_skips():
    procedure, _ = make(Afmbndof)
    result = procedure.execute()
    cal = [r for r in result.results if r.datapoint.name == "CAL"][0]
    assert cal.outcome == "SKIPPED"
    assert "needs a measurement provider" in cal.note


def test_provider_unavailable_skips():
    class Unavailable(FixedProvider):
        def measure(self, request):
            raise MeasurementUnavailable("no meter")

    procedure, _ = make(Afmbndof, Unavailable({}))
    result = procedure.execute()
    cal = [r for r in result.results if r.datapoint.name == "CAL"][0]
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
