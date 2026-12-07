"""Tests for the PHAR procedure port.

Expected values come from ``phar.014`` and the dispatch enum recovered from
``PHAR.DLL`` segment 2.
"""

from __future__ import annotations

from pathlib import Path
import pytest

from esg_svc.datapacks.parser import load, parse_text
from esg_svc.procedures.phar import (
    ACTION_ENUM,
    ENUM_KIND,
    VERNIER_MODE,
    Kind,
    Phar,
    UnlockError,
)
from esg_svc.providers.base import FixedProvider
from esg_svc.transport.base import DryRunTransport

DATAPACK = str(Path(__file__).resolve().parents[2] / "HP_SVC" / "ESG_APDP" / "DP" / "phar.014")


@pytest.fixture(scope="module")
def datapack():
    return load(DATAPACK)


def make(datapack, provider=None, responses=None):
    t = DryRunTransport(responses or {})
    return Phar(datapack, t, provider), t


# -- dispatch table -----------------------------------------------------------


def test_action_enum_matches_binary():
    assert ACTION_ENUM == {
        "ERROR CHECK": 1,
        "HARM_HKUP": 2,
        "HARM": 3,
        "STORE": 6,
    }


def test_enum_kind_covers_every_enum():
    assert set(ENUM_KIND) == set(ACTION_ENUM.values())


def test_vernier_mode_matches_binary():
    """DAT_1030_8906 is 1 for HI and 2 for LO."""
    assert VERNIER_MODE == {"HI": 1, "LO": 2}


def test_vernier_values_in_datapack_are_known(datapack):
    p, _ = make(datapack)
    seen = {x.vernier for x in p.points if x.vernier}
    assert seen <= set(VERNIER_MODE)


# -- datapack interpretation --------------------------------------------------


def test_all_36_datapoints_are_interpreted(datapack):
    p, _ = make(datapack)
    assert len(p.points) == 36


def test_first_row_is_hookup(datapack):
    p, _ = make(datapack)
    assert p.points[0].action == "HARM_HKUP"
    assert p.points[0].kind is Kind.SETUP


def test_last_row_is_store(datapack):
    p, _ = make(datapack)
    assert p.points[-1].action == "STORE"
    assert p.points[-1].kind is Kind.SETUP


def test_harm_rows_carry_frequency_and_harmonic_number(datapack):
    p, _ = make(datapack)
    row = next(x for x in p.points if x.action == "HARM")
    assert row.freq_mhz == ".25"
    assert row.harm_no == "2"
    assert row.vernier == "HI"


def test_both_vernier_bands_present(datapack):
    p, _ = make(datapack)
    bands = {x.vernier for x in p.points if x.action == "HARM"}
    assert bands == {"HI", "LO"}


def test_unknown_action_is_rejected(datapack):
    text = datapack.path.read_text(encoding="latin-1")
    broken = text.replace("HARM;HI;.25;2", "BOGUS;HI;.25;2")
    with pytest.raises(ValueError, match="not in the recovered dispatch table"):
        Phar(parse_text(broken), DryRunTransport())


def test_limit_is_minus_30_dbc(datapack):
    p, _ = make(datapack)
    row = next(x for x in p.points if x.action == "HARM")
    assert row.datapoint.ll is None
    assert row.datapoint.ul == -30
    assert row.datapoint.units == "dBc"


# -- SCPI ---------------------------------------------------------------------


def test_setup_emits_recovered_preamble_in_order(datapack):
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
    sources = [e.source for e in t.trace.entries]
    assert sources[0] == "PHAR.DLL 1010:15ff"
    assert sources[1] == "PHAR.DLL 1010:1728"
    assert sources[2] == "PHAR.DLL 1008:05c0"
    assert sources[3] == "PHAR.DLL 1008:05eb"


def test_unlock_check_sends_enable_then_query(datapack):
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


# -- measurement --------------------------------------------------------------


def test_hookup_and_store_are_skipped(datapack):
    p, _ = make(datapack, FixedProvider({}))
    result = p.run()
    assert result.results[0].note == "setup step"
    assert result.results[-1].note == "setup step"


def test_missing_measurement_skips(datapack):
    p, _ = make(datapack, FixedProvider({}))
    result = p.run()
    row = next(r for r in result.results if r.datapoint.name == "HARM")
    assert row.outcome.value == "SKIPPED"


def test_in_limits_passes(datapack):
    p, _ = make(datapack, FixedProvider({("PHAR", "HARM"): -40.0}))
    result = p.run()
    row = next(r for r in result.results if r.datapoint.name == "HARM")
    assert row.outcome.value == "PASS"


def test_out_of_limits_fails(datapack):
    p, _ = make(datapack, FixedProvider({("PHAR", "HARM"): -20.0}))
    result = p.run()
    row = next(r for r in result.results if r.datapoint.name == "HARM")
    assert row.outcome.value == "FAIL"


def test_no_provider_skips(datapack):
    p, _ = make(datapack, None)
    result = p.run()
    row = next(r for r in result.results if r.datapoint.name == "HARM")
    assert row.outcome.value == "SKIPPED"
    assert "needs a measurement provider" in row.note
