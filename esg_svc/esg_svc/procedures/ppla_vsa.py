"""PPLA_VSA — Power Level Accuracy (datapack ``ppla_vsa.014``, TEST04).

The largest procedure in the package: 168 datapoints covering 145 power
measurements across the full 0.277 MHz - 3 GHz range and the full attenuator
range from +17 dBm down to -127 dBm.

Recovered structure
-------------------

``PPLA_VSA.DLL`` assigns the ACTION enum in segment 2 (``0x25e6``-``0x2738``),
storing into ``DAT_1030_84da``:

===== ============== ====== ==========================================
enum  ACTION         kind   note
===== ============== ====== ==========================================
1     PLA_HKUP       setup  no measurement
2     MEASPWR        meas   measure power at the given frequency/level
3     STORE_REF      setup  store the current reading as a reference
4     SETUP_2        setup  switch the analyser to the 10 MHz-2 GHz band
5     SET_REF        setup  set the analyser reference level
6     SETUP_3        setup  switch the analyser to the 2-3 GHz band
7     SETUP_4        setup  switch the analyser to the 2.4-3 GHz band
8     STORE          setup  persists calibration
===== ============== ====== ==========================================

A second variable, ``DAT_1030_84dc``, holds the analyser reference-level index
used by ``SET_REF``.  Segment 2 (``0x2792``-``0x2856``) assigns it 0-5 and
``DAT_1030_84de`` alongside it holds the matching level in dBm.  The levels
are stored as doubles in segment 6 and read back as:

===== ===========
index level (dBm)
===== ===========
0     -60.0
1     -100.0
2     -110.0
3     -120.0
4     -127.0
5     (unused)
===== ===========

The analyser commands
---------------------

``PPLA_VSA.DLL`` segment 6 carries the analyser setup strings.  They are
analyser commands, not DUT commands, so this port records them and does not
emit them:

* ``AUTO CAL=ONCE``, ``AUTO ZERO CAL=ONCE``
* ``VOLTAGE AUTORANGE SINGLE=CHAN 1 ``
* ``MARKER Y REL``, ``?MARKER Y``
* ``REFERENCE LEVEL``
* ``TRACE 1 MARKER OFFSET=OFF`` / ``=ON`` / ``=ZERO``
* ``MARKER TO REFERENCE=TRACE 1``
* ``INSTRUMENT MODE=SCALAR``, ``RANGE TRACKING=OFF``
* ``RECEIVER TYPE=HIGH`` / ``=LOW``
* ``FFT WINDOW TYPE=FLATTOP``, ``RBW=AUTO OFF``, ``ARB RBW=ON``
* ``CHAN 1 FREQ POINTS``, ``AVG=ON``, ``AVERAGE TYPE=POWER``,
  ``AVERAGE ACTION=NORMAL``, ``FAST AVERAGE=ON``
* ``CALC1:MARK:MAX:TRAC ON``

Two operator prompts are carried verbatim:

* ``%Skip 100KHz to 10MHz frequency range. Proceed to next setup.%``
* ``%Skip 10MHz to 2GHz frequency range. Proceed to next setup.%``

The ``UNB`` option tag
----------------------

Twelve rows carry ``OPTION = UNB``.  Segment 2 (``0x02bc``) has a branch that,
when the ``UNB`` flag is clear, overwrites the row's limits with
``-DBL_MAX``/``+DBL_MAX`` — that is, it disables the limit check.  Which
condition sets that flag is **not recovered**: the flag lives at
``DAT_1030_0358`` and nothing in the DLL writes it, so it is set by the test
executive from the datapack's ``OPTION`` column, and the polarity of the
comparison (``JNZ`` skips the branch) means the branch runs when the flag is
*zero*.

Because the polarity cannot be settled from the binary alone, this port keeps
the datapack limits for ``UNB`` rows.  That is the conservative choice: a
reading outside 16.0-18.0 dBm is reported as a failure rather than silently
accepted.  The alternative — disabling the check — could hide a real fault on
an instrument where a wrong power level can damage the output stage.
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

#: ACTION name -> dispatch enum, recovered from PPLA_VSA.DLL segment 2.
ACTION_ENUM: dict[str, int] = {
    "PLA_HKUP": 1,
    "MEASPWR": 2,
    "STORE_REF": 3,
    "SETUP_2": 4,
    "SET_REF": 5,
    "SETUP_3": 6,
    "SETUP_4": 7,
    "STORE": 8,
}

#: Analyser reference-level index -> level in dBm, from segment 6 doubles.
REFERENCE_LEVELS: dict[int, float] = {
    0: -60.0,
    1: -100.0,
    2: -110.0,
    3: -120.0,
    4: -127.0,
}

#: Analyser command groups, recovered from PPLA_VSA.DLL segment 6.
ANALYSER_COMMANDS: dict[str, tuple[str, ...]] = {
    "calibrate": ("AUTO CAL=ONCE", "AUTO ZERO CAL=ONCE"),
    "autorange": ("VOLTAGE AUTORANGE SINGLE=CHAN 1 ",),
    "marker_rel": ("MARKER Y REL",),
    "marker_read": ("?MARKER Y",),
    "reference_level": ("REFERENCE LEVEL",),
    "marker_offset_off": ("TRACE 1 MARKER OFFSET=OFF",),
    "marker_offset_on": ("TRACE 1 MARKER OFFSET=ON",),
    "marker_offset_zero": ("TRACE 1 MARKER OFFSET=ZERO",),
    "marker_to_ref": ("MARKER TO REFERENCE=TRACE 1",),
    "scalar": ("INSTRUMENT MODE=SCALAR", "RANGE TRACKING=OFF"),
    "receiver_high": ("RECEIVER TYPE=HIGH",),
    "receiver_low": ("RECEIVER TYPE=LOW",),
    "fft": ("FFT WINDOW TYPE=FLATTOP", "RBW=AUTO OFF", "ARB RBW=ON"),
    "points": ("CHAN 1 FREQ POINTS",),
    "average": (
        "AVG=ON",
        "AVERAGE TYPE=POWER",
        "AVERAGE ACTION=NORMAL",
        "FAST AVERAGE=ON",
    ),
    "marker_max": ("CALC1:MARK:MAX:TRAC ON",),
}

#: Operator prompts carried verbatim by the DLL.
SKIP_PROMPTS: tuple[str, ...] = (
    "%Skip 100KHz to 10MHz frequency range. Proceed to next setup.%",
    "%Skip 10MHz to 2GHz frequency range. Proceed to next setup.%",
)

#: The option tag whose limit-check behaviour could not be settled.
UNRESOLVED_OPTION = "UNB"


class Kind(str, Enum):
    MEAS = "meas"
    SETUP = "setup"


ENUM_KIND: dict[int, Kind] = {
    1: Kind.SETUP,
    2: Kind.MEAS,
    3: Kind.SETUP,
    4: Kind.SETUP,
    5: Kind.SETUP,
    6: Kind.SETUP,
    7: Kind.SETUP,
    8: Kind.SETUP,
}

INSTRUCTIONS: dict[Kind, str] = {
    Kind.MEAS: "Measure the output power at this frequency and level.",
    Kind.SETUP: "Setup step; no measurement.",
}


@dataclass
class PplaPoint:
    datapoint: Datapoint
    action: str
    enum: int
    kind: Kind
    freq_mhz: str | None
    ampl_dbm: str | None

    @property
    def instruction(self) -> str:
        return INSTRUCTIONS[self.kind]

    @property
    def limits_overridden(self) -> bool:
        """True when the DLL would have disabled this row's limit check."""
        return self.datapoint.option == UNRESOLVED_OPTION


