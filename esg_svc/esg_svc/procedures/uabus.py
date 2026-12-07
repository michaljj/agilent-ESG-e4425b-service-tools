"""UABUS — Utility Driver (datapack ``uabus.000``).

A pure setup/teardown procedure.  ``uabus.000`` contains exactly two
datapoints, ``UTILITY_HKUP`` and ``STORE``, both with all-``**`` limits and
``PRT = NON``.  There is nothing to measure.

Recovered structure
-------------------

``UABUS.DLL`` assigns the ACTION enum in segment 2 (``0x02e2`` and
``0x030f``), storing into ``DAT_1030_bbde``:

===== ============== ======
enum  ACTION         kind
===== ============== ======
1     UTILITY_HKUP   setup
2     STORE          setup
===== ============== ======

The procedure still emits the two driver commands the original sends before
any board-level work, so a trace of a full run matches the original ordering.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from ..datapacks.parser import Datapoint
from ..driver import Driver
from ..providers.base import MeasurementProvider
from ..transport.base import Transport
from .base import DatapointResult, Outcome, Procedure, ProcedureResult

#: ACTION name -> dispatch enum, recovered from UABUS.DLL segment 2.
ACTION_ENUM: dict[str, int] = {
    "UTILITY_HKUP": 1,
    "STORE": 2,
}


class Kind(str, Enum):
    SETUP = "setup"


ENUM_KIND: dict[int, Kind] = {
    1: Kind.SETUP,
    2: Kind.SETUP,
}


@dataclass
class UabusPoint:
    datapoint: Datapoint
    action: str
    enum: int
    kind: Kind


class Uabus(Procedure):
    """Utility Driver."""

    name = "UABUS"
    title = "Utility Driver"
    datapack_name = "uabus.000"
    required_ete: tuple[str, ...] = ()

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

    def _build_points(self) -> list[UabusPoint]:
        points = []
        for dp in self.block.datapoints:
            action = dp.name
            if action not in ACTION_ENUM:
                raise ValueError(
                    f"uabus.000 datapoint {dp.index} has ACTION {action!r}, "
                    f"which is not in the recovered dispatch table"
                )
            enum = ACTION_ENUM[action]
            points.append(
                UabusPoint(
                    datapoint=dp,
                    action=action,
                    enum=enum,
                    kind=ENUM_KIND[enum],
                )
            )
        return points

    def setup(self) -> None:
        self.driver.zero_attenuator()
        self.driver.coupling("DC")

    def run(self) -> ProcedureResult:
        result = self.result()
        for point in self.points:
            result.results.append(
                DatapointResult(
                    datapoint=point.datapoint,
                    outcome=Outcome.SKIPPED,
                    units=point.datapoint.units,
                    note="setup step",
                )
            )
        return result
