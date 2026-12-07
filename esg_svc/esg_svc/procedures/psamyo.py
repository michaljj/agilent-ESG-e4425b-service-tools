"""PSAMYO — Sampler/YO Driver Boards Check (datapack ``psamyo.000``, TEST36).

Exact 1-to-1 port of ``PSAMYO.DLL`` segment 2 (``1008:00a9``-``1008:1edc``)
and its statically linked ``DRV4400B.dll`` token calls.

No external equipment (ETE) is required (``TSETETOUSE`` registers 0 ETEs;
``RT_STRING[7]`` states *"This test does not require any equipment other then
the DUT."*).  All DC voltage checks use the ESG's internal ABUS ADC over
SCPI (``0xd00c`` zero ABUS against ``CPU_ACOM``, ``0xd02b``
``DIAG:BLOC:ABUS:AVER? 1024,20``, and ``0x0618`` ``FNcorrect_abus``).

The ``:POW:ATT 0dB`` (``1010:16ef``) and ``:COUP `` (``1010:181c``) strings
in ``PSAMYO.DLL`` belong to unreachable dead library helpers (zero near or far
callers from ``TSMEASURE``) and are NOT emitted.

Verified ``TSMEASURE`` / ``FUN_1008_100d`` dispatch:

===== ================== ======= ============================================
enum  ACTION             kind    behaviour
===== ================== ======= ============================================
1     HOOKUP             setup   preset(None), preset("CAL"), prompts, PUP,
                                 CPU_P10V_REF in [9.97, 10.03], Reset, seed
                                 sentinels (9999.0)
2..6  rails & AGND       abus    measure NODE via ABUS + corr_abus, round(2)
7..10 VCO_BIAS/TUNE      abus    SetDac(0x1116, 5 or 51), measure NODE
11    SAMPLER_UNLOCK     lock    0xd00d, SetDac(0x1116, 0), 200ms, 30 polls
12,13 SAMPLER_LOCK_*     lock    0xd00d, SetDac(0x1116, 5/51), 200ms, 10 polls
14,15 YO_PRETUNE_*       abus    SetDac(0x1100, 0/4095), measure NODE
16    YO_PLL_IFACE       abus    measure NODE via ABUS + corr_abus, round(2)
17    YO_UNLOCK          lock    0xd00d, SetDac(0x1100, 4095), 200ms, 10 polls
18    MODE_A_YO_LOCK     lock    FREQ/8 MHz, GetDac(0x1100), +/-2 oscillating
                                 DAC search (|SMP_YO_PHSLK| < 3.0 V, max
                                 offset 100, iter <= 1000), 10x(100ms + ERR?)
19    MODE_B_YO_LOCK     lock    prereq (Mode A), duplicate SetFreq+SetDac,
                                 200ms, DIAG:SAMP:IF?, SetDac(0x10ff, 1),
                                 200ms, DIAG:FRACN:FREQ (750e6 + if_freq),
                                 30x(100ms + ERR?)
20    YO_LOOP_GAIN       lock    prereq (Mode A), 0xd00d, SetDac(0x1115, DAC),
                                 10x ERR? (pass on first lacking YO unlock)
21    FM_ATTEN_REF       abus    9 DAC writes, measure YO_FM_DRVR, cache
                                 unrounded corr_v, return round(corr_v, 2)
22    FM_ATTEN           calc    if uncached -> 9999.0; else 9 DAC writes,
                                 measure YO_FM_DRVR,
                                 round(20*log10(|corr_v/ref|) + NOM_DB, 1)
23    STORE              setup   PUP (0x0088), Reset (0x0087), result = 1.0
===== ================== ======= ============================================
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import Callable

from ..datapacks.parser import Datapoint
from ..driver import Driver, parse_c_double
from ..providers.base import MeasurementAborted, MeasurementProvider
from ..solver import c_int16, round_fraction
from ..transport.base import Transport
from .base import DatapointResult, Outcome, Procedure, ProcedureResult

#: ACTION name -> dispatch enum, recovered from ``PSAMYO.DLL`` segment 2.
ACTION_ENUM: dict[str, int] = {
    "HOOKUP": 1,
    "+8VOLTS": 2,
    "+25VOLTS": 3,
    "+4_5VOLTS": 4,
    "-5VOLTS": 5,
    "ANALOG_GND": 6,
    "VCO_BIAS_MIN": 7,
    "VCO_BIAS_MAX": 8,
    "VCO_TUNE_MIN": 9,
    "VCO_TUNE_MAX": 10,
    "SAMPLER_UNLOCK": 11,
    "SAMPLER_LOCK_MIN": 12,
    "SAMPLER_LOCK_MAX": 13,
    "YO_PRETUNE_MIN": 14,
    "YO_PRETUNE_MAX": 15,
    "YO_PLL_IFACE": 16,
    "YO_UNLOCK": 17,
    "MODE_A_YO_LOCK": 18,
    "MODE_B_YO_LOCK": 19,
    "YO_LOOP_GAIN": 20,
    "FM_ATTEN_REF": 21,
    "FM_ATTEN": 22,
    "STORE": 23,
}

#: NODE name -> enum stored in ``DAT_1030_7ab0`` (``PSAMYO.DLL`` ``1008:049c``).
NODE_ENUM: dict[str, int] = {
    "SMP_P8V": 1,
    "SMP_P525V": 2,
    "SMP_P4_5V": 3,
    "SMP_AGND": 4,
    "SMP_VCO_BIAS": 5,
    "SMP_VCO_TUNE": 6,
    "YO_N5V": 7,
    "YO_PRETUNE": 8,
    "YO_PLL_DRVR": 9,
}

#: Exact error text from ``PSAMYO.DLL`` ``1030:0490``.
ABUS_NOT_CAL_MSG = (
    "ABUS is not calibrated properly.  Please run the ABUS Cal before "
    "proceeding with other tests -- the ABUS is used for many of the "
    "verifications. This procedure will abort"
)
UNSUPPORTED_MODEL_MSG = "This test does not support the DUT model!!!"

#: Verified push-site citations inside ``PSAMYO.DLL``.
_AM_WID_SOURCE = "PSAMYO.DLL 1010:40ae"
_LNF_SOURCE = "PSAMYO.DLL 1010:420b"
_DAC_SEL_W_SOURCE = "PSAMYO.DLL 1010:1f45"
_DAC_VAL_W_SOURCE = "PSAMYO.DLL 1010:1f75"
_DAC_SEL_R_SOURCE = "PSAMYO.DLL 1010:212a"
_DAC_VAL_R_SOURCE = "PSAMYO.DLL 1010:215c"
_SYST_ERR_SOURCE = "PSAMYO.DLL 1010:1ff8"
_SAMP_IF_SOURCE = "PSAMYO.DLL 1008:16b6"
_FRACN_FREQ_SOURCE = "PSAMYO.DLL 1008:1753"

#: Verified numeric constants from ``PSAMYO.DLL`` data segment 7 (``1030``).
MIDGEN_CAL_FLAG = 1.0          # 1030:035e (f64)
SENTINEL_UNSET = 9999.0        # 1030:0540 (f32)
CPU_P10V_LO = 9.97             # 1030:06fb (f64)
CPU_P10V_HI = 10.03            # 1030:06f3 (f64)
YO_PRESCALE = 8.0              # 1030:07bb (f32)
MODE_A_PHSLK_LIMIT = 3.0       # 1030:07cc (f32)
MODE_B_BASE_HZ = 750_000_000.0 # 1030:0831 (f32)
FM_ATTEN_DB_MULT = 20.0        # 1030:0874 (f32)
MAX_RETRY_ATTEMPTS = 11        # 1008:042b (`cmp ax, 0xa; jle` -> di = 0..10)


class Kind(str, Enum):
    """How a datapoint's value is obtained."""

    ABUS = "abus"
    LOCK = "lock"
    CALC = "calc"
    SETUP = "setup"


