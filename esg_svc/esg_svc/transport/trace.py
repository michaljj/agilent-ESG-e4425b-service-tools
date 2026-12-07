"""SCPI trace recording.

Every command a procedure emits is recorded as a :class:`TraceEntry` so that a
port can be diffed against the sequence recovered from the original binaries.
The trace is the primary correctness artefact: if the emitted sequence differs
from the disassembly-derived expectation, the port is wrong.

Numeric formatting is part of the trace.  The original software formats
arguments with C ``sprintf`` and the instrument is sensitive to the exact
string, so :func:`format_number` reproduces the C behaviour rather than
Python's ``repr``.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Iterable, Sequence


class Direction(str, Enum):
    """Which way a trace entry travelled."""

    WRITE = "write"
    QUERY = "query"
    READ = "read"


@dataclass(frozen=True)
class TraceEntry:
    """One recorded SCPI interaction."""

    index: int
    direction: Direction
    text: str
    #: Seconds the procedure asked to wait *after* this entry, if any.
    delay_s: float = 0.0
    #: Response text for a query, when the transport produced one.
    response: str | None = None
    #: Free-form provenance, e.g. the disassembly address that justifies it.
    source: str | None = None

    def render(self) -> str:
        """One-line human-readable form, used by the CLI and by diffs."""
        parts = [f"{self.index:04d}", self.direction.value.upper(), self.text]
        if self.response is not None:
            parts.append(f"-> {self.response}")
        if self.delay_s:
            parts.append(f"wait {self.delay_s:g}s")
        if self.source:
            parts.append(f"[{self.source}]")
        return "  ".join(parts)


@dataclass
class Trace:
    """An ordered collection of :class:`TraceEntry`."""

    entries: list[TraceEntry] = field(default_factory=list)
    _next_index: int = 0

    def record(
        self,
        direction: Direction,
        text: str,
        *,
        delay_s: float = 0.0,
        response: str | None = None,
        source: str | None = None,
    ) -> TraceEntry:
        entry = TraceEntry(
            index=self._next_index,
            direction=direction,
            text=text,
            delay_s=delay_s,
            response=response,
            source=source,
        )
        self._next_index += 1
        self.entries.append(entry)
        return entry

    def __len__(self) -> int:
        return len(self.entries)

    def __iter__(self) -> Iterable[TraceEntry]:
        return iter(self.entries)

    def texts(self) -> list[str]:
        """Just the command strings, in order."""
        return [e.text for e in self.entries]

    def render(self) -> str:
        return "\n".join(e.render() for e in self.entries)

    def clear(self) -> None:
        self.entries.clear()
        self._next_index = 0


class TraceMismatch(AssertionError):
    """Raised when an emitted trace differs from the expected trace."""

    def __init__(self, expected: Sequence[str], actual: Sequence[str]) -> None:
        self.expected = list(expected)
        self.actual = list(actual)
        super().__init__(self._describe())

    def _describe(self) -> str:
        lines = ["SCPI trace mismatch:"]
        limit = max(len(self.expected), len(self.actual))
        for i in range(limit):
            exp = self.expected[i] if i < len(self.expected) else "<missing>"
            act = self.actual[i] if i < len(self.actual) else "<missing>"
            marker = "  " if exp == act else "!!"
            lines.append(f"  {marker} {i:04d}  expected {exp!r}")
            if exp != act:
                lines.append(f"        actual   {act!r}")
        return "\n".join(lines)


def assert_trace(expected: Sequence[str], actual: Sequence[str]) -> None:
    """Raise :class:`TraceMismatch` unless the two command sequences are equal."""
    if list(expected) != list(actual):
        raise TraceMismatch(expected, actual)


def format_number(value: float, *, precision: int = 6) -> str:
    """Format a number the way the original software does.

    The original uses C ``sprintf`` with ``%g``-style conversions, which drops
    trailing zeros and never emits an exponent for ordinary magnitudes.  This
    reproduces that: ``1.0`` -> ``"1"``, ``0.5`` -> ``"0.5"``,
    ``1e-7`` -> ``"1e-07"``.
    """
    if value != value:  # NaN
        return "NAN"
    if value in (float("inf"), float("-inf")):
        return "INF" if value > 0 else "-INF"
    text = f"{value:.{precision}g}"
    # C prints exponents with at least two digits: 1e-07, not 1e-7.
    if "e" in text:
        mantissa, exponent = text.split("e")
        sign = exponent[0]
        digits = exponent[1:].lstrip("0") or "0"
        text = f"{mantissa}e{sign}{digits.zfill(2)}"
    return text


class Clock:
    """Injectable clock so delay behaviour is testable without sleeping."""

    def __init__(self) -> None:
        self.slept: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)

    @property
    def total(self) -> float:
        return sum(self.slept)


class RealClock(Clock):
    """Clock that actually sleeps."""

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        if seconds > 0:
            time.sleep(seconds)
