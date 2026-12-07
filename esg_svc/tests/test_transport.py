"""Tests for the SCPI transport, trace recorder and dry-run mode."""

from __future__ import annotations

import pytest

from esg_svc.transport import (
    Clock,
    Direction,
    DryRunTransport,
    RecordingTransport,
    Trace,
    TraceMismatch,
    Transport,
    TransportError,
    assert_trace,
    format_number,
)


class FakeTransport(Transport):
    """Transport that answers from a script and records what it was asked."""

    def __init__(self, responses: dict[str, str] | None = None) -> None:
        super().__init__(clock=Clock())
        self.responses = responses or {}
        self.written: list[str] = []
        self.queried: list[str] = []

    def _write(self, text: str) -> None:
        self.written.append(text)

    def _query(self, text: str) -> str:
        self.queried.append(text)
        if text not in self.responses:
            raise TransportError(f"unexpected query: {text!r}")
        return self.responses[text]


# --- trace recording ---------------------------------------------------------

def test_write_is_recorded() -> None:
    transport = FakeTransport()
    transport.write(":FREQ 1GHZ")
    assert transport.trace.texts() == [":FREQ 1GHZ"]
    assert transport.trace.entries[0].direction is Direction.WRITE


def test_query_records_response() -> None:
    transport = FakeTransport({"*IDN?": "Agilent,E4425B,0,B.03.86\n"})
    assert transport.query("*IDN?") == "Agilent,E4425B,0,B.03.86"
    entry = transport.trace.entries[0]
    assert entry.direction is Direction.QUERY
    assert entry.response == "Agilent,E4425B,0,B.03.86"


def test_trace_indices_are_sequential() -> None:
    transport = FakeTransport({"A?": "1"})
    transport.write("A")
    transport.query("A?")
    transport.write("B")
    assert [e.index for e in transport.trace] == [0, 1, 2]


def test_trace_source_is_preserved() -> None:
    transport = FakeTransport()
    transport.write(":FREQ 1GHZ", source="1008:0a17")
    assert transport.trace.entries[0].source == "1008:0a17"


def test_trace_render() -> None:
    transport = FakeTransport({"A?": "42"})
    transport.write("A")
    transport.query("A?", source="1008:0a17")
    transport.wait(0.5)
    rendered = transport.trace.render()
    assert "0000  WRITE  A" in rendered
    assert "0001  QUERY  A?  -> 42  wait 0.5s  [1008:0a17]" in rendered


def test_trace_clear() -> None:
    transport = FakeTransport()
    transport.write("A")
    transport.trace.clear()
    assert len(transport.trace) == 0
    transport.write("B")
    assert transport.trace.entries[0].index == 0


# --- delays ------------------------------------------------------------------

def test_wait_attaches_to_preceding_entry() -> None:
    transport = FakeTransport()
    transport.write("A")
    transport.wait(0.25)
    assert transport.trace.entries[0].delay_s == 0.25


def test_wait_accumulates() -> None:
    transport = FakeTransport()
    transport.write("A")
    transport.wait(0.25)
    transport.wait(0.25)
    assert transport.trace.entries[0].delay_s == 0.5


def test_wait_uses_injected_clock() -> None:
    transport = FakeTransport()
    transport.write("A")
    transport.wait(0.1)
    transport.wait(0.2)
    assert transport.clock.slept == [0.1, 0.2]
    assert transport.clock.total == pytest.approx(0.3)


def test_zero_wait_is_ignored() -> None:
    transport = FakeTransport()
    transport.write("A")
    transport.wait(0)
    assert transport.trace.entries[0].delay_s == 0.0
    assert transport.clock.slept == []


# --- error checking ----------------------------------------------------------

def test_check_errors_passes_on_zero() -> None:
    transport = FakeTransport({"SYST:ERR?": '+0,"No error"'})
    transport.check_errors()
    assert transport.queried == ["SYST:ERR?"]


def test_check_errors_raises_on_nonzero() -> None:
    transport = FakeTransport({"SYST:ERR?": '-113,"Undefined header"'})
    with pytest.raises(TransportError, match="instrument error -113"):
        transport.check_errors()


def test_check_errors_rejects_garbage() -> None:
    transport = FakeTransport({"SYST:ERR?": "nonsense"})
    with pytest.raises(TransportError, match="unparseable"):
        transport.check_errors()


# --- query_float -------------------------------------------------------------

def test_query_float() -> None:
    transport = FakeTransport({"POW?": " 1.5e-3 \n"})
    assert transport.query_float("POW?") == pytest.approx(1.5e-3)


def test_query_float_rejects_text() -> None:
    transport = FakeTransport({"POW?": "unlocked"})
    with pytest.raises(TransportError, match="expected a number"):
        transport.query_float("POW?")


# --- dry run -----------------------------------------------------------------

def test_dry_run_records_without_session() -> None:
    transport = DryRunTransport()
    transport.write(":FREQ 1GHZ")
    transport.write(":POW -10DBM")
    assert transport.trace.texts() == [":FREQ 1GHZ", ":POW -10DBM"]


def test_dry_run_answers_queries_from_script() -> None:
    transport = DryRunTransport({"*IDN?": "Agilent,E4425B,0,B.03.86"})
    assert transport.query("*IDN?") == "Agilent,E4425B,0,B.03.86"


def test_dry_run_default_response() -> None:
    transport = DryRunTransport()
    assert transport.query("ANY?") == "0"


def test_dry_run_never_sleeps() -> None:
    transport = DryRunTransport()
    transport.write("A")
    transport.wait(5.0)
    assert transport.clock.slept == [5.0]
    assert transport.trace.entries[0].delay_s == 5.0


# --- recording wrapper -------------------------------------------------------

def test_recording_transport_delegates() -> None:
    inner = FakeTransport({"A?": "7"})
    outer = RecordingTransport(inner)
    outer.write("A")
    assert outer.query("A?") == "7"
    assert inner.written == ["A"]
    assert inner.queried == ["A?"]
    assert outer.trace.texts() == ["A", "A?"]


# --- trace comparison --------------------------------------------------------

def test_assert_trace_passes() -> None:
    assert_trace([":A", ":B"], [":A", ":B"])


def test_assert_trace_reports_first_difference() -> None:
    with pytest.raises(TraceMismatch) as excinfo:
        assert_trace([":A", ":B"], [":A", ":C"])
    message = str(excinfo.value)
    assert "0001" in message
    assert "':B'" in message
    assert "':C'" in message


def test_assert_trace_reports_length_mismatch() -> None:
    with pytest.raises(TraceMismatch) as excinfo:
        assert_trace([":A"], [":A", ":B"])
    assert "<missing>" in str(excinfo.value)


# --- number formatting -------------------------------------------------------

@pytest.mark.parametrize(
    "value,expected",
    [
        (1.0, "1"),
        (0.5, "0.5"),
        (-10.0, "-10"),
        (1000.0, "1000"),
        (1e-7, "1e-07"),
        (1.5e-3, "0.0015"),
        (0.0, "0"),
        (-0.0, "-0"),
        (123456789.0, "1.23457e+08"),
    ],
)
def test_format_number(value: float, expected: str) -> None:
    assert format_number(value) == expected


def test_format_number_nan_and_inf() -> None:
    assert format_number(float("nan")) == "NAN"
    assert format_number(float("inf")) == "INF"
    assert format_number(float("-inf")) == "-INF"


# --- context manager ---------------------------------------------------------

def test_context_manager_closes() -> None:
    closed = []

    class Closer(FakeTransport):
        def close(self) -> None:
            closed.append(True)

    with Closer() as transport:
        transport.write("A")
    assert closed == [True]
