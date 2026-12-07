"""Shared base for the 28 adjustments.

An *adjustment* differs from a performance test in one important way: it
writes calibration constants into the instrument.  A wrong value is not just a
failed datapoint, it is a mis-calibrated signal generator.  So the rules here
are stricter than for tests:

* Every adjustment declares its ACTION dispatch enum, recovered from the DLL.
  A datapack row whose ACTION is not in that table is a hard error, not a
  warning: it means the datapack and the DLL disagree and the run must not
  start.
* A datapoint whose value cannot be obtained is SKIPPED, never PASSED.  The
  original software's own behaviour is to abort; skipping and reporting is the
  conservative equivalent when the operator is the measurement source.
* No adjustment writes a calibration constant that it did not read from the
  datapack or compute from a recovered formula.  Where a formula is not
  recovered, the datapoint is skipped and the reason is recorded.

The dispatch tables in this module and its subclasses were recovered with
``tools/dispatch.py``, which matches the ``PUSH DS / PUSH <string>`` followed
by ``MOV word [<var>], <enum>`` pattern that Borland C++ emits for a
string-compare ladder.  Each table records the code offset of the chain so a
reviewer can re-derive it.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from ..datapacks.parser import Datapoint
from ..driver import Driver
from ..providers.base import (
    MeasurementAborted,
    MeasurementProvider,
    MeasurementRequest,
    MeasurementUnavailable,
)
from ..transport.base import Transport
from .base import DatapointResult, Outcome, Procedure, ProcedureResult


class Kind(str, Enum):
    """How a datapoint's value is obtained."""

    #: A DC voltage read from a voltmeter.
    DVM = "dvm"
    #: A frequency or period read from a counter.
    COUNTER = "counter"
    #: A power level read from a power meter.
    POWER = "power"
    #: A modulation depth/deviation read from an audio analyser or meter.
    MOD = "mod"
    #: A pass/fail flag the operator confirms from the instrument's own display.
    FLAG = "flag"
    #: A DAC code the adjustment computes and writes; the datapoint records it.
    DAC = "dac"
    #: A value computed from an earlier datapoint.
    CALC = "calc"
    #: No measurement; the row brackets the run.
    SETUP = "setup"


#: Operator-facing instruction per kind.
INSTRUCTIONS: dict[Kind, str] = {
    Kind.DVM: "Measure this DC voltage with the voltmeter.",
    Kind.COUNTER: "Read this frequency or period from the counter.",
    Kind.POWER: "Read this level from the power meter.",
    Kind.MOD: "Read this modulation value from the measuring receiver.",
    Kind.FLAG: "Confirm the instrument's own indication (1 = yes, 0 = no).",
    Kind.DAC: "Enter the DAC code the adjustment produced.",
    Kind.CALC: "Computed from an earlier datapoint; no measurement needed.",
    Kind.SETUP: "Setup step; no measurement.",
}


@dataclass
class AdjustPoint:
    """One datapoint with its recovered dispatch information."""

    datapoint: Datapoint
    action: str
    enum: int
    kind: Kind

    @property
    def instruction(self) -> str:
        return INSTRUCTIONS[self.kind]


class Adjustment(Procedure):
    """Base class for one adjustment."""

    #: ACTION name -> dispatch enum, recovered from the DLL.
    ACTION_ENUM: dict[str, int] = {}
    #: Dispatch enum -> kind.
    ENUM_KIND: dict[int, Kind] = {}
    #: Where the dispatch chain lives, for provenance.
    DISPATCH_SOURCE: str = ""
    #: Instruments the original requires, by ETE type name.
    required_ete: tuple[str, ...] = ()
    #: Coupling token the procedure's preamble uses.
    coupling_token: str = "DC"

    def __init__(
        self,
        datapack,
        transport: Transport,
        provider: MeasurementProvider | None = None,
    ) -> None:
        super().__init__(datapack, transport)
        self.driver = Driver(transport, self.name)
        self.provider = provider
        self.points = self._build_points()

    # -- datapack interpretation ---------------------------------------------

    def _build_points(self) -> list[AdjustPoint]:
        points = []
        for dp in self.block.datapoints:
            action = dp.name
            if action not in self.ACTION_ENUM:
                raise ValueError(
                    f"{self.datapack_name} datapoint {dp.index} has ACTION "
                    f"{action!r}, which is not in the recovered dispatch table "
                    f"({self.DISPATCH_SOURCE})"
                )
            enum = self.ACTION_ENUM[action]
            if enum not in self.ENUM_KIND:
                raise ValueError(
                    f"{self.datapack_name} ACTION {action!r} maps to enum {enum}, "
                    f"which has no recovered kind"
                )
            points.append(
                AdjustPoint(
                    datapoint=dp,
                    action=action,
                    enum=enum,
                    kind=self.ENUM_KIND[enum],
                )
            )
        return points

    # -- SCPI -----------------------------------------------------------------

    def setup(self) -> None:
        """Preamble every procedure sends: zero the attenuator, set coupling."""
        self.driver.zero_attenuator()
        self.driver.coupling(self.coupling_token)

    # -- measurement ----------------------------------------------------------

    def _request(self, point: AdjustPoint) -> MeasurementRequest:
        setup: dict[str, str] = {"ACTION": point.action}
        for column in self.block.columns[1:]:
            value = point.datapoint.arg(self.block.columns, column.key)
            if value not in (None, "0", "0.0"):
                setup[column.key] = value
        return MeasurementRequest(
            procedure=self.name,
            datapoint=point.datapoint,
            setup=setup,
            instruction=point.instruction,
            units=point.datapoint.units,
        )

    def _measure(self, point: AdjustPoint) -> float | None:
        """Obtain the value for one datapoint.

        Subclasses override this when the value is computed rather than
        measured.  The default asks the provider.
        """
        if point.kind is Kind.SETUP:
            return None
        if self.provider is None:
            raise MeasurementUnavailable(
                f"{self.name} needs a measurement provider for {point.action}"
            )
        return self.provider.measure(self._request(point))

    # -- run ------------------------------------------------------------------

    def run(self) -> ProcedureResult:
        result = self.result()

        for point in self.points:
            if point.kind is Kind.SETUP:
                result.results.append(
                    DatapointResult(
                        datapoint=point.datapoint,
                        outcome=Outcome.SKIPPED,
                        units=point.datapoint.units,
                        note="setup step",
                    )
                )
                continue
            try:
                measured = self._measure(point)
            except MeasurementAborted:
                raise
            except MeasurementUnavailable as exc:
                result.results.append(
                    DatapointResult(
                        datapoint=point.datapoint,
                        outcome=Outcome.SKIPPED,
                        units=point.datapoint.units,
                        note=str(exc),
                    )
                )
                continue

            result.results.append(self.evaluate(point.datapoint, measured))

        return result