class PplaVsa(Procedure):
    """Power Level Accuracy."""

    name = "PPLA_VSA"
    title = "ATTENUATOR VER"
    datapack_name = "ppla_vsa.014"
    required_ete = ("POWER METER", "VEC. SIG. ANALYZER")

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

    def _build_points(self) -> list[PplaPoint]:
        points = []
        for dp in self.block.datapoints:
            action = dp.name
            if action not in ACTION_ENUM:
                raise ValueError(
                    f"ppla_vsa.014 datapoint {dp.index} has ACTION {action!r}, "
                    f"which is not in the recovered dispatch table"
                )
            enum = ACTION_ENUM[action]
            points.append(
                PplaPoint(
                    datapoint=dp,
                    action=action,
                    enum=enum,
                    kind=ENUM_KIND[enum],
                    freq_mhz=dp.arg(self.block.columns, "FREQ"),
                    ampl_dbm=dp.arg(self.block.columns, "AMPL"),
                )
            )
        return points

    def setup(self) -> None:
        self.driver.zero_attenuator()
        self.driver.coupling("DC")

    def _request(self, point: PplaPoint) -> MeasurementRequest:
        setup: dict[str, str] = {"ACTION": point.action}
        for key, value in (
            ("FREQ(MHz)", point.freq_mhz),
            ("AMPL(dBm)", point.ampl_dbm),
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
            if point.limits_overridden and row.note is None:
                row.note = (
                    "UNB row: the DLL may disable this limit check; "
                    "the datapack limit is applied here"
                )
            result.results.append(row)
        return result
