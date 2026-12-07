"""Tests for the PRSEFALL procedure port.

Expected values come from ``prsefall.003`` and the dispatch enum recovered from
``PRSEFALL.DLL`` segment 2.
"""

from __future__ import annotations

from pathlib import Path
import pytest

from esg_svc.datapacks.parser import load, parse_text
from esg_svc.procedures.prsefall import (
    ACTION_ENUM,
    ALC_ENUM,
    ENUM_KIND,
    MOD_ENUM,
    RING_WARNING,
    SCOPE_COMMANDS,
    Kind,
    Prsefall,
)
from esg_svc.procedures.base import Outcome
from esg_svc.providers.base import FixedProvider
from esg_svc.transport.base import DryRunTransport

DATAPACK = str(Path(__file__).resolve().parents[2] / "HP_SVC" / "ESG_APDP" / "DP" / "prsefall.003")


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
    return Prsefall(datapack, t, provider), t


# -- dispatch table -----------------------------------------------------------


def test_action_enum_matches_binary():
    assert ACTION_ENUM == {
        "HOOKUP": 1,
        "RISE": 2,
        "FALL": 3,
        "RING": 4,
        "OVER": 5,
        "ERROR CHECK": 6,
        "STORE": 7,
    }


def test_mod_enum_matches_binary():
    assert MOD_ENUM == {"PUL": 0, "BUR": 1, "PERF": 2}


def test_alc_enum():
    assert ALC_ENUM["OFF"] == 0
    assert ALC_ENUM["ON"] == 1


def test_enum_kind_covers_every_enum():
    for enum in ACTION_ENUM.values():
        assert enum in ENUM_KIND


def test_kind_sets():
    setup = {n for n, e in ACTION_ENUM.items() if ENUM_KIND[e] is Kind.SETUP}
    check = {n for n, e in ACTION_ENUM.items() if ENUM_KIND[e] is Kind.CHECK}
    assert setup == {"HOOKUP", "STORE"}
    assert check == {"ERROR CHECK"}


def test_scope_commands_recorded():
    assert SCOPE_COMMANDS[0x00EC] == (
        ":ACQUIRE:POINTS ",
        "SOURCE FUNCTION1",
        "MEASURE",
        "TRIGGER",
    )
    assert SCOPE_COMMANDS[0x21A1] == ("SOURCE %s", "MEASURE")


def test_ring_warning_is_verbatim():
    assert RING_WARNING == (
        "Measurement 'RING' has not been tested. Datapoint may fail."
    )


# -- datapack interpretation --------------------------------------------------


def test_datapoint_count(datapack):
    p, _ = make(datapack)
    assert len(p.points) == 36


def test_first_point_is_hookup(datapack):
    p, _ = make(datapack)
    assert p.points[0].action == "HOOKUP"
    assert p.points[0].kind is Kind.SETUP


def test_last_point_is_store(datapack):
    p, _ = make(datapack)
    assert p.points[-1].action == "STORE"
    assert p.points[-1].kind is Kind.SETUP


def test_error_check_rows_are_checks(datapack):
    """prsefall.003 carries two ERROR CHECK rows, not one."""
    p, _ = make(datapack)
    checks = [x for x in p.points if x.kind is Kind.CHECK]
    assert len(checks) == 2
    assert all(x.action == "ERROR CHECK" for x in checks)


def test_columns_extracted(datapack):
    p, _ = make(datapack)
    point = p.points[1]
    assert point.mod == "PERF"
    assert point.alc == "ON"
    assert point.vernier == "HI"
    assert point.freq_mhz == "100"
    assert point.period_ms == ".0001"
    assert point.width_us == ".05"


def test_rise_and_fall_alternate(datapack):
    p, _ = make(datapack)
    measured = [x.action for x in p.points if x.kind is Kind.MEAS]
    assert measured[0] == "RISE"
    assert measured[1] == "FALL"
    assert measured[2] == "RISE"


def test_limits_are_10_nsec(datapack):
    p, _ = make(datapack)
    for point in p.points:
        if point.kind is Kind.MEAS:
            assert point.datapoint.ll == 0.01
            assert point.datapoint.ul == 10.0
            assert point.datapoint.units == "NSEC"


def test_unknown_action_rejected(datapack):
    text = datapack.path.read_text(encoding="latin-1")
    broken = text.replace("HOOKUP", "NOT_AN_ACTION", 1)
    bad = parse_text(broken, datapack.path)
    with pytest.raises(ValueError, match="not in the recovered dispatch table"):
        Prsefall(bad, DryRunTransport())


# -- setup --------------------------------------------------------------------


def test_setup_sends_exact_sequence(datapack):
    p, t = make(datapack)
    p.setup()
    assert t.trace.texts() == [":POW:ATT 0dB", ":COUP DC"]


def test_setup_does_not_send_commands_the_dll_lacks(datapack):
    """PRSEFALL.DLL holds no FM:STATE/PM:STATE literal; sending them was invented."""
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
    assert len(result.results) == 36
    # The two ERROR CHECK rows are executed, not measured, so they pass even
    # with no provider: they read the frequency-questionable event register.
    checks = [r for r in result.results if r.datapoint.name == "ERROR CHECK"]
    assert len(checks) == 2
    assert all(r.outcome is Outcome.PASS for r in checks)
    assert result.passed_count == 2
    assert result.failed_count == 0
    rest = [r for r in result.results if r.datapoint.name != "ERROR CHECK"]
    assert all(r.outcome.value == "SKIPPED" for r in rest)


def test_run_measures_with_fixed_provider(datapack):
    p, _ = make(datapack, provider=fixed(1.0))
    result = p.run()
    measured = [r for r in result.results if r.measured is not None]
    # 32 pulse-timing rows plus the two ERROR CHECK rows, which report the
    # register value they read (0).
    assert len(measured) == 34
    assert result.passed_count == 34


def test_run_fails_out_of_limits(datapack):
    p, _ = make(datapack, provider=fixed(50.0))
    result = p.run()
    assert result.failed_count == 32


def test_error_check_fails_when_the_unlock_register_is_set(datapack):
    from esg_svc.transport.record import ShapedResponse, ShapedTransport
    from esg_svc.providers.base import FixedProvider as _Fixed

    transport = ShapedTransport(
        responses=[ShapedResponse("STAT:QUES:FREQ:EVENT?", ["5"])]
    )
    p = Prsefall(datapack, transport, _Fixed({}))
    result = p.run()
    checks = [r for r in result.results if r.datapoint.name == "ERROR CHECK"]
    assert len(checks) == 2
    assert all(r.outcome is Outcome.FAIL for r in checks)
    assert "unlocked" in (checks[0].note or "")


def test_ring_results_carry_the_original_warning(datapack):
    """prsefall.003 has no RING row, so inject one to prove the note is applied."""
    text = datapack.path.read_text(encoding="latin-1")
    broken = text.replace("RISE;PERF;ON;HI;100", "RING;PERF;ON;HI;100", 1)
    bad = parse_text(broken, datapack.path)
    p = Prsefall(bad, DryRunTransport(), fixed(1.0))
    result = p.run()
    ring = [r for r in result.results if r.datapoint.name == "RING"]
    assert ring
    assert ring[0].note == RING_WARNING


def test_result_renders_all_points(datapack):
    p, _ = make(datapack, provider=fixed(1.0))
    text = p.run().render()
    assert "PRSEFALL" in text
    assert text.count("\n") >= 36
