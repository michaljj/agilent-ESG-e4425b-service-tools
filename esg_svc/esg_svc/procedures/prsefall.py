"""PRSEFALL — Rise/Fall/Overshoot/Ringing (datapack ``prsefall.003``, TEST20).

Measures pulse rise time, fall time, overshoot and ringing on an oscilloscope
at 16 frequencies in two vernier bands, then runs an error check.

Recovered structure
-------------------

``PRSEFALL.DLL`` assigns the ACTION enum in segment 2 (``0x195b``-``0x1a6d``),
storing into ``DAT_1030_9c34``:

===== ============= ====== ==========================================
enum  ACTION        kind   note
===== ============= ====== ==========================================
1     HOOKUP        setup  no measurement
2     RISE          meas   rise time, NSEC
3     FALL          meas   fall time, NSEC
4     RING          meas   ringing, NSEC
5     OVER          meas   overshoot, NSEC
6     ERROR CHECK   check  P/F, upper limit 1.0
7     STORE         setup  persists calibration
===== ============= ====== ==========================================

Two further enums are written to ``DAT_1030_9c36`` (the ``MOD`` column) and
``DAT_1030_9c38`` (the ``ALC`` column):

* ``MOD``: ``PUL`` = 0, ``BUR`` = 1, ``PERF`` = 2
* ``ALC``: ``OFF`` = 0

``prsefall.003`` uses only ``PERF`` and ``ON``; the ``PUL``/``BUR`` and
``OFF`` values exist for other models' datapacks.

Oscilloscope commands
---------------------

``PRSEFALL.DLL`` segment 2 carries the scope setup, each in its own function:

* ``0x00ec`` — ``:ACQUIRE:POINTS <n>``, ``SOURCE FUNCTION1``, ``MEASURE``,
  ``TRIGGER``
* ``0x1f5b`` — ``DISPLAY``, ``SOURCE TRIGGER2``, ``TRIGGER``
* ``0x21a1`` — ``SOURCE %s``, ``MEASURE``
* ``0x2569`` — ``SOURCE FUNCTION1``, ``MEASURE``, ``SOURCE CHANNEL2``
* ``0x281c`` — ``SOURCE FUNCTION1``, ``WAVEFORM``, ``SOURCE FUNCTION2``

These are oscilloscope commands, not DUT commands: they go to the scope over
its own GPIB address.  The user has no scope, so this port does not emit them
and instead asks the provider for the four timing readings.  The command
strings are recorded here so a future scope-backed provider can reproduce
them exactly.

The ``RING`` datapoint carries a warning in the original: ``"Measurement
'RING' has not been tested. Datapoint may fail."`` (segment 2, ``0x1a40``
region).  That warning is preserved as a note on every RING result.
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
from .phar import UnlockError

#: ACTION name -> dispatch enum, recovered from PRSEFALL.DLL segment 2.
ACTION_ENUM: dict[str, int] = {
    "HOOKUP": 1,
    "RISE": 2,
    "FALL": 3,
    "RING": 4,
    "OVER": 5,
    "ERROR CHECK": 6,
    "STORE": 7,
}

#: MOD column -> DAT_1030_9c36.
MOD_ENUM: dict[str, int] = {"PUL": 0, "BUR": 1, "PERF": 2}

#: ALC column -> DAT_1030_9c38.
ALC_ENUM: dict[str, int] = {"OFF": 0, "ON": 1}

#: VERNIER$ value -> retry mode.
VERNIER_MODE: dict[str, int] = {"HI": 1, "LO": 2}


class Kind(str, Enum):
    MEAS = "meas"
    CHECK = "check"
    SETUP = "setup"


ENUM_KIND: dict[int, Kind] = {
    1: Kind.SETUP,
    2: Kind.MEAS,
    3: Kind.MEAS,
    4: Kind.MEAS,
    5: Kind.MEAS,
    6: Kind.CHECK,
    7: Kind.SETUP,
}

#: Oscilloscope command groups, recovered from PRSEFALL.DLL segment 2.
SCOPE_COMMANDS: dict[int, tuple[str, ...]] = {
    0x00EC: (":ACQUIRE:POINTS ", "SOURCE FUNCTION1", "MEASURE", "TRIGGER"),
    0x1F5B: ("DISPLAY", "SOURCE TRIGGER2", "TRIGGER"),
    0x21A1: ("SOURCE %s", "MEASURE"),
    0x2569: ("SOURCE FUNCTION1", "MEASURE", "SOURCE CHANNEL2"),
    0x281C: ("SOURCE FUNCTION1", "WAVEFORM", "SOURCE FUNCTION2"),
}

#: The original's own warning about the RING datapoint.
RING_WARNING = "Measurement 'RING' has not been tested. Datapoint may fail."

INSTRUCTIONS: dict[Kind, str] = {
    Kind.MEAS: "Measure this pulse timing on the oscilloscope.",
    Kind.CHECK: "Confirm the pulse timing is within limits.",
    Kind.SETUP: "Setup step; no measurement.",
}


@dataclass
class PrsefallPoint:
    datapoint: Datapoint
    action: str
    enum: int
    kind: Kind
    mod: str | None
    alc: str | None
    vernier: str | None
    freq_mhz: str | None
    period_ms: str | None
    width_us: str | None

    @property
    def instruction(self) -> str:
        return INSTRUCTIONS[self.kind]


class Prsefall(Procedure):
    """Rise/Fall/Overshoot/Ringing."""

    name = "PRSEFALL"
    title = "RISE/FALL/OVERSHOOT/RINGING"
    datapack_name = "prsefall.003"
    required_ete = ("OSCILLOSCOPE",)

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

    def _build_points(self) -> list[PrsefallPoint]:
        points = []
        for dp in self.block.datapoints:
            action = dp.name
            if action not in ACTION_ENUM:
                raise ValueError(
                    f"prsefall.003 datapoint {dp.index} has ACTION {action!r}, "
                    f"which is not in the recovered dispatch table"
                )
            enum = ACTION_ENUM[action]
            points.append(
                PrsefallPoint(
                    datapoint=dp,
                    action=action,
                    enum=enum,
                    kind=ENUM_KIND[enum],
                    mod=dp.arg(self.block.columns, "MOD"),
                    alc=dp.arg(self.block.columns, "ALC"),
                    vernier=dp.arg(self.block.columns, "VERNIER"),
                    freq_mhz=dp.arg(self.block.columns, "FREQ"),
                    period_ms=dp.arg(self.block.columns, "PERIOD"),
                    width_us=dp.arg(self.block.columns, "WIDTH"),
                )
            )
        return points

    def setup(self) -> None:
        self.driver.zero_attenuator()
        self.driver.coupling("DC")
        # PRSEFALL.DLL contains no ``FM:STATE OFF`` or ``PM:STATE OFF`` literal;
        # the two writes earlier revisions sent here were copied from PHAR and
        # are removed.  UNRESOLVED: ``SOUR:AM:WID:STAT OFF`` (PRSEFALL.DLL data
        # segment 8 offset 0x4f44).

    def check_unlock(self) -> None:
        self.transport.write(
            "STAT:QUES:FREQ:ENAB 32767", source="PRSEFALL.DLL 1008:1b30"
        )
        value = self.transport.query(
            "STAT:QUES:FREQ:EVENT?", source="PRSEFALL.DLL 1008:1b4a"
        )
        try:
            code = int(float(value))
        except ValueError as exc:
            raise UnlockError(f"unparseable unlock status {value!r}") from exc
        if code:
            raise UnlockError(f"frequency loop unlocked, event register {code}")

    def _request(self, point: PrsefallPoint) -> MeasurementRequest:
        setup: dict[str, str] = {"ACTION": point.action}
        for key, value in (
            ("MOD", point.mod),
            ("ALC", point.alc),
            ("VERNIER", point.vernier),
            ("FREQ(MHz)", point.freq_mhz),
            ("PERIOD(ms)", point.period_ms),
            ("WIDTH(us)", point.width_us),
        ):
            if value not in (None, "0"):
                setup[key] = value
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
                # ``ERROR CHECK`` is an executed step, not a placeholder: the
                # DLL enables the frequency-questionable register, reads its
                # event latch and fails the row when anything is set.  The
                # datapack gives the row an upper limit of 1.0, so a clear
                # register (0) passes and any unlock bit fails.
                try:
                    self.check_unlock()
                except UnlockError as exc:
                    result.results.append(
                        DatapointResult(
                            datapoint=point.datapoint,
                            outcome=Outcome.FAIL,
                            measured=float(point.datapoint.ul or 1.0) + 1.0,
                            units=point.datapoint.units,
                            note=str(exc),
                        )
                    )
                else:
                    result.results.append(
                        DatapointResult(
                            datapoint=point.datapoint,
                            outcome=Outcome.PASS,
                            measured=0.0,
                            units=point.datapoint.units,
                            note="unlock register clear",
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
            row = self.evaluate(point.datapoint, measured)
            if point.action == "RING":
                row.note = RING_WARNING
            result.results.append(row)
        return result