#: Dispatch enum -> kind.
ENUM_KIND: dict[int, Kind] = {
    1: Kind.SETUP,
    2: Kind.ABUS,
    3: Kind.ABUS,
    4: Kind.ABUS,
    5: Kind.ABUS,
    6: Kind.ABUS,
    7: Kind.ABUS,
    8: Kind.ABUS,
    9: Kind.ABUS,
    10: Kind.ABUS,
    11: Kind.LOCK,
    12: Kind.LOCK,
    13: Kind.LOCK,
    14: Kind.ABUS,
    15: Kind.ABUS,
    16: Kind.ABUS,
    17: Kind.LOCK,
    18: Kind.LOCK,
    19: Kind.LOCK,
    20: Kind.LOCK,
    21: Kind.ABUS,
    22: Kind.CALC,
    23: Kind.SETUP,
}

INSTRUCTIONS: dict[Kind, str] = {
    Kind.ABUS: "Measured automatically via the DUT's internal ABUS ADC.",
    Kind.LOCK: "Checked automatically via SYST:ERR? lock polling.",
    Kind.CALC: "Measured via internal ABUS YO_FM_DRVR and computed relative to FM_ATTEN_REF.",
    Kind.SETUP: "Setup / reset step executed automatically on the DUT.",
}


@dataclass
class PsamyoPoint:
    """One datapoint with its recovered dispatch information."""

    datapoint: Datapoint
    action: str
    enum: int
    kind: Kind
    node: str | None
    node_enum: int
    attenl: float
    attenh: float
    nom_db: float
    freq: float
    dac: float

    @property
    def instruction(self) -> str:
        return INSTRUCTIONS[self.kind]


