"""PPLS — Pulse ON/OFF Ratio (datapack ``ppls.003``, TEST20).

Measures the pulse on/off ratio at 40 frequencies in two vernier bands, in
two modulation modes (``STD`` and ``PERF``), against 80 dB (STD) and 70 dB
(PERF) limits.

Recovered structure
-------------------

``PPLS.DLL`` has **no ACTION dispatch enum**.  Its datapack column spec is
``MEASUREMENT$;MOD_TYPE$;VERNIER$;RF FREQ (MHZ)`` and the DLL switches on the
``MOD_TYPE$`` value instead.  The strings it compares against are in segment
8 at ``0x050a``-``0x0519``:

* ``bbg``   — baseband generator mode
* ``burst`` — burst mode
* ``perf``  — performance mode
* ``std``   — standard mode

and the measurement names at ``0x04b8``-``0x04f5``:

* ``on/off ratio``
* ``pulse_on/off_hkup``
* ``burst_on/off_hkup``
* ``error check``
* ``store``

The DLL rejects a datapack that pairs this test with a ``BURST`` or ``BBG``
measurement, with the messages at ``0x0368`` and ``0x0409``:

    This is 'Pulse ON/OFF Ratio' test. This test datapack should not have a
    datapoint with measurement BURST.
    This test will abort.

``ppls.003`` uses only ``STD`` and ``PERF``, so those guards never fire for
E4425B.  They are reproduced as a validation step so a wrong datapack is
rejected rather than silently measured.

Because there is no ACTION enum, this module keys on the datapoint NAME and
the ``MOD_TYPE$`` value, which is what the binary does.  There is no enum
table to cite, and none is invented.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from ..datapacks.parser import Datapack, Datapoint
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

#: MOD_TYPE$ values the DLL recognises, from segment 8 offsets 0x050a-0x0519.
MOD_TYPES: frozenset[str] = frozenset({"bbg", "burst", "perf", "std"})

#: MOD_TYPE$ values this test refuses, with the DLL's own message.
REJECTED_MOD_TYPES: dict[str, str] = {
    "burst": (
        "This is 'Pulse ON/OFF Ratio' test. This test datapack should not "
        "have a datapoint with measurement BURST."
    ),
    "bbg": (
        "This is 'Pulse ON/OFF Ratio' test. This test datapack should not "
        "have a datapoint with measurement BBG."
    ),
}

#: Datapoint names the DLL recognises, from segment 8 offsets 0x04b8-0x04f5.
MEASUREMENT_NAMES: frozenset[str] = frozenset(
    {"on/off ratio", "pulse_on/off_hkup", "burst_on/off_hkup", "error check", "store"}
)

#: VERNIER$ value -> retry mode.
VERNIER_MODE: dict[str, int] = {"HI": 1, "LO": 2}


class Kind(str, Enum):
    MEAS = "meas"
    CHECK = "check"
    SETUP = "setup"


#: Datapoint name (lower-cased) -> kind.
NAME_KIND: dict[str, Kind] = {
    "on/off ratio": Kind.MEAS,
    "pulse_on/off_hkup": Kind.SETUP,
    "burst_on/off_hkup": Kind.SETUP,
    "error check": Kind.CHECK,
    "store": Kind.SETUP,
}

INSTRUCTIONS: dict[Kind, str] = {
    Kind.MEAS: "Measure the pulse on/off ratio.",
    Kind.CHECK: "Confirm the pulse on/off ratio is within limits.",
    Kind.SETUP: "Setup step; no measurement.",
}


@dataclass
class PplsPoint:
    datapoint: Datapoint
    name: str
    kind: Kind
    mod_type: str | None
    vernier: str | None
    freq_mhz: str | None

    @property
    def instruction(self) -> str:
        return INSTRUCTIONS[self.kind]


def validate_datapack(datapack: Datapack) -> None:
    """Reject a datapack the original would reject.

    The DLL refuses ``BURST`` and ``BBG`` measurements for this test.  It also
    only knows the five measurement names above; anything else is a datapack
    error.

    ``MOD_TYPE$`` is only meaningful on a measurement row.  The setup rows
    (``PULSE_ON/OFF_HKUP``, ``STORE``) carry ``0`` in that column as a
    placeholder, exactly as the shipped datapack does, so the column is
    checked only where the DLL actually switches on it.
    """
    block = datapack.block
    for dp in block.datapoints:
        name = dp.name.lower()
        if name not in NAME_KIND:
            raise ValueError(
                f"ppls.003 datapoint {dp.index} has measurement {dp.name!r}, "
                f"which the DLL does not recognise"
            )
        if NAME_KIND[name] is not Kind.MEAS:
            continue
        mod = dp.arg(block.columns, "MOD_TYPE")
        if mod is None:
            continue
        mod = mod.lower()
        if mod in REJECTED_MOD_TYPES:
            raise ValueError(
                f"ppls.003 datapoint {dp.index}: {REJECTED_MOD_TYPES[mod]} "
                f"This test will abort."
            )
        if mod not in MOD_TYPES:
            raise ValueError(
                f"ppls.003 datapoint {dp.index} has MOD_TYPE {mod!r}, "
                f"which the DLL does not recognise"
            )


class Ppls(Procedure):
    """Pulse ON/OFF Ratio."""

    name = "PPLS"
    title = "Pulse ON/OFF Ratio"
    datapack_name = "ppls.003"
    required_ete = ("SPECTRUM ANALYZER",)

    def __init__(
        self,
        datapack,
        transport: Transport,
        provider: MeasurementProvider | None = None,
    ) -> None:
        super().__init__(datapack, transport)
        validate_datapack(datapack)
        self.driver = Driver(transport, self.name)
        self.provider = provider
        self.points = self._build_points()

    def _build_points(self) -> list[PplsPoint]:
        points = []
        for dp in self.block.datapoints:
            name = dp.name.lower()
            points.append(
                PplsPoint(
                    datapoint=dp,
                    name=dp.name,
                    kind=NAME_KIND[name],
                    mod_type=dp.arg(self.block.columns, "MOD_TYPE"),
                    vernier=dp.arg(self.block.columns, "VERNIER"),
                    freq_mhz=dp.arg(self.block.columns, "RF FREQ"),
                )
            )
        return points

    def setup(self) -> None:
        self.driver.zero_attenuator()
        self.driver.coupling("DC")
        # PPLS.DLL contains no ``FM:STATE OFF`` or ``PM:STATE OFF`` literal at
        # all (searched every segment).  Earlier revisions of this procedure
        # emitted both, copied from PHAR; that was invented and is removed.
        # The only state command PPLS does carry is the wideband-AM pair below,
        # and which datapoint triggers it is not recovered, so it is not sent.
        # UNRESOLVED: ``SOUR:AM:WID:STAT OFF`` (PPLS.DLL data segment 8
        # offset 0x66f6).

    def check_unlock(self) -> None:
        self.transport.write(
            "STAT:QUES:FREQ:ENAB 32767", source="PPLS.DLL 1018:9cef"
        )
        value = self.transport.query(
            "STAT:QUES:FREQ:EVENT?", source="PPLS.DLL 1018:9d0c"
        )
        try:
            code = int(float(value))
        except ValueError as exc:
            raise UnlockError(f"unparseable unlock status {value!r}") from exc
        if code:
            raise UnlockError(f"frequency loop unlocked, event register {code}")

    def _request(self, point: PplsPoint) -> MeasurementRequest:
        setup: dict[str, str] = {"MEASUREMENT": point.name}
        for key, value in (
            ("MOD_TYPE", point.mod_type),
            ("VERNIER", point.vernier),
            ("RF FREQ (MHz)", point.freq_mhz),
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
