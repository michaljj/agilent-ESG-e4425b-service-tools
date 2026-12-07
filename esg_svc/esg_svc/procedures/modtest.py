"""Shared machinery for the ten modulation tests.

The ten modulation tests (``PFMACCY``, ``PFMDIST``, ``PAMACCY``, ``PAMDIST``,
``PPMACCY``, ``PPMDIS``, ``PFMFRSP``, ``PAMFRSP``, ``PPMFRSP``, ``PDCFM``) are
structurally identical.  Each one:

* has **no ACTION dispatch enum** — the DLL switches on the datapoint name,
  which is the first datapack column (``TEST$``, ``TEST_TYPE$``, ``MEAS$`` or
  ``MEASUREMENT$``);
* sends the same two-command setup preamble, ``:POW:ATT 0dB`` then
  ``:COUP DC``;
* measures one value per non-setup datapoint and compares it against the
  datapack limits;
* ends with a ``STORE`` row.

Recovered per-DLL evidence
--------------------------

The setup preamble is the same code in every one of the ten DLLs: a call to
the ``:POW:ATT 0dB`` helper followed by a call to the ``:COUP `` helper with
``DC``.  In ``PFMACCY.DLL`` those are segment 3 functions ``0x15de`` and
``0x1698``; the same pair appears at the same offsets in the other nine.

``PDCFM.DLL`` is the only one that adds DUT commands.  Its segment 1 function
``0x1308`` pushes, in order, ``:COUP DC`` (``0x14f4``), `` EXT1``
(``0x1511``), `` on`` (``0x152e``), ``:FM:EXT:COUP DC`` (``0x1664``) and
``:FM:STATE ON`` (``0x1676``).  The first three are arguments to the shared
``:COUP`` helper; the last two are DUT writes.

``PFMFRSP.DLL`` carries three extra strings — ``:FREQ 1 KHZ``, ``:SOUR:`` and
``:FREQ `` — which are counter commands, not DUT commands.  They are recorded
in :data:`ETE_COMMANDS` and are not emitted.

Datapoint names, recovered from each DLL's data segment
-------------------------------------------------------

=====================  ==========================================
DLL                    names
=====================  ==========================================
PFMACCY                acc, fm_acc_hkup, store
PFMDIST                dis, dist, fm_dis_hkup, store
PAMACCY                acc, am_acc_hkup, am_acc_1, am_acc_2,
                       dis, dist, am_dis_hkup, am_dis_1, am_dis_2,
                       store, hi, high, lo, low
PAMDIST                (same set as PAMACCY)
PPMACCY                acc, pm_acc_hkup, store
PPMDIS                 dis, dist, pm_dis_hkup, store
PFMFRSP                flat, fla, dis, dist, acc, accy,
                       fm_bw_hkup, store
PAMFRSP                flt, fla, flat, acc, dis, dist,
                       am_bw_hkup, am_bw_1, store, hi, high, lo, low
PPMFRSP                acc, fla, flat, pm_bw_hkup, store
PDCFM                  cal_dcfm, dcfm_off_hkup, meas, store
=====================  ==========================================

``hi``/``high``/``lo``/``low`` are the ``VERNIER`` column values, not
datapoint names; they are listed because they live in the same string block.

The ``PAMACCY``/``PAMDIST`` guard
---------------------------------

Both DLLs carry the message ``"Low vernier datapoint is not supported by the
test."`` followed by ``"This test will abort."`` and ``"Datapack Error"``.
The guard fires when a datapoint asks for the ``LO`` vernier on a model whose
firmware does not support it.  ``pamaccy.014`` and ``pamdist.014`` use only
``HI``, so it never fires for E4425B; it is reproduced as a validation step so
a wrong datapack is rejected rather than silently measured.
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

#: Datapoint names that mean "setup step, do not measure".
SETUP_NAMES: frozenset[str] = frozenset(
    {
        "fm_acc_hkup",
        "fm_dis_hkup",
        "am_acc_hkup",
        "am_acc_1",
        "am_acc_2",
        "am_dis_hkup",
        "am_dis_1",
        "am_dis_2",
        "pm_acc_hkup",
        "pm_dis_hkup",
        "fm_bw_hkup",
        "am_bw_hkup",
        "am_bw_1",
        "pm_bw_hkup",
        "dcfm_off_hkup",
        "store",
    }
)

#: Datapoint names that mean "calibrate, do not measure".
CAL_NAMES: frozenset[str] = frozenset({"cal_dcfm"})

#: The ``PAMACCY``/``PAMDIST`` low-vernier guard, verbatim from the DLL.
LOW_VERNIER_MESSAGE = "Low vernier datapoint is not supported by the test."

#: Counter commands carried by ``PFMFRSP.DLL``.  These go to the counter, not
#: the DUT, so this port records them and does not emit them.
ETE_COMMANDS: dict[str, tuple[str, ...]] = {
    "PFMFRSP": (":FREQ 1 KHZ", ":SOUR:", ":FREQ "),
}


class Kind(str, Enum):
    MEAS = "meas"
    CAL = "cal"
    SETUP = "setup"


def classify(name: str, datapoint: Datapoint | None = None) -> Kind:
    """Decide what a datapoint is.

    A row with no lower and no upper limit is a setup row: the original
    measures nothing there, which is why the datapack leaves both limits as
    ``**``.  That rule is used in addition to the name list so a datapack that
    introduces a new setup row is still handled correctly.
    """
    key = name.lower()
    if key in SETUP_NAMES:
        return Kind.SETUP
    if key in CAL_NAMES:
        return Kind.CAL
    if datapoint is not None and datapoint.ll is None and datapoint.ul is None:
        return Kind.SETUP
    return Kind.MEAS


@dataclass
class ModPoint:
    datapoint: Datapoint
    name: str
    kind: Kind
    args: dict[str, str]

    @property
    def instruction(self) -> str:
        if self.kind is Kind.SETUP:
            return "Setup step; no measurement."
        if self.kind is Kind.CAL:
            return "Calibration step; no measurement."
        return "Measure this modulation value."


class ModTest(Procedure):
    """Base class for the ten modulation tests.

    Subclasses set :attr:`name`, :attr:`title`, :attr:`datapack_name`,
    :attr:`required_ete` and, where the DLL adds DUT commands,
    :attr:`extra_setup`.
    """

    #: Extra DUT commands the DLL sends after the shared preamble.
    extra_setup: tuple[tuple[str, str], ...] = ()

    #: Set when the DLL carries the low-vernier guard.
    low_vernier_guard: bool = False

    def __init__(
        self,
        datapack: Datapack,
        transport: Transport,
        provider: MeasurementProvider | None = None,
    ) -> None:
        super().__init__(datapack, transport)
        self.driver = Driver(transport, self.name)
        self.provider = provider
        if self.low_vernier_guard:
            self._check_low_vernier(datapack)
        self.points = self._build_points()

    def _check_low_vernier(self, datapack: Datapack) -> None:
        block = datapack.block
        for dp in block.datapoints:
            vernier = dp.arg(block.columns, "VERNIER")
            if vernier is not None and vernier.upper() == "LO":
                raise ValueError(
                    f"{self.datapack_name} datapoint {dp.index}: "
                    f"{LOW_VERNIER_MESSAGE} This test will abort."
                )

    def _build_points(self) -> list[ModPoint]:
        block = self.block
        points = []
        for dp in block.datapoints:
            args = {
                column.key: dp.args[i]
                for i, column in enumerate(block.columns[1:])
                if i < len(dp.args)
            }
            points.append(
                ModPoint(
                    datapoint=dp,
                    name=dp.name,
                    kind=classify(dp.name, dp),
                    args=args,
                )
            )
        self._has_coup_column = "COUP" in {c.key for c in block.columns}
        #: Coupling state the instrument is in.  The preamble sends ``DC``, so
        #: that is where every modulation procedure starts.
        self._coupling = "DC"
        return points

    def setup(self) -> None:
        self.driver.zero_attenuator()
        self.driver.coupling("DC")
        for text, source in self.extra_setup:
            self.transport.write(text, source=source)

    def _apply_coupling(self, point: ModPoint) -> None:
        """Send ``:COUP <token>`` when the datapoint asks for a different one.

        Three procedures carry a ``COUP$`` column and mean it per datapoint:
        ``pfmfrsp.000`` uses ``AC``, ``DC`` and ``NA``; ``pamfrsp.014`` uses
        ``AC``; ``ppmfrsp.000`` uses ``AC`` and ``DC``.  The other modulation
        procedures have no such column, which is why the setup preamble sends
        ``:COUP DC`` once.

        ``NA`` means "not applicable" and must not be sent as a token -- the
        original treats it as a marker, not a value.  A literal ``0`` is the
        datapack's empty-cell placeholder for the setup rows and is skipped for
        the same reason.
        """
        token = str(point.datapoint.arg(self.block.columns, "COUP") or "")
        token = token.strip().upper()
        if token in ("", "0", "NA"):
            return
        # Only a CHANGE is sent.  The datapacks list the same token on long runs
        # of consecutive rows (pfmfrsp.000 has eighteen ``AC`` rows in a row), and
        # re-sending it on every row would put writes on the wire the original
        # never made.  ``DC`` is already the preamble's state, so it produces no
        # write at all until something else has changed it.
        if token == self._coupling:
            return
        self.driver.coupling(token)
        self._coupling = token

    def _request(self, point: ModPoint) -> MeasurementRequest:
        setup = {"MEASUREMENT": point.name}
        for key, value in point.args.items():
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
            if point.kind is not Kind.MEAS:
                note = "setup step" if point.kind is Kind.SETUP else "calibration step"
                result.results.append(
                    DatapointResult(
                        datapoint=point.datapoint,
                        outcome=Outcome.SKIPPED,
                        units=point.datapoint.units,
                        note=note,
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
            if self._has_coup_column:
                self._apply_coupling(point)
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
