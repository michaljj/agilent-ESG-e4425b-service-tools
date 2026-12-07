"""Tests for the UABUS procedure port.

``uabus.000`` has no measurements at all: two setup rows, all-``**`` limits.
"""

from __future__ import annotations

from pathlib import Path
import pytest

from esg_svc.datapacks.parser import load, parse_text
from esg_svc.procedures.uabus import ACTION_ENUM, ENUM_KIND, Kind, Uabus
from esg_svc.transport.base import DryRunTransport

DATAPACK = str(Path(__file__).resolve().parents[2] / "HP_SVC" / "ESG_APDP" / "DP" / "uabus.000")


@pytest.fixture(scope="module")
def datapack():
    return load(DATAPACK)


def make(datapack):
    t = DryRunTransport()
    return Uabus(datapack, t), t


def test_action_enum_matches_binary():
    assert ACTION_ENUM == {"UTILITY_HKUP": 1, "STORE": 2}


def test_enum_kind_covers_every_enum():
    assert set(ENUM_KIND) == {1, 2}
    assert all(k is Kind.SETUP for k in ENUM_KIND.values())


def test_two_datapoints(datapack):
    p, _ = make(datapack)
    assert [x.action for x in p.points] == ["UTILITY_HKUP", "STORE"]


def test_title_has_no_test_tag(datapack):
    p, _ = make(datapack)
    assert p.block.title == "UTILITY DRIVER"
    assert p.block.tag is None


def test_unknown_action_is_rejected(datapack):
    text = datapack.path.read_text(encoding="latin-1")
    broken = text.replace("UTILITY_HKUP", "SOMETHING_ELSE")
    with pytest.raises(ValueError, match="not in the recovered dispatch table"):
        Uabus(parse_text(broken), DryRunTransport())


def test_setup_sends_exactly_two_commands(datapack):
    p, t = make(datapack)
    p.setup()
    assert t.trace.texts() == [":POW:ATT 0dB", ":COUP DC"]


def test_run_measures_nothing(datapack):
    p, t = make(datapack)
    result = p.execute()
    assert t.trace.texts() == [":POW:ATT 0dB", ":COUP DC"]
    assert len(result.results) == 2
    assert all(r.outcome.value == "SKIPPED" for r in result.results)
    assert all(r.measured is None for r in result.results)


def test_run_never_passes_or_fails(datapack):
    p, _ = make(datapack)
    result = p.execute()
    assert result.passed_count == 0
    assert result.failed_count == 0