class Psamyo(Procedure):
    """Sampler/YO Driver Boards Check (1-to-1 port of ``PSAMYO.DLL``)."""

    name = "PSAMYO"
    title = "Sampler/YO Driver Boards Check"
    datapack_name = "psamyo.000"
    #: ``PSAMYO.DLL`` ``TSETETOUSE`` registers 0 ETEs; no external equipment needed.
    required_ete: tuple[str, ...] = ()

    NO_ERROR = "NO ERROR"
    SAMPLER_UNLOCKED = "SAMPLER LOOP UNLOCKED"
    YO_UNLOCKED = "YO LOOP UNLOCKED"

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
        #: because ``PSAMYO.DLL`` reads exclusively from the DUT's internal ABUS.
        self.provider = provider
        self.on_prompt = on_prompt
        #: Callback for ``MB_ABORTRETRYIGNORE`` (``1008:1c2b``): returns
        #: ``'abort'``, ``'retry'``, or ``'ignore'``.  Defaults to ``'ignore'``
        #: in non-interactive runs so out-of-limit rows record FAIL once.
        self.on_retry = on_retry
        self.fm_atten_ref: float = SENTINEL_UNSET      # DAT_1030_7aba
        self.last_mode_a_freq: float = SENTINEL_UNSET  # DAT_1030_7ab2
        self.last_mode_a_dac: int = 0                  # DAT_1030_7ac2
        self.points = self._build_points()

    # -- datapack interpretation ---------------------------------------------

    def _build_points(self) -> list[PsamyoPoint]:
        points: list[PsamyoPoint] = []
        cols = self.block.columns
        for dp in self.block.datapoints:
            action = dp.name
            if action not in ACTION_ENUM:
                raise ValueError(
                    f"psamyo.000 datapoint {dp.index} has ACTION {action!r}, "
                    f"which is not in the recovered dispatch table"
                )
            enum = ACTION_ENUM[action]
            raw_node = dp.arg(cols, "NODE")
            node = None if raw_node in (None, "0") else raw_node
            node_enum = NODE_ENUM.get(node.upper(), 0) if node else 0
            points.append(
                PsamyoPoint(
                    datapoint=dp,
                    action=action,
                    enum=enum,
                    kind=ENUM_KIND[enum],
                    node=node,
                    node_enum=node_enum,
                    attenl=dp.arg_float(cols, "ATTENL") or 0.0,
                    attenh=dp.arg_float(cols, "ATTENH") or 0.0,
                    nom_db=dp.arg_float(cols, "NOM_DB") or 0.0,
                    freq=dp.arg_float(cols, "FREQ") or 0.0,
                    dac=dp.arg_float(cols, "DAC") or 0.0,
                )
            )
        return points

    # -- internal helpers matching PSAMYO.DLL --------------------------------

    def setup(self) -> None:
        """Reset cached state.  ``PSAMYO.DLL`` emits no pre-HOOKUP preamble."""
        self.fm_atten_ref = SENTINEL_UNSET
        self.last_mode_a_freq = SENTINEL_UNSET
        self.last_mode_a_dac = 0

    def _notify(self, message: str) -> None:
        if self.on_prompt is not None:
            self.on_prompt(message)

    def _ask_retry(self, point: PsamyoPoint, value: float, ui_code: int) -> str:
        if self.on_retry is None:
            return "ignore"
        msg = (
            f"PSAMYO {point.action} (code {ui_code}) measured {value} outside "
            f"strict limits ({point.datapoint.ll}, {point.datapoint.ul})."
        )
        return self.on_retry(msg).strip().lower()

    def _set_dac(self, dac_enum: int, value: int) -> None:
        self.driver.set_dac_enum(
            dac_enum,
            value,
            sel_source=_DAC_SEL_W_SOURCE,
            val_source=_DAC_VAL_W_SOURCE,
        )

    def _get_dac(self, dac_enum: int) -> float:
        return self.driver.get_dac_enum(
            dac_enum,
            sel_source=_DAC_SEL_R_SOURCE,
            val_source=_DAC_VAL_R_SOURCE,
        )

    def _get_err(self) -> str:
        return self.driver.query_system_error_msg(source=_SYST_ERR_SOURCE).upper()

    def _check_abus_ref(self) -> bool:
        """``FUN_1008_0c89``: verify ``CPU_P10V_REF`` is in ``[9.97, 10.03]`` V."""
        self.driver.modsys_off_for_abus()
        self.driver.zero_abus()
        raw = self.driver.meas_abus("1024, 20, CPU_P10V_REF")
        corr = self.driver.corr_abus("CPU_P10V_REF", raw)
        return CPU_P10V_LO <= corr <= CPU_P10V_HI

    def _meas_node(self, node: str) -> tuple[float, float]:
        """``FUN_1008_0e68``: return ``(corrected_v, raw_v)`` for ABUS ``node``."""
        self.driver.modsys_off_for_abus()
        self.driver.zero_abus()
        raw = self.driver.meas_abus(f"1024, 20, {node}")
        corr = self.driver.corr_abus(node, raw, 0)
        return corr, raw

    def _restore_mode_a_prereq(self) -> bool:
        """``FUN_1008_1a41``: restore last locked Mode A frequency & pretune DAC."""
        if self.last_mode_a_freq == SENTINEL_UNSET:
            return False
        self.driver.frequency(self.last_mode_a_freq / YO_PRESCALE, "MHZ")
        self._set_dac(0x1100, self.last_mode_a_dac)
        return True

    def _setup_and_meas_fm_atten(self, point: PsamyoPoint) -> tuple[float, float]:
        """``FUN_1008_1adf``: write 9 FM-path DACs and measure ``YO_FM_DRVR``."""
        self._set_dac(0x1066, 5)
        self._set_dac(0x1067, 7)
        self._set_dac(0x101A, 0x80)
        self._set_dac(0x101B, 0x80)
        self._set_dac(0x101C, 0xFFF)
        self._set_dac(0x1114, 0)
        self._set_dac(0x110C, 0)
        self._set_dac(0x1117, c_int16(point.attenl))
        self._set_dac(0x1118, c_int16(point.attenh))
        return self._meas_node("YO_FM_DRVR")

    def _poll(self, polls: int, unlock_token: str, initial: float) -> float:
        result = initial
        for _ in range(polls):
            reply = self._get_err()
            if self.NO_ERROR in reply:
                return result
            if unlock_token in reply:
                result = 0.0 if initial == 1.0 else 1.0
        return result

    def _dispatch_action(self, point: PsamyoPoint) -> tuple[float, bool, int]:
        """Exact port of ``FUN_1008_100d`` -> ``(result, prereq_ok, ui_code)``."""
        case = point.enum
        prereq_ok = True
        ui_code = 0
        val = 0.0

        if case in (2, 3, 4, 5, 6, 16):
            return val, prereq_ok, ui_code

        if case in (7, 8, 9, 10):
            ui_code = 10
            self._set_dac(0x1116, 5 if case in (7, 9) else 51)
            return val, prereq_ok, ui_code

        if case == 11:  # SAMPLER_UNLOCK (1008:10a7)
            ui_code = 15
            self.driver.clear_errors()
            self._set_dac(0x1116, 0)
            self.transport.wait(0.2)
            val = self._poll(30, self.SAMPLER_UNLOCKED, 0.0)
            return val, prereq_ok, ui_code

        if case in (12, 13):  # SAMPLER_LOCK_MIN / MAX (1008:117e)
            ui_code = 20
            self.driver.clear_errors()
            self._set_dac(0x1116, 5 if case == 12 else 51)
            self.transport.wait(0.2)
            val = self._poll(10, self.SAMPLER_UNLOCKED, 1.0)
            return val, prereq_ok, ui_code

        if case in (14, 15):  # YO_PRETUNE_MIN / MAX
            ui_code = 30
            self._set_dac(0x1100, 0 if case == 14 else 4095)
            return val, prereq_ok, ui_code

        if case == 17:  # YO_UNLOCK (1008:12c5)
            ui_code = 25
            self.driver.clear_errors()
            self._set_dac(0x1100, 4095)
            self.transport.wait(0.2)
            val = self._poll(10, self.YO_UNLOCKED, 0.0)
            return val, prereq_ok, ui_code

        if case == 18:  # MODE_A_YO_LOCK (1008:1395)
            ui_code = 40
            self.driver.frequency(point.freq / YO_PRESCALE, "MHZ")
            init_dac = c_int16(self._get_dac(0x1100))
            cur_dac = init_dac
            val = 0.0
            offset = 0
            iterations = 0
            while iterations <= 1000:
                iterations += 1
                corr_v, _ = self._meas_node("SMP_YO_PHSLK")
                if math.fabs(corr_v) < MODE_A_PHSLK_LIMIT:
                    val = 1.0
                if val == 1.0 or offset == 100:
                    break
                if cur_dac >= init_dac:
                    offset += 2
                    cur_dac = c_int16(init_dac - offset)
                else:
                    cur_dac = c_int16(init_dac + offset)
                self._set_dac(0x1100, cur_dac)
            if iterations >= 1000:
                self._notify("MODE_A_YO_LOCK exceeded 1000 iterations.")
                raise MeasurementAborted("MODE_A_YO_LOCK exceeded 1000 iterations (0x805)")
            if val != 0.0:
                unlock_cnt = 0
                di = 0
                while di < 10:
                    self.transport.wait(0.1)
                    reply = self._get_err()
                    if self.NO_ERROR in reply or val == 0.0:
                        break
                    if self.YO_UNLOCKED in reply:
                        unlock_cnt += 1
                        if unlock_cnt == 2:
                            val = 0.0
                    di += 1
                if di >= 10:
                    val = 0.0
            if val == 1.0:
                self.last_mode_a_freq = point.freq
                self.last_mode_a_dac = cur_dac
            return val, prereq_ok, ui_code

        if case == 19:  # MODE_B_YO_LOCK (1008:1628)
            ui_code = 35
            prereq_ok = self._restore_mode_a_prereq()
            if not prereq_ok:
                return 0.0, False, 65
            # Original calls SetFreq + SetDac a second time right after 1008:1a41.
            self.driver.frequency(self.last_mode_a_freq / YO_PRESCALE, "MHZ")
            self._set_dac(0x1100, self.last_mode_a_dac)
            self.transport.wait(0.2)
            if_raw = self.driver.msg_query("DIAG:SAMP:IF?", source=_SAMP_IF_SOURCE)
            if_freq = parse_c_double(if_raw)
            self._set_dac(0x10FF, 1)
            self.transport.wait(0.2)
            fracn_hz = MODE_B_BASE_HZ + if_freq
            self.driver.msg_output(
                f"DIAG:FRACN:FREQ {fracn_hz:.6f}", source=_FRACN_FREQ_SOURCE
            )
            val = 1.0
            unlock_cnt = 0
            for _ in range(30):
                self.transport.wait(0.1)
                reply = self._get_err()
                if self.NO_ERROR in reply or val == 0.0:
                    break
                if self.YO_UNLOCKED in reply:
                    unlock_cnt += 1
                    if unlock_cnt == 2:
                        val = 0.0
            return val, True, ui_code

        if case == 20:  # YO_LOOP_GAIN (1008:1848)
            ui_code = 45
            prereq_ok = self._restore_mode_a_prereq()
            if not prereq_ok:
                return 0.0, False, 65
            self.driver.clear_errors()
            self._set_dac(0x1115, c_int16(point.dac))
            for _ in range(10):
                if self.YO_UNLOCKED not in self._get_err():
                    return 1.0, True, ui_code
                val = 0.0
            return val, True, ui_code

        if case == 21:  # FM_ATTEN_REF (1008:1925)
            ui_code = 50
            corr_v, _ = self._setup_and_meas_fm_atten(point)
            self.fm_atten_ref = corr_v  # unrounded cached in DAT_1030_7aba
            return round_fraction(corr_v, 2), True, ui_code

        if case == 22:  # FM_ATTEN (1008:1974)
            if self.fm_atten_ref == SENTINEL_UNSET:
                return SENTINEL_UNSET, True, 55
            ui_code = 60
            corr_v, _ = self._setup_and_meas_fm_atten(point)
            ratio = math.fabs(corr_v / self.fm_atten_ref)
            db = math.log10(ratio) * FM_ATTEN_DB_MULT + point.nom_db
            return round_fraction(db, 1), True, ui_code

        raise ValueError(f"PSAMYO: unexpected ACTION enum {case}")

    @staticmethod
    def _in_strict_limits(dp: Datapoint, value: float) -> bool:
        """``1008:03dd``-``0412``: strict ``ll < value < ul`` retry guard."""
        if dp.ul is not None and value >= dp.ul:
            return False
        if dp.ll is not None and value <= dp.ll:
            return False
        return True

    # -- run ------------------------------------------------------------------

    def run_point(self, point: PsamyoPoint) -> DatapointResult:
        """Execute a single ``TSMEASURE`` invocation (``PSAMYO.DLL 1008:00a9``)."""
        cal_flag = self.driver.retrieve_cal_data_index(165, 20)
        if cal_flag != MIDGEN_CAL_FLAG:
            self._notify(UNSUPPORTED_MODEL_MSG)
            raise MeasurementAborted(f"{UNSUPPORTED_MODEL_MSG} (0x805)")
        self.driver.clear_errors()

        if point.enum == 1:  # HOOKUP (1008:01c0)
            self.driver.preset_dut(
                None, am_wid_source=_AM_WID_SOURCE, lnf_source=_LNF_SOURCE
            )
            self.driver.preset_dut(
                "CAL", am_wid_source=_AM_WID_SOURCE, lnf_source=_LNF_SOURCE
            )
            self._notify(
                "Sampler/YO Driver Boards Check. This test does not require "
                "any equipment other then the DUT."
            )
            self.driver.powerup_preset()
            if not self._check_abus_ref():
                self._notify(ABUS_NOT_CAL_MSG)
                self.driver.powerup_preset()
                raise MeasurementAborted(f"{ABUS_NOT_CAL_MSG} (0x805)")
            self.driver.reset_full()
            self.fm_atten_ref = SENTINEL_UNSET
            self.last_mode_a_freq = SENTINEL_UNSET
            self.last_mode_a_dac = 0
            return DatapointResult(
                datapoint=point.datapoint,
                outcome=Outcome.SKIPPED,
                measured=1.0,
                units=point.datapoint.units,
                note="setup step",
            )

        if point.enum == 23:  # STORE (1008:02fe)
            self.driver.powerup_preset()
            self.driver.reset_full()
            return DatapointResult(
                datapoint=point.datapoint,
                outcome=Outcome.SKIPPED,
                measured=1.0,
                units=point.datapoint.units,
                note="setup step",
            )

        # Actions 2..22 (1008:0346..0460)
        self.driver.preset_dut(
            None, am_wid_source=_AM_WID_SOURCE, lnf_source=_LNF_SOURCE
        )
        val = 0.0
        for _attempt in range(MAX_RETRY_ATTEMPTS):
            val, prereq_ok, ui_code = self._dispatch_action(point)
            if point.node_enum != 0 and prereq_ok and point.node is not None:
                corr_v, _ = self._meas_node(point.node)
                val = round_fraction(corr_v, 2)
            if self._in_strict_limits(point.datapoint, val):
                break
            choice = self._ask_retry(point, val, ui_code)
            if choice == "abort":
                raise MeasurementAborted(
                    f"operator aborted PSAMYO at {point.action} (0x805)"
                )
            if choice == "ignore":
                break

        return self.evaluate(point.datapoint, val)

    def run(self) -> ProcedureResult:
        result = self.result()
        for point in self.points:
            result.results.append(self.run_point(point))
        return result
