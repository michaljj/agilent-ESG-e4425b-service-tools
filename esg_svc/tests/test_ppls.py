"""Tests for the PPLS procedure port.

Expected values come from ``ppls.003`` and the MOD_TYPE strings recovered from
``PPLS.DLL`` segment 8.  This DLL has no ACTION enum, so the tests assert the
name-keyed dispatch instead.
"""

from __future__ import annotations

from pathlib import Path
import pytest

from esg_svc.datapacks.parser import load, parse_text
from esg_svc.procedures.ppls import (
    MEASUREMENT_NAMES,
    MOD_TYPES,
    NAME_KIND,
    REJECTED_MOD_TYPES,
    Kind,
    Ppls,
    validate_datapack,
)
from esg_svc.providers.base import FixedProvider
from esg_svc.transport.base import DryRunTransport

DATAPACK = str(Path(__file__).resolve().parents[2] / "HP_SVC" / "ESG_APDP" / "DP" / "ppls.003")


@pytest.fixture(scope="module")
def datapack():
    return load(DATAPACK)


def fixed(value: float) -> FixedProvider:
    class _All(FixedProvider):
        def measure(self, request):
            self.requests.append(request)
            return value

    return _All({})


def make(datapack, provider=None, responses=None):
    t = DryRunTransport(responses or {})
    return Ppls(datapack, t, provider), t


# -- recovered vocabulary -----------------------------------------------------


def test_mod_types_match_binary():
    assert MOD_TYPES == frozenset({"bbg", "burst", "perf", "std"})


def test_measurement_names_match_binary():
    assert MEASUREMENT_NAMES == frozenset(
        {
            "on/off ratio",
            "pulse_on/off_hkup",
            "burst_on/off_hkup",
            "error check",
            "store",
        }
    )


def test_rejected_mod_types_are_burst_and_bbg():
    assert set(REJECTED_MOD_TYPES) == {"burst", "bbg"}


def test_rejection_message_is_verbatim():
    assert REJECTED_MOD_TYPES["burst"] == (
        "This is 'Pulse ON/OFF Ratio' test. This test datapack should not "
        "have a datapoint with measurement BURST."
    )


def test_name_kind_covers_every_measurement_name():
    for name in MEASUREMENT_NAMES:
        assert name in NAME_KIND


def test_kind_sets():
    setup = {n for n, k in NAME_KIND.items() if k is Kind.SETUP}
    check = {n for n, k in NAME_KIND.items() if k is Kind.CHECK}
    assert setup == {"pulse_on/off_hkup", "burst_on/off_hkup", "store"}
    assert check == {"error check"}


# -- datapack validation ------------------------------------------------------


def test_shipped_datapack_validates(datapack):
    validate_datapack(datapack)


def test_burst_datapoint_rejected(datapack):
    text = datapack.path.read_text(encoding="latin-1")
    broken = text.replace("ON/OFF RATIO;STD", "ON/OFF RATIO;BURST", 1)
    bad = parse_text(broken, datapack.path)
    with pytest.raises(ValueError, match="should not have a datapoint with measurement BURST"):
        validate_datapack(bad)


def test_unknown_measurement_rejected(datapack):
    text = datapack.path.read_text(encoding="latin-1")
    broken = text.replace("ON/OFF RATIO", "SOMETHING ELSE", 1)
    bad = parse_text(broken, datapack.path)
    with pytest.raises(ValueError, match="does not recognise"):
        validate_datapack(bad)


# -- datapack interpretation --------------------------------------------------


def test_datapoint_count(datapack):
    p, _ = make(datapack)
    assert len(p.points) == 42


def test_first_point_is_hookup(datapack):
    p, _ = make(datapack)
    assert p.points[0].name == "PULSE_ON/OFF_HKUP"
    assert p.points[0].kind is Kind.SETUP


def test_last_point_is_store(datapack):
    p, _ = make(datapack)
    assert p.points[-1].name == "STORE"
    assert p.points[-1].kind is Kind.SETUP


def test_mod_type_and_frequency_extracted(datapack):
    p, _ = make(datapack)
    point = p.points[1]
    assert point.mod_type == "STD"
    assert point.vernier == "HI"
    assert point.freq_mhz == ".25"


def test_std_limit_is_80_db(datapack):
    p, _ = make(datapack)
    std = [x for x in p.points if x.mod_type == "STD"]
    assert std
    assert all(x.datapoint.ll == 80.0 for x in std)


def test_perf_limit_is_80_db_below_2500_and_70_db_above(datapack):
    """The datapack relaxes the PERF limit to 70 dB from 2500 MHz up."""
    p, _ = make(datapack)
    perf = [x for x in p.points if x.mod_type == "PERF"]
    assert perf
    for point in perf:
        freq = float(point.freq_mhz)
        expected = 70.0 if freq >= 2500 else 80.0
        assert point.datapoint.ll == expected, (point.freq_mhz, point.datapoint.ll)


# -- setup --------------------------------------------------------------------


def test_setup_sends_exact_sequence(datapack):
    p, t = make(datapack)
    p.setup()
    assert t.trace.texts() == [":POW:ATT 0dB", ":COUP DC"]


def test_setup_does_not_send_commands_the_dll_lacks(datapack):
    """PPLS.DLL holds no FM:STATE/PM:STATE literal; sending them was invented."""
    p, t = make(datapack)
    p.setup()
    texts = t.trace.texts()
    assert "FM:STATE OFF" not in texts
    assert "PM:STATE OFF" not in texts


def test_setup_commands_carry_sources(datapack):
    p, t = make(datapack)
    p.setup()
    for entry in t.trace:
        assert entry.source, entry.text


# -- run ----------------------------------------------------------------------


def test_run_without_provider_skips_measurements(datapack):
    p, _ = make(datapack)
    result = p.run()
    assert len(result.results) == 42
    assert result.passed_count == 0
    assert result.failed_count == 0
    assert all(r.outcome.value == "SKIPPED" for r in result.results)


def test_run_measures_with_fixed_provider(datapack):
    p, _ = make(datapack, provider=fixed(90.0))
    result = p.run()
    measured = [r for r in result.results if r.measured is not None]
    assert len(measured) == 40
    assert result.passed_count == 40


def test_run_fails_below_limit(datapack):
    p, _ = make(datapack, provider=fixed(10.0))
    result = p.run()
    assert result.failed_count == 40


def test_result_renders_all_points(datapack):
    p, _ = make(datapack, provider=fixed(90.0))
    text = p.run().render()
    assert "PPLS" in text
    assert text.count("\n") >= 42
