"""Tests for the PPLA_VSA procedure port.

Expected values come from ``ppla_vsa.014`` and the dispatch enum recovered from
``PPLA_VSA.DLL`` segment 2.
"""

from __future__ import annotations

from pathlib import Path
import pytest

from esg_svc.datapacks.parser import load, parse_text
from esg_svc.procedures.ppla_vsa import (
    ACTION_ENUM,
    ANALYSER_COMMANDS,
    ENUM_KIND,
    REFERENCE_LEVELS,
    SKIP_PROMPTS,
    UNRESOLVED_OPTION,
    Kind,
    PplaVsa,
)
from esg_svc.providers.base import FixedProvider
from esg_svc.transport.base import DryRunTransport

DATAPACK = str(Path(__file__).resolve().parents[2] / "HP_SVC" / "ESG_APDP" / "DP" / "ppla_vsa.014")


@pytest.fixture(scope="module")
def datapack():
    return load(DATAPACK)


def fixed(value: float) -> FixedProvider:
    class _All(FixedProvider):
        def measure(self, request):
            self.requests.append(request)
            return value

    return _All({})


def make(datapack, provider=None):
    t = DryRunTransport()
    return PplaVsa(datapack, t, provider), t


# -- dispatch table -----------------------------------------------------------


def test_action_enum_matches_binary():
    assert ACTION_ENUM == {
        "PLA_HKUP": 1,
        "MEASPWR": 2,
        "STORE_REF": 3,
        "SETUP_2": 4,
        "SET_REF": 5,
        "SETUP_3": 6,
        "SETUP_4": 7,
        "STORE": 8,
    }


def test_enum_kind_covers_every_enum():
    for enum in ACTION_ENUM.values():
        assert enum in ENUM_KIND


def test_only_measpwr_is_a_measurement():
    meas = {n for n, e in ACTION_ENUM.items() if ENUM_KIND[e] is Kind.MEAS}
    assert meas == {"MEASPWR"}


def test_reference_levels_match_binary():
    assert REFERENCE_LEVELS == {
        0: -60.0,
        1: -100.0,
        2: -110.0,
        3: -120.0,
        4: -127.0,
    }


def test_analyser_commands_recorded():
    assert ANALYSER_COMMANDS["calibrate"] == ("AUTO CAL=ONCE", "AUTO ZERO CAL=ONCE")
    assert ANALYSER_COMMANDS["marker_read"] == ("?MARKER Y",)
    assert ANALYSER_COMMANDS["receiver_high"] == ("RECEIVER TYPE=HIGH",)


def test_skip_prompts_are_verbatim():
    assert SKIP_PROMPTS[0] == (
        "%Skip 100KHz to 10MHz frequency range. Proceed to next setup.%"
    )
    assert SKIP_PROMPTS[1] == (
        "%Skip 10MHz to 2GHz frequency range. Proceed to next setup.%"
    )


# -- datapack interpretation --------------------------------------------------


def test_datapoint_count(datapack):
    p, _ = make(datapack)
    assert len(p.points) == 168


def test_measurement_count(datapack):
    p, _ = make(datapack)
    assert len([x for x in p.points if x.kind is Kind.MEAS]) == 145


def test_first_point_is_hookup(datapack):
    p, _ = make(datapack)
    assert p.points[0].action == "PLA_HKUP"
    assert p.points[0].kind is Kind.SETUP


def test_last_point_is_store(datapack):
    p, _ = make(datapack)
    assert p.points[-1].action == "STORE"
    assert p.points[-1].kind is Kind.SETUP


def test_frequency_and_amplitude_extracted(datapack):
    p, _ = make(datapack)
    point = p.points[1]
    assert point.freq_mhz == ".277"
    assert point.ampl_dbm == "17"


def test_unb_rows_are_flagged(datapack):
    p, _ = make(datapack)
    unb = [x for x in p.points if x.limits_overridden]
    assert len(unb) == 12
    assert all(x.datapoint.option == UNRESOLVED_OPTION for x in unb)


def test_unb_rows_keep_their_limits(datapack):
    """The port applies the datapack limit even where the DLL may not."""
    p, _ = make(datapack)
    unb = [x for x in p.points if x.limits_overridden]
    for point in unb:
        assert point.datapoint.ll is not None
        assert point.datapoint.ul is not None


def test_unknown_action_rejected(datapack):
    text = datapack.path.read_text(encoding="latin-1")
    broken = text.replace("PLA_HKUP", "NOT_AN_ACTION", 1)
    bad = parse_text(broken, datapack.path)
    with pytest.raises(ValueError, match="not in the recovered dispatch table"):
        PplaVsa(bad, DryRunTransport())


# -- setup --------------------------------------------------------------------


def test_setup_sends_exact_sequence(datapack):
    p, t = make(datapack)
    p.setup()
    assert t.trace.texts() == [":POW:ATT 0dB", ":COUP DC"]


def test_setup_commands_carry_sources(datapack):
    p, t = make(datapack)
    p.setup()
    for entry in t.trace:
        assert entry.source, entry.text


# -- run ----------------------------------------------------------------------


def test_run_without_provider_skips_measurements(datapack):
    p, _ = make(datapack)
    result = p.run()
    assert len(result.results) == 168
    assert result.passed_count == 0
    assert result.failed_count == 0
    assert all(r.outcome.value == "SKIPPED" for r in result.results)


def test_run_measures_with_fixed_provider(datapack):
    p, _ = make(datapack, provider=fixed(0.0))
    result = p.run()
    measured = [r for r in result.results if r.measured is not None]
    assert len(measured) == 145


def test_run_fails_out_of_limits(datapack):
    p, _ = make(datapack, provider=fixed(100.0))
    result = p.run()
    assert result.failed_count == 145


def test_unb_rows_carry_a_note(datapack):
    p, _ = make(datapack, provider=fixed(0.0))
    result = p.run()
    noted = [r for r in result.results if r.note and "UNB row" in r.note]
    assert len(noted) == 12


def test_result_renders_all_points(datapack):
    p, _ = make(datapack, provider=fixed(0.0))
    text = p.run().render()
    assert "PPLA_VSA" in text
    assert text.count("\n") >= 168
