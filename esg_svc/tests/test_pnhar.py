"""Tests for the PNHAR procedure port.

Expected values come from ``pnhar.014`` and the dispatch enum recovered from
``PNHAR.DLL`` segment 2.
"""

from __future__ import annotations

from pathlib import Path
import pytest

from esg_svc.datapacks.parser import load
from esg_svc.procedures.phar import UnlockError
from esg_svc.procedures.pnhar import (
    ACTION_ENUM,
    DIGITAL_ONLY,
    ENUM_KIND,
    OFFSET_ENUMS,
    UNUSED_ENUMS,
    VERNIER_MODE,
    Kind,
    Pnhar,
)
from esg_svc.providers.base import FixedProvider


def fixed(value: float) -> FixedProvider:
    """A provider that answers every datapoint with the same value."""
    class _All(FixedProvider):
        def measure(self, request):
            self.requests.append(request)
            return value

    return _All({})
from esg_svc.transport.base import DryRunTransport

DATAPACK = str(Path(__file__).resolve().parents[2] / "HP_SVC" / "ESG_APDP" / "DP" / "pnhar.014")


@pytest.fixture(scope="module")
def datapack():
    return load(DATAPACK)


def make(datapack, provider=None, responses=None):
    t = DryRunTransport(responses or {})
    return Pnhar(datapack, t, provider), t


# -- dispatch table -----------------------------------------------------------


def test_action_enum_matches_binary():
    assert ACTION_ENUM["ERROR CHECK"] == 1
    assert ACTION_ENUM["SPUR_HKUP"] == 2
    assert ACTION_ENUM["FRAC N"] == 3
    assert ACTION_ENUM["F/2"] == 4
    assert ACTION_ENUM["WCDMA"] == 5
    assert ACTION_ENUM["NADC"] == 8
    assert ACTION_ENUM["BBG 2.5 SB"] == 13
    assert ACTION_ENUM["SWP SMALL"] == 27
    assert ACTION_ENUM["STORE"] == 28


def test_enum_values_are_unique():
    values = list(ACTION_ENUM.values())
    assert len(values) == len(set(values))


def test_unused_enums_are_never_assigned():
    for enum in UNUSED_ENUMS:
        assert enum not in ACTION_ENUM.values()
        assert enum not in OFFSET_ENUMS.values()


def test_offset_enums_match_jump_table():
    """Enums 33-40 come from the INDEX-offset jump table, not a string compare."""
    assert OFFSET_ENUMS == {
        -50: 33, -45: 34, -30: 35, -10: 36,
        10: 37, 30: 38, 45: 39, 50: 40,
    }


def test_offset_enums_have_no_action_name():
    named = set(ACTION_ENUM.values())
    for enum in OFFSET_ENUMS.values():
        assert enum not in named


def test_sampler_and_fn_actions_present():
    assert ACTION_ENUM["SAMPLER"] == 42
    assert ACTION_ENUM["FNX2.93"] == 46
    assert ACTION_ENUM["FN FEEDTHRU"] == 54


def test_enum_kind_covers_every_enum():
    for enum in ACTION_ENUM.values():
        assert enum in ENUM_KIND


def test_kind_sets():
    setup = {name for name, e in ACTION_ENUM.items() if ENUM_KIND[e] is Kind.SETUP}
    check = {name for name, e in ACTION_ENUM.items() if ENUM_KIND[e] is Kind.CHECK}
    assert setup == {"SPUR_HKUP", "STORE"}
    assert check == {"ERROR CHECK"}


def test_vernier_mode_includes_mid():
    assert VERNIER_MODE == {"HI": 1, "LO": 2, "MID": 3}


def test_digital_only_actions_are_not_in_datapack(datapack):
    names = {dp.name for dp in datapack.block.datapoints}
    assert not (names & DIGITAL_ONLY)


# -- datapack interpretation --------------------------------------------------


def test_datapoint_count(datapack):
    p, _ = make(datapack)
    assert len(p.points) == 29


def test_first_point_is_hookup(datapack):
    p, _ = make(datapack)
    assert p.points[0].action == "SPUR_HKUP"
    assert p.points[0].kind is Kind.SETUP


def test_last_point_is_store(datapack):
    p, _ = make(datapack)
    assert p.points[-1].action == "STORE"
    assert p.points[-1].kind is Kind.SETUP


def test_vernier_and_frequencies_extracted(datapack):
    p, _ = make(datapack)
    point = p.points[1]
    assert point.vernier in {"HI", "LO", "MID"}
    assert point.rf_freq_mhz is not None
    assert point.spur_freq_mhz is not None


def test_unknown_action_rejected(datapack):
    text = datapack.path.read_text(encoding="latin-1")
    broken = text.replace("SPUR_HKUP", "NOT_AN_ACTION", 1)
    from esg_svc.datapacks.parser import parse_text

    bad = parse_text(broken, datapack.path)
    with pytest.raises(ValueError, match="not in the recovered dispatch table"):
        Pnhar(bad, DryRunTransport())


# -- setup --------------------------------------------------------------------


def test_setup_sends_exact_sequence(datapack):
    p, t = make(datapack)
    p.setup()
    assert t.trace.texts() == [
        ":POW:ATT 0dB",
        ":COUP DC",
        "FM:STATE OFF",
        "PM:STATE OFF",
    ]


def test_setup_commands_carry_sources(datapack):
    p, t = make(datapack)
    p.setup()
    for entry in t.trace:
        assert entry.source, entry.text


# -- unlock check -------------------------------------------------------------


def test_unlock_check_passes_on_zero(datapack):
    p, t = make(datapack, responses={"STAT:QUES:FREQ:EVENT?": "0"})
    p.check_unlock()
    assert t.trace.texts() == [
        "STAT:QUES:FREQ:ENAB 32767",
        "STAT:QUES:FREQ:EVENT?",
    ]


def test_unlock_check_raises_on_nonzero(datapack):
    p, _ = make(datapack, responses={"STAT:QUES:FREQ:EVENT?": "5"})
    with pytest.raises(UnlockError, match="event register 5"):
        p.check_unlock()


def test_unlock_check_raises_on_garbage(datapack):
    p, _ = make(datapack, responses={"STAT:QUES:FREQ:EVENT?": "??"})
    with pytest.raises(UnlockError, match="unparseable"):
        p.check_unlock()


# -- run ----------------------------------------------------------------------


def test_run_without_provider_skips_measurements(datapack):
    p, _ = make(datapack)
    result = p.run()
    assert len(result.results) == 29
    assert result.passed_count == 0
    assert result.failed_count == 0
    assert all(r.outcome.value == "SKIPPED" for r in result.results)


def test_run_measures_with_fixed_provider(datapack):
    p, _ = make(datapack, provider=fixed(-90.0))
    result = p.run()
    measured = [r for r in result.results if r.measured is not None]
    assert len(measured) == 27
    assert result.passed_count == 27


def test_run_fails_out_of_limits(datapack):
    p, _ = make(datapack, provider=fixed(-10.0))
    result = p.run()
    assert result.failed_count == 27


def test_limits_come_from_datapack(datapack):
    p, _ = make(datapack)
    point = p.points[1]
    assert point.datapoint.ul == -80.0 or point.datapoint.ul == -65.0


def test_result_renders_all_points(datapack):
    p, _ = make(datapack, provider=fixed(-90.0))
    text = p.run().render()
    assert "PNHAR" in text
    assert text.count("\n") >= 29
