"""PNHAR — Spurs (datapack ``pnhar.014``, TEST10).

Measures spurs at 28 offsets from the carrier, in two vernier bands, against
per-row dBc limits.

Recovered structure
-------------------

``PNHAR.DLL`` assigns the ACTION enum in segment 2 (``0x1e19``-``0x2467``),
storing into ``DAT_1030_8aee``:

===== ============== ====== ==========================================
enum  ACTION         kind   note
===== ============== ====== ==========================================
1     ERROR CHECK    check  unlock-status check
2     SPUR_HKUP      setup  no measurement
3     FRAC N         meas   spur from the fractional-N synthesiser
4     F/2            meas   spur at half the carrier
5     WCDMA          meas   WCDMA-format spur (dead for E4425B)
6     PHS            meas   PHS-format spur (dead for E4425B)
7     PDC            meas   PDC-format spur (dead for E4425B)
8     NADC           meas   NADC-format spur (dead for E4425B)
13    BBG 2.5 SB     meas   baseband-generated spur, 2.5 MHz sideband
14    BBG 10 SB      meas   baseband-generated spur, 10 MHz sideband
15    BBG 20 SB      meas   baseband-generated spur, 20 MHz sideband
16    BBG 30 SB      meas   baseband-generated spur, 30 MHz sideband
17    REF 5 BB       meas   reference spur, 5 MHz beat
18    REF 10 BB      meas   reference spur, 10 MHz beat
19    REF 10 SB      meas   reference spur, 10 MHz sideband
20    POWER SUP BB   meas   power-supply spur, beat
21    P/S SB         meas   power-supply spur, sideband
22    RF FEEDTHRU    meas   RF feedthrough
23    LO FEEDTHRU    meas   LO feedthrough
24    MIX 3/2        meas   3/2 mixing product
25    SWP WIDE       meas   sweep spur, wide
26    SWP NARR       meas   sweep spur, narrow
27    SWP SMALL      meas   sweep spur, small
28    STORE          setup  persists calibration
42    SAMPLER        meas   sampler spur
43    FNX250         meas   fractional-N spur, 250 MHz reference
44    IFX250         meas   integer-N spur, 250 MHz reference
45    5X2.93         meas   spur at 5 x 2.93 MHz (string is verbatim)
46    FNX2.93        meas   fractional-N spur, 2.93 MHz reference
47    COMB           meas   comb generator spur
50    FNX250B        meas   fractional-N spur, 250 MHz reference, band B
51    FIFXFNB        meas   IF fractional-N spur, band B
52    IFX250B        meas   integer-N spur, 250 MHz reference, band B
53    FRACN          meas   fractional-N synthesiser spur
54    FN FEEDTHRU    meas   fractional-N feedthrough
55    FN FEED        meas   fractional-N feed
===== ============== ====== ==========================================

Enums 9-12, 29-32, 41 and 48-49 are absent from the chain: the DLL skips
them, so no ACTION maps to them.  ``MID`` is written to ``DAT_1030_8af0`` (3)
and is the third ``VERNIER$`` value alongside ``HI`` and ``LO``.

Enums 33-40 are assigned, but **not** by a string comparison.  A second
switch in segment 2 (``0x08a0``-``0x0948``) indexes a jump table at
``0x1c64`` with a signed offset taken from the datapack's ``INDEX`` column.
The offset table at ``0x1c54`` is ``-50, -45, -30, -10, +10, +30, +45, +50``
and the eight targets store enums 33-40 in that order.  There is no ACTION
string for these, so they cannot be named from the binary; they are recorded
here as :data:`OFFSET_ENUMS` and are unreachable from ``pnhar.014``, whose
``INDEX`` values are ``-10, 10, -30, 30, 0, 34, 7, 8, 13, 20, 28, 32``.

Enum 45's string is literally ``5X2.93`` in the binary (segment 8, offset
``0x15ee``); it is not a transcription error here.  ``pnhar.014`` uses
``FNX2.93`` (enum 46) instead, so enum 45 is unreachable for E4425B.

The WCDMA/PHS/PDC/NADC actions are present in the binary but unreachable on
an E4425B: the model is analog-only (options 1E5/1E6) and ``pnhar.014``
contains no datapoint with those ACTIONs.  They are recorded here for
completeness and are never dispatched.

Setup preamble
--------------

``TSMEASURE`` (``1008:00c4``) sends, in order: ``:POW:ATT 0dB``,
``:COUP DC``, ``FM:STATE OFF``, ``PM:STATE OFF``, then the unlock check
(``STAT:QUES:FREQ:ENAB 32767`` / ``STAT:QUES:FREQ:EVENT?``).

``PNHAR.DLL`` additionally carries three diagnostic commands that the
original uses to place the synthesiser for the FRAC N and F/2 spurs:

* ``DIAG:YO:FREQ %lfE6``
* ``DIAG:FRACN:FREQ %lf``
* ``DIAG:SAMP:IF?``

and three ``DIAG:FLEX:MEM:VAL`` writes.  Which datapoint triggers which is
**not recovered**, so this port does not emit them; the provider is told the
ACTION and the frequencies and the operator sets the instrument.  Emitting a
diagnostic command at the wrong moment would move the synthesiser while a
measurement is in progress.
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

#: ACTION name -> dispatch enum, recovered from PNHAR.DLL segment 2.
ACTION_ENUM: dict[str, int] = {
    "ERROR CHECK": 1,
    "SPUR_HKUP": 2,
    "FRAC N": 3,
    "F/2": 4,
    "WCDMA": 5,
    "PHS": 6,
    "PDC": 7,
    "NADC": 8,
    "BBG 2.5 SB": 13,
    "BBG 10 SB": 14,
    "BBG 20 SB": 15,
    "BBG 30 SB": 16,
    "REF 5 BB": 17,
    "REF 10 BB": 18,
    "REF 10 SB": 19,
    "POWER SUP BB": 20,
    "P/S SB": 21,
    "RF FEEDTHRU": 22,
    "LO FEEDTHRU": 23,
    "MIX 3/2": 24,
    "SWP WIDE": 25,
    "SWP NARR": 26,
    "SWP SMALL": 27,
    "STORE": 28,
    "SAMPLER": 42,
    "FNX250": 43,
    "IFX250": 44,
    "5X2.93": 45,
    "FNX2.93": 46,
    "COMB": 47,
    "FNX250B": 50,
    "FIFXFNB": 51,
    "IFX250B": 52,
    "FRACN": 53,
    "FN FEEDTHRU": 54,
    "FN FEED": 55,
}

#: Enums the DLL never assigns.  Recorded so a future datapack cannot silently
#: map an ACTION onto a value the binary does not use.
UNUSED_ENUMS: tuple[int, ...] = (9, 10, 11, 12, 29, 30, 31, 32, 41, 48, 49)

#: Enums assigned by the ``INDEX``-offset jump table rather than by an ACTION
#: string.  Keyed by the signed offset from the datapack's ``INDEX`` column.
#: These have no name in the binary and no row in ``pnhar.014``.
OFFSET_ENUMS: dict[int, int] = {
    -50: 33,
    -45: 34,
    -30: 35,
    -10: 36,
    10: 37,
    30: 38,
    45: 39,
    50: 40,
}


class Kind(str, Enum):
    CHECK = "check"
    MEAS = "meas"
    SETUP = "setup"


ENUM_KIND: dict[int, Kind] = {
    1: Kind.CHECK,
    2: Kind.SETUP,
    3: Kind.MEAS,
    4: Kind.MEAS,
    5: Kind.MEAS,
    6: Kind.MEAS,
    7: Kind.MEAS,
    8: Kind.MEAS,
    13: Kind.MEAS,
    14: Kind.MEAS,
    15: Kind.MEAS,
    16: Kind.MEAS,
    17: Kind.MEAS,
    18: Kind.MEAS,
    19: Kind.MEAS,
    20: Kind.MEAS,
    21: Kind.MEAS,
    22: Kind.MEAS,
    23: Kind.MEAS,
    24: Kind.MEAS,
    25: Kind.MEAS,
    26: Kind.MEAS,
    27: Kind.MEAS,
    28: Kind.SETUP,
    33: Kind.MEAS,
    34: Kind.MEAS,
    35: Kind.MEAS,
    36: Kind.MEAS,
    37: Kind.MEAS,
    38: Kind.MEAS,
    39: Kind.MEAS,
    40: Kind.MEAS,
    42: Kind.MEAS,
    43: Kind.MEAS,
    44: Kind.MEAS,
    45: Kind.MEAS,
    46: Kind.MEAS,
    47: Kind.MEAS,
    50: Kind.MEAS,
    51: Kind.MEAS,
    52: Kind.MEAS,
    53: Kind.MEAS,
    54: Kind.MEAS,
    55: Kind.MEAS,
}

#: VERNIER$ value -> retry mode written to DAT_1030_8af0.
VERNIER_MODE: dict[str, int] = {"HI": 1, "LO": 2, "MID": 3}

#: ACTIONs that only exist for digital-modulation models.
DIGITAL_ONLY: frozenset[str] = frozenset({"WCDMA", "PHS", "PDC", "NADC"})

INSTRUCTIONS: dict[Kind, str] = {
    Kind.CHECK: "Confirm no frequency loop is unlocked.",
    Kind.MEAS: "Measure the spur level relative to the carrier.",
    Kind.SETUP: "Setup step; no measurement.",
}


@dataclass
class PnharPoint:
    datapoint: Datapoint
    action: str
    enum: int
    kind: Kind
    vernier: str | None
    rf_freq_mhz: str | None
    spur_freq_mhz: str | None
    index: str | None

    @property
    def instruction(self) -> str:
        return INSTRUCTIONS[self.kind]


class Pnhar(Procedure):
    """Spurs."""

    name = "PNHAR"
    title = "Spurs"
    datapack_name = "pnhar.014"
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

    def _build_points(self) -> list[PnharPoint]:
        points = []
        for dp in self.block.datapoints:
            action = dp.name
            if action not in ACTION_ENUM:
                raise ValueError(
                    f"pnhar.014 datapoint {dp.index} has ACTION {action!r}, "
                    f"which is not in the recovered dispatch table"
                )
            enum = ACTION_ENUM[action]
            points.append(
                PnharPoint(
                    datapoint=dp,
                    action=action,
                    enum=enum,
                    kind=ENUM_KIND[enum],
                    vernier=dp.arg(self.block.columns, "VERNIER"),
                    rf_freq_mhz=dp.arg(self.block.columns, "RF FREQ"),
                    spur_freq_mhz=dp.arg(self.block.columns, "SPUR FREQ"),
                    index=dp.arg(self.block.columns, "INDEX"),
                )
            )
        return points

    def setup(self) -> None:
        self.driver.zero_attenuator()
        self.driver.coupling("DC")
        self.transport.write("FM:STATE OFF", source="PNHAR.DLL 1008:074c")
        self.transport.write("PM:STATE OFF", source="PNHAR.DLL 1008:0777")

    def check_unlock(self) -> None:
        self.transport.write(
            "STAT:QUES:FREQ:ENAB 32767", source="PNHAR.DLL 1008:25f2"
        )
        value = self.transport.query(
            "STAT:QUES:FREQ:EVENT?", source="PNHAR.DLL 1008:260c"
        )
        try:
            code = int(float(value))
        except ValueError as exc:
            raise UnlockError(f"unparseable unlock status {value!r}") from exc
        if code:
            raise UnlockError(f"frequency loop unlocked, event register {code}")

    def _request(self, point: PnharPoint) -> MeasurementRequest:
        setup: dict[str, str] = {"ACTION": point.action}
        for key, value in (
            ("VERNIER", point.vernier),
            ("RF FREQ (MHz)", point.rf_freq_mhz),
            ("SPUR FREQ (MHz)", point.spur_freq_mhz),
            ("INDEX", point.index),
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
