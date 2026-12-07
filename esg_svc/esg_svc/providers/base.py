"""Measurement providers.

The original software expects a rack of instruments: a power meter (438A or
437B), a spectrum analyzer, a counter, a DVM, an oscilloscope, and a vector
signal analyzer.  The user has none of these except a spectrum analyzer and
can take manual readings.

A *provider* answers one question: "what is the measured value for this
datapoint?"  Procedures ask a provider instead of a specific instrument, so the
same procedure code runs against real hardware, against a manual operator, or
against a recorded fixture.

Providers never invent a value.  If a provider cannot measure, it raises
:class:`MeasurementUnavailable` and the procedure records the datapoint as
skipped rather than passing it.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from ..datapacks.parser import Datapoint


class MeasurementUnavailable(RuntimeError):
    """Raised when a provider cannot produce a value for a datapoint."""


class MeasurementAborted(RuntimeError):
    """Raised when the operator aborts the run."""


@dataclass(frozen=True)
class MeasurementRequest:
    """Everything a provider needs to obtain one value."""

    procedure: str
    datapoint: Datapoint
    #: What the instrument was set to, for the operator's benefit.
    setup: dict[str, str]
    #: Human-readable instruction, e.g. "Measure the carrier at 1 GHz".
    instruction: str
    #: Expected units, taken from the datapack.
    units: str | None = None

    @property
    def limits(self) -> str:
        """Render the datapack limits for display."""
        parts = []
        if self.datapoint.ll is not None:
            parts.append(f">= {self.datapoint.ll:g}")
        if self.datapoint.ul is not None:
            parts.append(f"<= {self.datapoint.ul:g}")
        return " and ".join(parts) if parts else "no limits"


class MeasurementProvider(ABC):
    """Source of measured values."""

    #: Short identifier used in logs and on the command line.
    name: str = ""

    @abstractmethod
    def measure(self, request: MeasurementRequest) -> float:
        """Return the measured value, or raise :class:`MeasurementUnavailable`."""

    def describe(self) -> str:
        """One-line description for the run header."""
        return self.name

    def close(self) -> None:
        """Release any resources."""


class FixedProvider(MeasurementProvider):
    """Return pre-recorded values, keyed by procedure and datapoint name.

    Used by tests and by replaying a previously captured run.
    """

    name = "fixed"

    def __init__(self, values: dict[tuple[str, str], float]) -> None:
        self.values = dict(values)
        self.requests: list[MeasurementRequest] = []

    def measure(self, request: MeasurementRequest) -> float:
        self.requests.append(request)
        key = (request.procedure, request.datapoint.name)
        if key not in self.values:
            raise MeasurementUnavailable(
                f"no recorded value for {request.procedure}/{request.datapoint.name}"
            )
        return self.values[key]
