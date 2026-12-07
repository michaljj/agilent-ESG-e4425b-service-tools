"""Tests for measurement providers."""

from __future__ import annotations

import io

import pytest

from esg_svc.datapacks.parser import Datapoint
from esg_svc.providers import (
    FixedProvider,
    ManualProvider,
    MeasurementAborted,
    MeasurementRequest,
    MeasurementUnavailable,
)


def make_datapoint(
    name: str = "TEST_POINT",
    ll: float | None = -1.0,
    ul: float | None = 1.0,
    units: str | None = "dB",
) -> Datapoint:
    return Datapoint(
        index=1,
        name=name,
        args=(),
        ll=ll,
        ul=ul,
        units=units,
        prt="ALL",
        rdc="NO",
        option="ALL",
        raw="",
    )


def make_request(
    name: str = "TEST_POINT",
    *,
    procedure: str = "PHAR",
    instruction: str = "Measure the carrier",
    setup: dict[str, str] | None = None,
    ll: float | None = -1.0,
    ul: float | None = 1.0,
    units: str | None = "dB",
) -> MeasurementRequest:
    return MeasurementRequest(
        procedure=procedure,
        datapoint=make_datapoint(name, ll, ul, units),
        setup=setup or {"Frequency": "1 GHz"},
        instruction=instruction,
        units=units,
    )


# --- request rendering -------------------------------------------------------

def test_limits_render_both_bounds() -> None:
    assert make_request().limits == ">= -1 and <= 1"


def test_limits_render_lower_only() -> None:
    assert make_request(ll=-1.0, ul=None).limits == ">= -1"


def test_limits_render_upper_only() -> None:
    assert make_request(ll=None, ul=1.0).limits == "<= 1"


def test_limits_render_none() -> None:
    assert make_request(ll=None, ul=None).limits == "no limits"


# --- manual provider ---------------------------------------------------------

def run_manual(input_text: str, request: MeasurementRequest | None = None):
    request = request or make_request()
    stdout = io.StringIO()
    provider = ManualProvider(
        stdin=io.StringIO(input_text), stdout=stdout
    )
    return provider, request, stdout


def test_manual_accepts_number() -> None:
    provider, request, _ = run_manual("0.5\n")
    assert provider.measure(request) == pytest.approx(0.5)


def test_manual_accepts_negative_and_exponent() -> None:
    provider, request, _ = run_manual("-1.25e-3\n")
    assert provider.measure(request) == pytest.approx(-1.25e-3)


def test_manual_prompt_shows_name_units_and_limits() -> None:
    provider, request, stdout = run_manual("0\n")
    provider.measure(request)
    text = stdout.getvalue()
    assert "PHAR / TEST_POINT" in text
    assert "Measure the carrier" in text
    assert "Frequency: 1 GHz" in text
    assert ">= -1 and <= 1 dB" in text


def test_manual_empty_line_skips() -> None:
    provider, request, _ = run_manual("\n")
    with pytest.raises(MeasurementUnavailable, match="operator skipped"):
        provider.measure(request)
    assert provider.recorded == [(request, None)]


def test_manual_eof_aborts() -> None:
    provider, request, _ = run_manual("")
    with pytest.raises(MeasurementAborted, match="input stream closed"):
        provider.measure(request)


def test_manual_q_aborts() -> None:
    provider, request, _ = run_manual("q\n")
    with pytest.raises(MeasurementAborted, match="operator aborted"):
        provider.measure(request)


def test_manual_abort_is_case_insensitive() -> None:
    provider, request, _ = run_manual("QUIT\n")
    with pytest.raises(MeasurementAborted):
        provider.measure(request)


def test_manual_rejects_text_then_accepts_number() -> None:
    provider, request, stdout = run_manual("banana\n0.25\n")
    assert provider.measure(request) == pytest.approx(0.25)
    assert "not a number" in stdout.getvalue()


def test_manual_never_coerces_empty_to_zero() -> None:
    provider, request, _ = run_manual("\n")
    with pytest.raises(MeasurementUnavailable):
        provider.measure(request)


def test_manual_records_every_attempt() -> None:
    provider, request, _ = run_manual("0.1\n")
    provider.measure(request)
    assert provider.recorded == [(request, 0.1)]


def test_manual_out_of_limits_value_is_still_returned() -> None:
    # A genuine failure must be measurable, not rejected at the prompt.
    provider, request, _ = run_manual("99\n")
    assert provider.measure(request) == pytest.approx(99.0)


def test_manual_describe() -> None:
    provider = ManualProvider(stdin=io.StringIO(""), stdout=io.StringIO())
    assert "manual" in provider.describe()


# --- fixed provider ----------------------------------------------------------

def test_fixed_returns_recorded_value() -> None:
    provider = FixedProvider({("PHAR", "TEST_POINT"): 0.5})
    assert provider.measure(make_request()) == pytest.approx(0.5)


def test_fixed_raises_when_missing() -> None:
    provider = FixedProvider({})
    with pytest.raises(MeasurementUnavailable, match="no recorded value"):
        provider.measure(make_request())


def test_fixed_records_requests() -> None:
    provider = FixedProvider({("PHAR", "TEST_POINT"): 0.5})
    request = make_request()
    provider.measure(request)
    assert provider.requests == [request]


def test_fixed_keys_on_procedure_and_name() -> None:
    provider = FixedProvider(
        {("PHAR", "TEST_POINT"): 1.0, ("PNHAR", "TEST_POINT"): 2.0}
    )
    assert provider.measure(make_request(procedure="PHAR")) == 1.0
    assert provider.measure(make_request(procedure="PNHAR")) == 2.0
