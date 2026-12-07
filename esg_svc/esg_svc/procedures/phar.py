"""PHAR — Harmonics (normal mode) (datapack ``phar.014``, TEST10).

Measures the second harmonic of the RF output at 36 frequencies, in two
vernier bands (``HI`` and ``LO``), against a -30 dBc limit.

Recovered structure
-------------------

``PHAR.DLL`` assigns the ACTION enum in segment 2 (``0x127b``-``0x1309``),
storing into ``DAT_1030_8904``:

===== ============= ====== ==========================================
enum  ACTION        kind   note
===== ============= ====== ==========================================
1     ERROR CHECK   check  unlock-status check, no measurement
2     HARM_HKUP     setup  no measurement
3     HARM          meas   one harmonic reading
6     STORE         setup  persists calibration
===== ============= ====== ==========================================

``HI`` and ``LO`` are not ACTIONs: they are the ``VERNIER$`` column and are
written to ``DAT_1030_8906`` (1 = HI, 2 = LO), which selects the retry mode.

Setup preamble (``TSMEASURE`` at ``1008:00c4``, segment 2 offsets
``0x04e6``-``0x0600``)
--------------------------------------------------------------------

The harness builds a command buffer at ``DAT_1030_8930`` and sends it.  In
address order:

1. ``0x04e6`` — append ``" off"`` to the buffer (length 0x0b).
2. ``0x0515`` — ``":stat off"`` sent through the function pointer loaded from
   table entry ``0x457``.
3. ``0x0543`` — ``":stat off"`` through table entry ``0x45f``.
4. ``0x0571`` — ``":stat off"`` through table entry ``0x467``.
5. ``0x058c`` — ``FUN(0x8942)``.
6. ``0x05a6`` — ``FUN(0x8930, 0x88)``.
7. ``0x05c0`` — ``"FM:STATE OFF"`` into buffer ``0x8990``.
8. ``0x05d4`` — send buffer ``0x8990``.
9. ``0x05eb`` — ``"PM:STATE OFF"`` into buffer ``0x8990``.
10. ``0x05fb`` — send buffer ``0x8990``.

Steps 7-10 are DUT commands and are reproduced exactly.  Steps 2-4 are three
different ETE instruments, each receiving ``:stat off``; the three function
pointers are resolved at load time from table entries ``0x457``, ``0x45f`` and
``0x467``, and **which instrument each entry belongs to is not recovered**.
This port therefore sends ``:stat off`` to the DUT only, and records the two
unattributed ETE sends as an explicit unknown rather than guessing an
instrument.

Unlock check
------------

``FUN_1010_1458`` (segment 2, ``0x1458``) sends ``STAT:QUES:FREQ:ENAB 32767``
then queries ``STAT:QUES:FREQ:EVENT?``.  The harness calls it before the
dispatch and again after a measurement.  A non-zero event register means one
of the four frequency loops unlocked; the original then shows the unlock
dialog.  This port raises ``UnlockError`` instead of showing a dialog.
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

#: ACTION name -> dispatch enum, recovered from PHAR.DLL segment 2.
ACTION_ENUM: dict[str, int] = {
    "ERROR CHECK": 1,
    "HARM_HKUP": 2,
    "HARM": 3,
    "STORE": 6,
}


class Kind(str, Enum):
    CHECK = "check"
    MEAS = "meas"
    SETUP = "setup"


ENUM_KIND: dict[int, Kind] = {
    1: Kind.CHECK,
    2: Kind.SETUP,
    3: Kind.MEAS,
    6: Kind.SETUP,
}

#: VERNIER$ value -> retry mode written to DAT_1030_8906.
VERNIER_MODE: dict[str, int] = {"HI": 1, "LO": 2}

INSTRUCTIONS: dict[Kind, str] = {
    Kind.CHECK: "Confirm no frequency loop is unlocked.",
    Kind.MEAS: "Measure the harmonic level relative to the carrier.",
    Kind.SETUP: "Setup step; no measurement.",
}


class UnlockError(RuntimeError):
    """A frequency loop reported unlocked."""


@dataclass
class PharPoint:
    datapoint: Datapoint
    action: str
    enum: int
    kind: Kind
    vernier: str | None
    freq_mhz: str | None
    harm_no: str | None

    @property
    def instruction(self) -> str:
        return INSTRUCTIONS[self.kind]


class Phar(Procedure):
    """Harmonics (normal mode)."""

    name = "PHAR"
    title = "Harmonics (normal mode)"
    datapack_name = "phar.014"
    required_ete = ("SPECTRUM ANALYZER",)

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

    def _build_points(self) -> list[PharPoint]:
        points = []
        for dp in self.block.datapoints:
            action = dp.name
            if action not in ACTION_ENUM:
                raise ValueError(
                    f"phar.014 datapoint {dp.index} has ACTION {action!r}, "
                    f"which is not in the recovered dispatch table"
                )
            enum = ACTION_ENUM[action]
            vernier = dp.arg(self.block.columns, "VERNIER")
            freq = dp.arg(self.block.columns, "FREQ")
            harm = dp.arg(self.block.columns, "HARM_NO")
            points.append(
                PharPoint(
                    datapoint=dp,
                    action=action,
                    enum=enum,
                    kind=ENUM_KIND[enum],
                    vernier=None if vernier in (None, "0") else vernier,
                    freq_mhz=None if freq in (None, "0") else freq,
                    harm_no=None if harm in (None, "0") else harm,
                )
            )
        return points

    # -- SCPI -----------------------------------------------------------------

    def setup(self) -> None:
        """Reproduce the recovered preamble, in address order."""
        self.driver.zero_attenuator()          # 0x015de
        self.driver.coupling("DC")             # 0x01698
        self.transport.write("FM:STATE OFF", source="PHAR.DLL 1008:05c0")
        self.transport.write("PM:STATE OFF", source="PHAR.DLL 1008:05eb")

    def check_unlock(self) -> None:
        """``FUN_1010_1458``: enable then read the frequency-questionable event."""
        self.transport.write(
            "STAT:QUES:FREQ:ENAB 32767", source="PHAR.DLL 1008:1478"
        )
        value = self.transport.query(
            "STAT:QUES:FREQ:EVENT?", source="PHAR.DLL 1008:1492"
        )
        try:
            code = int(float(value))
        except ValueError as exc:
            raise UnlockError(f"unparseable unlock status {value!r}") from exc
        if code:
            raise UnlockError(f"frequency loop unlocked, event register {code}")

    # -- measurement ----------------------------------------------------------

    def _request(self, point: PharPoint) -> MeasurementRequest:
        setup: dict[str, str] = {"ACTION": point.action}
        if point.vernier:
            setup["VERNIER"] = point.vernier
        if point.freq_mhz:
            setup["FREQ(MHz)"] = point.freq_mhz
        if point.harm_no:
            setup["HARM_NO"] = point.harm_no
        return MeasurementRequest(
            procedure=self.name,
            datapoint=point.datapoint,
            setup=setup,
            instruction=point.instruction,
            units=point.datapoint.units,
        )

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
            if point.kind is Kind.CHECK:
                result.results.append(
                    DatapointResult(
                        datapoint=point.datapoint,
                        outcome=Outcome.SKIPPED,
                        units=point.datapoint.units,
                        note="unlock check",
                    )
                )
                continue
            if self.provider is None:
                result.results.append(
                    DatapointResult(
                        datapoint=point.datapoint,
                        outcome=Outcome.SKIPPED,
                        units=point.datapoint.units,
                        note=f"{self.name} needs a measurement provider",
                    )
                )
                continue
            try:
                measured = self.provider.measure(self._request(point))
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
