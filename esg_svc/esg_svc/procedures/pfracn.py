"""PFRACN — Frac N Board Check (datapack ``pfracn.000``, TEST33).

Exact 1-to-1 port of ``PFRACN.DLL`` segment 2 (``1008:009b``-``1008:150b``)
and its statically linked ``DRV4400B.dll`` token calls.

No external equipment (ETE) is required (``TSETETOUSE`` registers 0 ETEs;
``RT_STRING[7]`` states *"This test does not require any equipment other then
the DUT."*).  All DC voltage checks use the ESG's internal ABUS ADC over SCPI
(``0xd00c`` zero ABUS, ``0xd02b`` ``DIAG:BLOC:ABUS:AVER? 1024,20``, and
``0x0618`` ``FNcorrect_abus``, where ``SYNTH_F_2`` and ``SYNTH_TUNE`` divide
by the on-board ``20/63 = 0.31746031746031744`` divider scale).

.. warning::
   Action ``F/2`` (enum 4, ``FUN_1008_0ae4``) adjusts and **writes to a
   non-volatile Xicor-style E-pot EEPROM** on the ``MG SYNTH BD`` via
   ``MG_SYNTH: INCREMENT`` (``0x1111``), ``MG_SYNTH: UP_DOWN`` (``0x1112``),
   and ``MG_SYNTH: L_SELECT_E_POT`` (``0x1113``) whenever corrected
   ``SYNTH_F_2`` is outside ``(3.0, 4.5)`` V (rev ``A0110``) or ``(2.6, 4.0)`` V
   (other revisions).  Per ``1008:0b95`` / ``1008:10db``, it returns the
   **unrounded raw (uncorrected)** ABUS reading to ``libRangeTest`` against
   ``pfracn.000``'s ``0.7..1.5`` Vdc limits.

The ``:POW:ATT 0dB`` (``1010:15ff``) and ``:COUP `` (``1010:1728``) strings
in ``PFRACN.DLL`` belong to unreachable dead library helpers (zero near or far
callers from ``TSMEASURE``) and are NOT emitted.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Callable

from ..datapacks.parser import Datapoint
from ..driver import Driver
from ..providers.base import MeasurementAborted, MeasurementProvider
from ..solver import round_fraction
from ..transport.base import Transport
from .base import DatapointResult, Outcome, Procedure, ProcedureResult

#: ACTION name -> dispatch enum, recovered from ``PFRACN.DLL`` segment 2.
ACTION_ENUM: dict[str, int] = {
    "HOOKUP": 1,
    "VOLT_REF+10": 2,
    "VOLT_REF-10": 3,
    "F/2": 4,
    "LOOP_GAIN_MAX": 5,
    "LOOP_GAIN_MIN": 6,
    "VCO_LOCK": 7,
    "VCO_VTUNE": 8,
    "FM_NONINVERT": 9,
    "FM_INVERT": 10,
    "STORE": 11,
}

#: NODE column value -> enum stored in ``DAT_1030_7998`` (``1008:05f0``-``0704``).
NODE_ENUM: dict[str, int] = {
    "10V": 1,
    "M10V": 2,
    "LOOP": 3,
    "TUNE": 4,
    "FM": 5,
}

#: Exact error text from ``PFRACN.DLL`` data segment 7 (``1030``).
UNSUPPORTED_MODEL_MSG = "The test does not support the current DUT model."
ABUS_NOT_CAL_MSG = (
    "ABUS is not calibrated properly.  Please run the ABUS Cal before "
    "proceeding with other tests -- the ABUS is used for many of the "
    "verifications. This procedure will abort"
)
FIX_FRACN_MSG = "Fix FRAC N circuit before going on!!!"

#: Verified push-site citations inside ``PFRACN.DLL``.
_FRACN_FREQ_SOURCE = "PFRACN.DLL 1008:112f"
_DAC_SEL_W_SOURCE = "PFRACN.DLL 1010:1dee"
_DAC_VAL_W_SOURCE = "PFRACN.DLL 1010:1e1e"
_SYST_ERR_SOURCE = "PFRACN.DLL 1010:1e93"

#: Verified numeric constants from ``PFRACN.DLL`` data segment 7 (``1030``).
MIDGEN_CAL_FLAG = 1.0     # 1030:0324 (f64)
CPU_P10V_LO = 9.97        # 1030:0647 (f64)
CPU_P10V_HI = 10.03       # 1030:063f (f64)
F2_FREQ_MHZ = 780.0       # 1030:0677 (f32)
F2_A0110_TARGET = 3.5     # 1030:068d (f32)
F2_OTHER_TARGET = 2.8     # 1030:0691 (f64)
F2_A0110_LO = 3.0         # 1030:06a9 (f32)
F2_A0110_HI = 4.5         # 1030:06ad (f32)
F2_OTHER_LO = 2.6         # 1030:06b1 (f64)
F2_OTHER_HI = 4.0         # 1030:06b9 (f32)
MHZ_TO_HZ = 1_000_000.0   # 1030:0757 (f32)
LOOP_GAIN_FREQ_MHZ = 750.0  # 1030:0789 (f32)
FM_FREQ_MHZ = 1000.0      # 1030:078d (f32)
EPOT_PULSES = 100         # 0x64
EPOT_FAIL_STEP = 32       # 0x20 (1008:0f40)
MAX_RETRY_ATTEMPTS = 100  # 0x64 (1008:0522)


class Kind(str, Enum):
    ABUS = "abus"
    LOCK = "lock"
    SETUP = "setup"


ENUM_KIND: dict[int, Kind] = {
    1: Kind.SETUP,
    2: Kind.ABUS,
    3: Kind.ABUS,
    4: Kind.ABUS,
    5: Kind.ABUS,
    6: Kind.ABUS,
    7: Kind.LOCK,
    8: Kind.ABUS,
    9: Kind.ABUS,
    10: Kind.ABUS,
    11: Kind.SETUP,
}

INSTRUCTIONS: dict[Kind, str] = {
    Kind.ABUS: "Measured automatically via the DUT's internal ABUS ADC.",
    Kind.LOCK: "Checked automatically via SYST:ERR? lock polling.",
    Kind.SETUP: "Setup / reset step executed automatically on the DUT.",
}


@dataclass
class PfracnPoint:
    datapoint: Datapoint
    action: str
    enum: int
    kind: Kind
    node: str | None
    node_enum: int
    freq_mhz: str | None
    freq_val: float

    @property
    def instruction(self) -> str:
        return INSTRUCTIONS[self.kind]


class Pfracn(Procedure):
    """Frac N Board Check (1-to-1 port of ``PFRACN.DLL``)."""

    name = "PFRACN"
    title = "Frac N Board Check"
    datapack_name = "pfracn.000"
    #: ``PFRACN.DLL`` ``TSETETOUSE`` registers 0 ETEs; no external equipment needed.
    required_ete: tuple[str, ...] = ()

    def __init__(
        self,
        datapack,
        transport: Transport,
        provider: MeasurementProvider | None = None,
        *,
        on_prompt: Callable[[str], None] | None = None,
        on_retry: Callable[[str], str] | None = None,
    ) -> None:
        super().__init__(datapack, transport)
        self.driver = Driver(transport, self.name)
        #: Retained for constructor compatibility with ``runner.build``; unused
        #: because ``PFRACN.DLL`` reads exclusively from the DUT's internal ABUS.
        self.provider = provider
        self.on_prompt = on_prompt
        #: Callback for ``MB_ABORTRETRYIGNORE`` (``1008:04fe``): returns
        #: ``'abort'``, ``'retry'``, or ``'ignore'``.  Defaults to ``'ignore'``.
        self.on_retry = on_retry
        self.points = self._build_points()

    def _build_points(self) -> list[PfracnPoint]:
        points: list[PfracnPoint] = []
        cols = self.block.columns
        for dp in self.block.datapoints:
            action = dp.name
            if action not in ACTION_ENUM:
                raise ValueError(
                    f"pfracn.000 datapoint {dp.index} has ACTION {action!r}, "
                    f"which is not in the recovered dispatch table"
                )
            enum = ACTION_ENUM[action]
            raw_node = dp.arg(cols, "NODE")
            if raw_node in (None, "0"):
                node = None
                node_enum = 0
            else:
                key = raw_node.upper()
                if key not in NODE_ENUM:
                    raise ValueError(
                        f"pfracn.000 datapoint {dp.index} has unknown NODE {raw_node!r}"
                    )
                node = key
                node_enum = NODE_ENUM[key]
            freq = dp.arg(cols, "FREQ")
            freq_val = dp.arg_float(cols, "FREQ") or 0.0
            points.append(
                PfracnPoint(
                    datapoint=dp,
                    action=action,
                    enum=enum,
                    kind=ENUM_KIND[enum],
                    node=node,
                    node_enum=node_enum,
                    freq_mhz=None if freq in (None, "0") else freq,
                    freq_val=freq_val,
                )
            )
        return points

    def setup(self) -> None:
        """``PFRACN.DLL`` emits no pre-HOOKUP preamble."""

    def _notify(self, message: str) -> None:
        if self.on_prompt is not None:
            self.on_prompt(message)

    def _set_dac(self, dac_enum: int, value: int) -> None:
        self.driver.set_dac_enum(
            dac_enum,
            value,
            sel_source=_DAC_SEL_W_SOURCE,
            val_source=_DAC_VAL_W_SOURCE,
        )

    def _pulse_epot(self, count: int) -> None:
        """Pulse ``MG_SYNTH: INCREMENT`` (``0x1111``) ``1`` then ``0`` ``count`` times."""
        for _ in range(count):
            self._set_dac(0x1111, 1)
            self._set_dac(0x1111, 0)

    def _set_fracn_freq_mhz(self, freq_mhz: float) -> None:
        """``FUN_1008_110f``: send ``DIAG:FRACN:FREQ %lf`` in Hz via ``0x0081``."""
        hz = freq_mhz * MHZ_TO_HZ
        self.driver.msg_output(
            f"DIAG:FRACN:FREQ {hz:.6f}", source=_FRACN_FREQ_SOURCE
        )

    def _check_abus_ref(self) -> bool:
        """``FUN_1008_0909``: verify ``CPU_P10V_REF`` is in ``[9.97, 10.03]`` V."""
        self.driver.modsys_off_for_abus()
        self.driver.zero_abus()
        raw = self.driver.meas_abus("1024, 20, CPU_P10V_REF")
        corr = self.driver.corr_abus("CPU_P10V_REF", raw)
        return CPU_P10V_LO <= corr <= CPU_P10V_HI

    def _meas_node(self, node: str) -> tuple[float, float]:
        """``FUN_1008_116d``: return ``(corrected_v, raw_v)`` for ABUS ``node``."""
        self.driver.modsys_off_for_abus()
        self.driver.zero_abus()
        raw = self.driver.meas_abus(f"1024,20,{node}")
        corr = self.driver.corr_abus(node, raw)
        return corr, raw

    def _run_f_over_2(self) -> float:
        """``FUN_1008_0ae4``: ``F/2`` check and non-volatile E-pot trim.

        Returns the **unrounded raw** ``SYNTH_F_2`` ABUS reading (matching
        ``1008:0b95`` and ``1008:10db`` passing ``param_1`` as ``raw_out`` to
        ``FUN_1008_116d``), while comparing the **corrected** voltage against
        the board-revision thresholds.
        """
        board_rev = self.driver.get_card_data("MG SYNTH BD", field_mode=2)
        is_a0110 = board_rev.upper() == "A0110"
        target = F2_A0110_TARGET if is_a0110 else F2_OTHER_TARGET

        self._set_fracn_freq_mhz(F2_FREQ_MHZ)
        corr, raw = self._meas_node("SYNTH_F_2")

        # 1008:0bbb..0c2c: strict in-range early return (no E-pot write).
        if is_a0110:
            if F2_A0110_LO < corr < F2_A0110_HI:
                return raw
        else:
            if F2_OTHER_LO < corr < F2_OTHER_HI:
                return raw

        # 1008:0c2d..0d84: reset E-pot to one end (100 pulses).
        corr, raw = self._meas_node("SYNTH_F_2")
        self._set_dac(0x1112, 0 if is_a0110 else 1)
        corr, raw = self._meas_node("SYNTH_F_2")
        self._pulse_epot(EPOT_PULSES)
        corr, raw = self._meas_node("SYNTH_F_2")
        self.driver.set_abus_node("SYNTH_F_2")

        # 1008:0d85..0f3f: reverse direction and step until crossing target.
        self._set_dac(0x1112, 1 if is_a0110 else 0)
        steps = 0
        corr, raw = self._meas_node("SYNTH_F_2")
        while True:
            prev_corr = corr
            steps += 1
            self._set_dac(0x1111, 1)
            self._set_dac(0x1111, 0)
            self.transport.wait(1.0)
            corr, raw = self._meas_node("SYNTH_F_2")
            if prev_corr <= target and corr > target:
                break
            if prev_corr >= target and corr < target:
                break
            if is_a0110:
                if corr > target:
                    break
            else:
                if corr < target:
                    break
            if steps >= EPOT_PULSES:
                break

        # 1008:0f40: exact step count 32 (0x20) aborts with 0x805!
        if steps == EPOT_FAIL_STEP:
            self._notify(FIX_FRACN_MSG)
            raise MeasurementAborted(f"{FIX_FRACN_MSG} (0x805)")

        # 1008:0f61..0fb4: latch wiper into non-volatile E-pot EEPROM.
        self._set_dac(0x1111, 1)
        self._set_dac(0x1113, 1)
        self._set_dac(0x1113, 0)

        # 1008:0fb5..10da: wipe 100 pulses back, then step (steps - 1) forward.
        self._set_dac(0x1112, 0 if is_a0110 else 1)
        self._pulse_epot(EPOT_PULSES)
        self._set_dac(0x1112, 1 if is_a0110 else 0)
        if steps - 1 > 0:
            self._pulse_epot(steps - 1)

        # 1008:10db..1102: final read returns unrounded raw voltage.
        _, raw = self._meas_node("SYNTH_F_2")
        return raw

    def _setup_action(self, point: PfracnPoint) -> None:
        """``FUN_1008_130e``: configure Frac-N frequency and DACs for enums 5..10."""
        case = point.enum
        if case == 5:  # LOOP_GAIN_MAX
            self._set_fracn_freq_mhz(LOOP_GAIN_FREQ_MHZ)
            self._set_dac(0x1027, 0xFFF)
        elif case == 6:  # LOOP_GAIN_MIN
            self._set_fracn_freq_mhz(LOOP_GAIN_FREQ_MHZ)
            self._set_dac(0x1027, 0)
        elif case in (7, 8):  # VCO_LOCK / VCO_VTUNE
            self._set_fracn_freq_mhz(point.freq_val)
        elif case in (9, 10):  # FM_NONINVERT / FM_INVERT
            self._set_fracn_freq_mhz(FM_FREQ_MHZ)
            self.driver.amplitude_dbm_raw(0.0)
            self._set_dac(0x1066, 5)
            self._set_dac(0x1067, 7)
            self._set_dac(0x101A, 0x80)
            self._set_dac(0x101B, 0x80)
            self._set_dac(0x101C, 0xFFF)
            self._set_dac(0x1110, 0 if case == 9 else 1)

    def _vco_lock(self, current: float = 0.0) -> float:
        """``VCO_LOCK``: up to 40 ``SYST:ERR?`` polls (``1008:03cd``-``0458``)."""
        for _ in range(40):
            reply = self.driver.query_system_error_msg(
                source=_SYST_ERR_SOURCE
            ).upper()
            if "NO ERROR" in reply:
                return 1.0
            if "+508" in reply:
                return 0.0
        return current

    @staticmethod
    def _in_strict_limits(dp: Datapoint, value: float) -> bool:
        """``1008:045a``-``0497``: strict ``ll < value < ul`` retry guard."""
        if dp.ul is not None and value >= dp.ul:
            return False
        if dp.ll is not None and value <= dp.ll:
            return False
        return True

    def run_point(self, point: PfracnPoint) -> DatapointResult:
        """Execute a single ``TSMEASURE`` invocation (``PFRACN.DLL 1008:009b``)."""
        cal_flag = self.driver.retrieve_cal_data_index(165, 20)
        if cal_flag != MIDGEN_CAL_FLAG:
            self._notify(UNSUPPORTED_MODEL_MSG)
            raise MeasurementAborted(f"{UNSUPPORTED_MODEL_MSG} (0x805)")

        if point.enum == 1:  # HOOKUP (1008:0196)
            self._notify(
                "Frac N Board Check. This test does not require any equipment "
                "other then the DUT."
            )
            self.driver.powerup_preset()
            self.driver.reset_full()
            if not self._check_abus_ref():
                self._notify(ABUS_NOT_CAL_MSG)
                self.driver.powerup_preset()
                raise MeasurementAborted(f"{ABUS_NOT_CAL_MSG} (0x805)")
            return DatapointResult(
                datapoint=point.datapoint,
                outcome=Outcome.SKIPPED,
                measured=1.0,
                units=point.datapoint.units,
                note="setup step",
            )

        if point.enum == 4:  # F/2 (1008:0291) — no retry loop, unrounded raw
            raw_v = self._run_f_over_2()
            return self.evaluate(point.datapoint, raw_v)

        if point.enum == 11:  # STORE (1008:02b2)
            self.driver.powerup_preset()
            self.driver.reset_full()
            return DatapointResult(
                datapoint=point.datapoint,
                outcome=Outcome.SKIPPED,
                measured=1.0,
                units=point.datapoint.units,
                note="setup step",
            )

        # Actions 2, 3, 5, 6, 7, 8, 9, 10 (1008:02eb..0529)
        abus_node = f"SYNTH_{point.node}" if point.node_enum != 0 and point.node else "SYNTH_"
        val = 0.0
        raw_v = 0.0
        for _attempt in range(MAX_RETRY_ATTEMPTS):
            self._setup_action(point)
            if point.node_enum != 0:
                corr_v, raw_v = self._meas_node(abus_node)
                val = round_fraction(corr_v, 2)
            elif point.enum == 7:
                val = self._vco_lock(val)
            if self._in_strict_limits(point.datapoint, val):
                break
            if self.on_retry is None:
                break
            ll = point.datapoint.ll if point.datapoint.ll is not None else float("-inf")
            ul = point.datapoint.ul if point.datapoint.ul is not None else float("inf")
            msg = (
                f"Failed Abus measurement for the node {abus_node}. "
                f"Abus reading is {raw_v:.6f}, corrected value is {val:.6f}. "
                f"The reading should be between {ll:.6f} and {ul:.6f}."
            )
            choice = self.on_retry(msg).strip().lower()
            if choice == "abort":
                raise MeasurementAborted(
                    f"operator aborted PFRACN at {point.action} (0x805)"
                )
            if choice == "ignore":
                break

        return self.evaluate(point.datapoint, val)

    def run(self) -> ProcedureResult:
        result = self.result()
        for point in self.points:
            result.results.append(self.run_point(point))
        return result
