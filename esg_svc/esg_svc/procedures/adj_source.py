"""Source and pretune adjustments (t12).

Six adjustments that calibrate the synthesiser, the pretune path, the VCO bias
and the internal modulation source:

===== ========== ==========================================================
key   datapack   title
===== ========== ==========================================================
AABUSCAL  aabuscal.000  ABUS CAL.
APRETUNE  apretune.000  YD - Pretune Calibration
AVCOBIAS  avcobias.000  SD - VCO Bias Adjustment
AINTSRC   aintsrc.000   MB Internal Source Cal.
AKVFRQ    akvfrq.000    SD Kv vs Frequency Cal
ATBASE    atbase.000    Time Base DAC Cal
===== ========== ==========================================================

Dispatch tables
---------------

Each table below was recovered with ``tools/dispatch.py`` from the string
compare ladder in the DLL.  The ladder is a sequence of

.. code-block:: asm

    PUSH DS
    PUSH <string offset>
    LES  BX, [BP+6]
    MOV  AX, [BX+<datapack row>]
    SHL  AX, 2
    ADD  BX, AX
    PUSH [BX+2]
    PUSH [BX]
    CALL FAR <string compare>
    OR   AX, AX
    JNZ  <next>
    MOV  word [<dispatch var>], <enum>
    JMP  <done>

so the enum is stored only when the compare matches.  The ``DISPATCH_SOURCE``
of each class names the code offset of the ladder and the dispatch variable.

What is and is not recovered
----------------------------

``APRETUNE`` is ported 1-to-1 from ``APRETUNE.DLL`` (including its HP 53131A/
53132A counter setup via :mod:`esg_svc.counter_driver`, internal ABUS ADC
reads, 2-stage secant/bracket DAC solver :func:`esg_svc.solver.solve_dac`,
non-volatile calibration record ``190`` read-modify-write, and post-store
power-up preset).  Its ``:POW:ATT 0dB`` and ``:COUP `` strings belong to
unreachable dead library helpers and are NOT emitted.

For the remaining five DLLs (``AABUSCAL``, ``AVCOBIAS``, ``AINTSRC``,
``AKVFRQ``, ``ATBASE``), the existing stubs emit ``:POW:ATT 0dB`` and
``:COUP <token>`` (plus LFO commands in ``AINTSRC``); ``AKVFRQ``'s formula is
recovered (see :class:`Akvfrq`), while the other four skip unrecovered DAC
rows with an explicit reason rather than guessing.
"""

from __future__ import annotations

import sys
from typing import Callable

from ..counter_driver import CounterDriver
from ..providers.base import (
    MeasurementAborted,
    MeasurementProvider,
    MeasurementRequest,
    MeasurementUnavailable,
)
from ..solver import c_int16, round_fraction, solve_dac
from ..transport.base import Transport
from .adjust import Adjustment, AdjustPoint, Kind
from .base import DatapointResult, Outcome, ProcedureResult

# ---------------------------------------------------------------------------
# AABUSCAL
# ---------------------------------------------------------------------------


class Aabuscal(Adjustment):
    """ABUS CAL. — calibrate the ABUS ADC gain.

    Dispatch ladder: ``AABUSCAL.DLL`` segment 3, code ``0x04e0``-``0x0590``,
    dispatch variable ``0x3bb8``.  Enums: ``ABUS_ADC_CAL_HKUP``=1,
    ``ABUS_CAL``=2, ``STORE``=3.

    The DLL's own strings for this adjustment are ``ABUS GAIN CAL``,
    ``DC VOLTS``, ``CPU_P10V_REF``, ``AUTO`` and ``CAL``.  ``ABUS_CAL`` carries
    the number of averages (16384) as its first argument, which is the
    ``Num_avgs`` column of the datapack.
    """

    name = "AABUSCAL"
    title = "ABUS CAL."
    datapack_name = "aabuscal.000"
    required_ete = ("DIGITAL VOLT METER",)
    DISPATCH_SOURCE = "AABUSCAL.DLL 0003:04e0 (var 0x3bb8)"

    ACTION_ENUM = {
        "ABUS_ADC_CAL_HKUP": 1,
        "ABUS_CAL": 2,
        "STORE": 3,
    }
    ENUM_KIND = {
        1: Kind.SETUP,
        2: Kind.DVM,
        3: Kind.SETUP,
    }


# ---------------------------------------------------------------------------
# APRETUNE
# ---------------------------------------------------------------------------


class Apretune(Adjustment):
    """YD - Pretune Calibration — exact 1-to-1 port of ``APRETUNE.DLL``.

    Calibrates the YIG Oscillator (YO) linear pretune curve:

    * ``YO_OFFSET`` (intercept in pretune DAC counts extrapolated to 0 MHz,
      stored at index 0 of NV calibration record ``190`` / ``0xbe``, rounded
      with Borland ``round_fraction(..., 0)``);
    * ``YO_GAIN`` (slope scaled by ``2.44140625 = 2500 / 1024``, stored at
      index 1 of NV calibration record ``190``, rounded with Borland
      ``round_fraction(..., 6)``).

    Elements ``2..9`` of record ``190`` are preserved via read-modify-write
    (``SERV:PRODUCTION:CAL? 190,0..9`` -> ``SERV:PRODUCTION:CAL:BEGIN;`` ->
    10× ``SERV:PRODUCTION:CAL 190,<i>,<val:.6f>;`` ->
    ``SERV:PRODUCTION:CAL:END;`` -> ``SERV:PRODUCTION:CAL:STORE 190;``).
    Per ``APRETUNE.DLL`` ``1008:061b``-``1008:06c8``, record ``190`` is stored
    **before** checking ``OFFSET_LIMITS`` / ``GAIN_LIMITS`` (subject only to
    ``DRV4400B.dll``'s ``[-250.0, 250.0]`` descriptor check at ``1020:12f2``).

    Requires **only** a Universal Counter (HP 53131A/53132A, ETE type 500,
    ``APRETUNE.DLL 1010:7634``): RF OUT -> Channel 3, 10 MHz OUT -> Ref In.
    Phase-lock error voltage is read from the DUT's internal ABUS node
    ``SMP_YO_PHSLK``, not an external DVM.

    The ``:POW:ATT 0dB`` (``1010:15ff``) and ``:COUP `` (``1010:1728``) strings
    in ``APRETUNE.DLL`` belong to unreachable dead library helpers and are NOT
    emitted.

    Dispatch ladder: ``APRETUNE.DLL`` segment 2, code ``0x098e``-``0x0b1f``,
    dispatch variable ``0x6dfc``.  Enums: ``HOOKUP``=1, ``PRETUNE_CAL``=2,
    ``YO_GAIN``=3, ``YO_OFFSET``=4, ``ERROR_VOLTS``=5, ``PLL_LOCK``=6,
    ``STORE``=7.
    """

    name = "APRETUNE"
    title = "YD - Pretune Calibration"
    datapack_name = "apretune.000"
    #: ``TSETEREQUIRED`` count = 1, ETE type 500 (``1010:7634``): counter only.
    required_ete = ("UNIVERSAL COUNTER",)
    DISPATCH_SOURCE = "APRETUNE.DLL 0002:098e (var 0x6dfc)"

    #: Two YO calibration frequencies (MHz), ``APRETUNE.DLL`` ``1028:11fc`` / ``1204``.
    FREQ_POINTS = (4502.0, 7500.0)
    #: Prescaler divider applied before programming DUT frequency (``1028:1319``).
    PRESCALE = 8.0
    #: Slope scale ``2500/1024`` in the gain formula (``1028:1325``).
    GAIN_SCALE = 2.44140625
    #: Sentinel ``HOOKUP`` stores in offset/gain slots (``1028:12c9``).
    UNCOMPUTED = 9999.99
    #: Coarse counter tolerance in MHz (``1028:1296``).
    FREQ_TOL_MHZ = 0.001
    #: Fine ABUS ``SMP_YO_PHSLK`` tolerance in V (``1028:131d``).
    ERR_VOLT_TOL_V = 0.1
    #: NV calibration record id (``0xbe``) and element count (``0x0a``).
    CAL_RECORD_ID = 190
    CAL_RECORD_LEN = 10
    #: Pass/fail check bounds inside ``PRETUNE_CAL`` (``1028:1329``-``133d``).
    OFFSET_LIMITS = (-100.0, 100.0)
    GAIN_LIMITS = (-1.05, 1.05)

    #: Verified push-site citations inside ``APRETUNE.DLL``.
    _AM_WID_SOURCE = "APRETUNE.DLL 1010:3eeb"
    _LNF_SOURCE = "APRETUNE.DLL 1010:4048"
    _ABUS_HOOKUP_SOURCE = "APRETUNE.DLL 1008:039b"
    _ABUS_ERRV_SOURCE = "APRETUNE.DLL 1008:07cd"
    _DAC_SEL_W_SOURCE = "APRETUNE.DLL 1010:1dee"
    _DAC_VAL_W_SOURCE = "APRETUNE.DLL 1010:1e1e"
    _DAC_SEL_R_SOURCE = "APRETUNE.DLL 1010:1fbc"
    _DAC_VAL_R_SOURCE = "APRETUNE.DLL 1010:1fee"
    _SYST_ERR_SOURCE = "APRETUNE.DLL 1010:1e93"

    def __init__(
        self,
        datapack,
        transport: Transport,
        provider: MeasurementProvider | None = None,
        *,
        counter_transport: Transport | None = None,
        on_prompt: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(datapack, transport, provider)
        self.counter_transport = counter_transport
        self.counter = (
            CounterDriver(counter_transport) if counter_transport is not None else None
        )
        self.on_prompt = on_prompt
        self.offset: float = self.UNCOMPUTED   # DAT_1028_6e32
        self.gain: float = self.UNCOMPUTED     # DAT_1028_6e2a
        self.last_freq: float = sys.float_info.max  # DAT_1028_6e3a (DBL_MAX)

    def setup(self) -> None:
        """Initialise cached slots.  ``APRETUNE.DLL`` emits no pre-HOOKUP preamble."""
        self.offset = self.UNCOMPUTED
        self.gain = self.UNCOMPUTED
        self.last_freq = sys.float_info.max

    def _notify(self, message: str) -> None:
        if self.on_prompt is not None:
            self.on_prompt(message)

    def _hookup(self) -> None:
        """Case 1 (``HOOKUP``), ``APRETUNE.DLL`` ``1008:019d``-``1008:03bf``."""
        self._notify(
            "This adjustment uses the internal ABUS to determine the correct "
            "YO Offset and YO Gain calibration constants that minimize the YO "
            "phase lock error voltage. The adjustment is performed at both low "
            "and high YO frequencies to obtain the offset and gain values. A "
            "frequency counter is used to ensure the YO is locking to the "
            "correct sampler comb tooth."
        )
        self._notify(
            "Connect the DUT RF OUT to the Frequency Counter Channel 3 input "
            "using a standard RF cable with 'N' type connectors. "
            "Connect the DUT 10 MHz OUT to the Frequency Counter Ref In using "
            "a standard BNC cable."
        )
        self.offset = self.UNCOMPUTED
        self.gain = self.UNCOMPUTED
        self.last_freq = sys.float_info.max

        self.driver.powerup_preset()
        if self.counter is not None:
            self.counter.reset()
            self.counter.set_channel(3)
            self.counter.configure_spec("GATE TIME,.1,SEC")
        self.driver.reset_full()
        self.driver.preset_dut(
            "CAL",
            am_wid_source=self._AM_WID_SOURCE,
            lnf_source=self._LNF_SOURCE,
        )
        self.driver.amplitude_dbm_raw(0.0)
        self.driver.clear_errors()
        self.driver.zero_abus()
        # 1008:0378: reads CPU_P10V_REF and discards the value (no 9.97..10.03 check).
        self.driver.meas_abus("1024, 20, CPU_P10V_REF")
        self.driver.msg_output(
            "DIAG:BLOC:ABUS SMP_YO_PHSLK", source=self._ABUS_HOOKUP_SOURCE
        )

    def _read_counter_hz(
        self, point: AdjustPoint, yo_freq_mhz: float, dac: int
    ) -> float:
        """Read counter frequency in Hz (``DRV53131`` or provider fallback)."""
        if self.counter is not None:
            return self.counter.read_frequency_hz()
        if self.provider is None:
            raise MeasurementUnavailable(
                "APRETUNE needs counter_transport or a measurement provider "
                "for HP 53131A counter readings"
            )
        req = MeasurementRequest(
            procedure=self.name,
            datapoint=point.datapoint,
            setup={
                "ACTION": point.action,
                "YO_FREQ_MHZ": f"{yo_freq_mhz:g}",
                "TARGET_MHZ": f"{yo_freq_mhz / self.PRESCALE:g}",
                "PRETUNE_DAC": str(dac),
            },
            instruction=(
                f"Read counter frequency in Hz on Channel 3 "
                f"(YO={yo_freq_mhz:g} MHz, target={yo_freq_mhz / self.PRESCALE:g} MHz, "
                f"MG_YO: PRETUNE_DAC={dac})."
            ),
            units="Hz",
        )
        return self.provider.measure(req)

    def _pretune_cal(self, point: AdjustPoint) -> float:
        """Case 2 (``PRETUNE_CAL``), ``APRETUNE.DLL`` ``1008:03c2``-``1008:0752``."""
        cal_arr = self.driver.retrieve_cal_data(
            self.CAL_RECORD_ID, self.CAL_RECORD_LEN
        )
        codes = [0.0, 0.0]
        slope = 0.0      # [bp - 0x24], intentionally persists across loop (original DLL)
        meas_freq = 0.0  # [bp - 0x2c], original DLL never resets between di=0 and di=1!

        for idx, yo_freq in enumerate(self.FREQ_POINTS):
            target_mhz = yo_freq / self.PRESCALE
            self.driver.frequency(target_mhz, "MHZ")
            dac = c_int16(
                self.driver.get_dac_enum(
                    0x1100,
                    sel_source=self._DAC_SEL_R_SOURCE,
                    val_source=self._DAC_VAL_R_SOURCE,
                )
            )
            meas_err_v = 0.0  # [bp - 0x1c], reset each iteration at 1008:0450

            def _measure_coarse_mhz(d: int, _yf: float = yo_freq) -> float:
                self.driver.set_dac_enum(
                    0x1100,
                    d,
                    sel_source=self._DAC_SEL_W_SOURCE,
                    val_source=self._DAC_VAL_W_SOURCE,
                )
                self.transport.wait(0.05)
                hz = self._read_counter_hz(point, _yf, d)
                return hz / 1_000_000.0  # APRETUNE.DLL 1018:29e6 (1028:5d50)

            def _measure_fine_v(d: int) -> float:
                self.driver.set_dac_enum(
                    0x1100,
                    d,
                    sel_source=self._DAC_SEL_W_SOURCE,
                    val_source=self._DAC_VAL_W_SOURCE,
                )
                self.transport.wait(0.05)
                # APRETUNE.DLL 1018:2a24 pushes ' ' (1028:5d54) -> 1024, 20, current node
                return self.driver.meas_abus(" ")

            dac, slope, meas_freq, _, _ = solve_dac(
                0x10E4,
                target_mhz,
                dac,
                slope,
                self.FREQ_TOL_MHZ,
                meas_freq,
                _measure_coarse_mhz,
            )
            dac, slope, meas_err_v, _, _ = solve_dac(
                0x10E5,
                0.0,
                dac,
                slope,
                self.ERR_VOLT_TOL_V,
                meas_err_v,
                _measure_fine_v,
            )
            codes[idx] = float(c_int16(dac))

        f0, f1 = self.FREQ_POINTS
        c0, c1 = codes
        cal_arr[0] = round_fraction((c0 * f1 - c1 * f0) / (f1 - f0), 0)
        cal_arr[1] = round_fraction(
            ((c1 - c0) * self.GAIN_SCALE) / (f1 - f0), 6
        )
        self.offset = cal_arr[0]
        self.gain = cal_arr[1]

        # 1008:061b: stores record 190 BEFORE checking OFFSET_LIMITS / GAIN_LIMITS.
        self.driver.store_cal_data(self.CAL_RECORD_ID, cal_arr)

        lo_o, hi_o = self.OFFSET_LIMITS
        lo_g, hi_g = self.GAIN_LIMITS
        flag = 1.0
        if cal_arr[0] < lo_o or cal_arr[0] > hi_o:
            flag = 0.0
        if cal_arr[1] < lo_g or cal_arr[1] > hi_g:
            flag = 0.0

        # 1008:06c9..0752: clear errors, reboot via PUP, reset, preset, dummy ABUS read.
        self.driver.clear_errors()
        self.driver.powerup_preset()
        self.driver.reset_full()
        self.driver.preset_dut(
            "CAL",
            am_wid_source=self._AM_WID_SOURCE,
            lnf_source=self._LNF_SOURCE,
        )
        self.driver.meas_abus("1024, 20, CPU_P10V_REF")
        return flag

    def _tune_if_needed(self, yo_freq: float) -> None:
        if self.last_freq != yo_freq:
            self.driver.frequency(yo_freq / self.PRESCALE, "MHZ")
            self.last_freq = yo_freq
            self.transport.wait(0.1)

    def _error_volts(self, point: AdjustPoint) -> float:
        """Case 5 (``ERROR_VOLTS``, ``1008:076b``; unused by ``apretune.000``)."""
        yo_freq = point.datapoint.arg_float(self.block.columns, "YO_FREQ") or 0.0
        self._tune_if_needed(yo_freq)
        self.driver.msg_output(
            "DIAG:BLOC:ABUS SMP_YO_PHSLK", source=self._ABUS_ERRV_SOURCE
        )
        val = self.driver.meas_abus(" ")
        return round_fraction(val, 4)

    def _pll_lock(self, point: AdjustPoint) -> float:
        """Case 6 (``PLL_LOCK``, ``1008:082c``; unused by ``apretune.000``)."""
        yo_freq = point.datapoint.arg_float(self.block.columns, "YO_FREQ") or 0.0
        self._tune_if_needed(yo_freq)
        locked = 1.0
        for _ in range(30):
            reply = self.driver.query_system_error_msg(
                source=self._SYST_ERR_SOURCE
            ).upper()
            if "NO ERROR" in reply:
                break
            if "YO LOOP UNLOCKED" in reply:
                locked = 0.0
        return locked

    def _measure(self, point: AdjustPoint) -> float | None:
        if point.enum == 2:
            return self._pretune_cal(point)
        if point.enum == 3:
            return self.gain
        if point.enum == 4:
            return self.offset
        if point.enum == 5:
            return self._error_volts(point)
        if point.enum == 6:
            return self._pll_lock(point)
        return super()._measure(point)

    def run(self) -> ProcedureResult:
        result = self.result()
        for point in self.points:
            if point.enum == 1:  # HOOKUP
                self._hookup()
                result.results.append(
                    DatapointResult(
                        datapoint=point.datapoint,
                        outcome=Outcome.SKIPPED,
                        units=point.datapoint.units,
                        note="setup step",
                    )
                )
                continue
            if point.enum == 7:  # STORE — empty no-op at APRETUNE.DLL 1008:091c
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

    ACTION_ENUM = {
        "HOOKUP": 1,
        "PRETUNE_CAL": 2,
        "YO_GAIN": 3,
        "YO_OFFSET": 4,
        "ERROR_VOLTS": 5,
        "PLL_LOCK": 6,
        "STORE": 7,
    }
    ENUM_KIND = {
        1: Kind.SETUP,
        2: Kind.DAC,
        3: Kind.DAC,
        4: Kind.DAC,
        5: Kind.DVM,
        6: Kind.FLAG,
        7: Kind.SETUP,
    }


# ---------------------------------------------------------------------------
# AVCOBIAS
# ---------------------------------------------------------------------------


class Avcobias(Adjustment):
    """SD - VCO Bias Adjustment — set the synthesiser VCO bias.

    Dispatch ladder: ``AVCOBIAS.DLL`` segment 2, code ``0x1c63``-``0x1d10``,
    dispatch variable ``0x7034``.  Enums: ``HOOKUP``=1, ``VCO_BIAS``=2,
    ``STORE``=3.

    The datapack gives ``VCO_BIAS`` an upper limit of 6.0 VOLTS and no lower
    limit, with ``PRT=ALL`` — the only row in this group that is printed.

    The DLL's own strings are ``*DA0110``, ``MG SYNTH BD``,
    ``1024,20,SYNTH_F_2``, ``SYNTH_TUNE``, ``2048,200,SYNTH_RF_OUT``,
    ``SYNTH_RF_OUT`` and ``ALC REF DAC``.  The ``1024,20,<latch>`` and
    ``2048,200,<latch>`` triples are the DAC-write helper's
    ``(value, settle_ms, latch name)`` arguments.
    """

    name = "AVCOBIAS"
    title = "SD - VCO Bias Adjustment"
    datapack_name = "avcobias.000"
    required_ete = ("DIGITAL VOLT METER",)
    DISPATCH_SOURCE = "AVCOBIAS.DLL 0002:1c63 (var 0x7034)"

    ACTION_ENUM = {
        "HOOKUP": 1,
        "VCO_BIAS": 2,
        "STORE": 3,
    }
    ENUM_KIND = {
        1: Kind.SETUP,
        2: Kind.DVM,
        3: Kind.SETUP,
    }


# ---------------------------------------------------------------------------
# AINTSRC
# ---------------------------------------------------------------------------


class Aintsrc(Adjustment):
    """MB Internal Source Cal. — DSP offset and scale calibration.

    Dispatch ladder: ``AINTSRC.DLL`` segment 1, code ``0x1a1d``-``0x1b00``,
    dispatch variable ``0x3c80``.  Enums: ``DSP_OFFSET_HKUP``=1,
    ``DSP_OFFSET_CAL``=2, ``DSP_SCALE_HKUP``=3, ``DSP_SCALE_CAL``=4,
    ``STORE``=5.

    This is the only adjustment in this group that drives the DUT's own
    modulation source.  Its SCPI, from ``AINTSRC.DLL`` segment 1 function
    ``0x1100``:

    * ``:SOUR:LFO:SOUR FUNC``
    * ``:SOUR:LFO:FUNC:SHAP DC``
    * ``:SOUR:LFO:FUNC:SHAP SINE``
    * ``:SOUR:LFO:FUNC:FREQ``

    The two ``SHAP`` values are the DC and SINE settings the offset and scale
    halves of the adjustment need.  The frequency command is a prefix: the
    value is appended by the caller, and the value is not in the datapack, so
    this port does not send it.  That omission is recorded rather than filled
    in.

    Both ``*_CAL`` rows have a lower limit of 0.5 and no upper limit.
    """

    name = "AINTSRC"
    title = "MB Internal Source Cal."
    datapack_name = "aintsrc.000"
    required_ete = ("DIGITAL VOLT METER",)
    DISPATCH_SOURCE = "AINTSRC.DLL 0001:1a1d (var 0x3c80)"

    ACTION_ENUM = {
        "DSP_OFFSET_HKUP": 1,
        "DSP_OFFSET_CAL": 2,
        "DSP_SCALE_HKUP": 3,
        "DSP_SCALE_CAL": 4,
        "STORE": 5,
    }
    ENUM_KIND = {
        1: Kind.SETUP,
        2: Kind.DVM,
        3: Kind.SETUP,
        4: Kind.DVM,
        5: Kind.SETUP,
    }

    #: LFO commands, from AINTSRC.DLL segment 1 function 0x1100.
    LFO_SOURCE = "AINTSRC.DLL 1000:14ca"
    LFO_SHAPE_DC_SOURCE = "AINTSRC.DLL 1000:14e8"
    LFO_SHAPE_SINE_SOURCE = "AINTSRC.DLL 1000:1798"

    def setup(self) -> None:
        super().setup()
        self.driver.transport.write(
            ":SOUR:LFO:SOUR FUNC", source=self.LFO_SOURCE
        )

    def _shape(self, point: AdjustPoint) -> None:
        """Select the LFO shape the adjustment half needs.

        The offset half uses DC, the scale half uses SINE.  Which half a row
        belongs to is decided by its ACTION name, which is the only signal the
        datapack gives.
        """
        if point.action == "DSP_OFFSET_CAL":
            self.driver.transport.write(
                ":SOUR:LFO:FUNC:SHAP DC", source=self.LFO_SHAPE_DC_SOURCE
            )
        elif point.action == "DSP_SCALE_CAL":
            self.driver.transport.write(
                ":SOUR:LFO:FUNC:SHAP SINE", source=self.LFO_SHAPE_SINE_SOURCE
            )

    def _measure(self, point: AdjustPoint) -> float | None:
        self._shape(point)
        return super()._measure(point)


# ---------------------------------------------------------------------------
# AKVFRQ
# ---------------------------------------------------------------------------


class Akvfrq(Adjustment):
    """SD Kv vs Frequency Cal — synthesiser tuning sensitivity in MHz/V.

    Dispatch ladder: ``AKVFRQ.DLL`` segment 1, code ``0x1a58``-``0x1b10``,
    dispatch variable ``0x3c6e``.  Enums: ``HOOKUP``=1, ``CAL``=2,
    ``STORE``=3.

    The datapack's ``CAL`` row carries ``DELTA_FREQ``=1 and ``NUM_AVGS``=1 and
    a limit of 16 to 25 MHz/V.  All three rows are ``PRT=NON``: the original
    measures but does not print.

    The algorithm is fully recovered from ``AKVFRQ_CAL`` (Ghidra
    ``1000:1103``, 2300 bytes):

    1. Sweep 51 DAC codes.  Each code is clamped to the range given by the two
       float constants at ``0x1ce`` (lower) and ``0x1ca`` (upper).
    2. For each code, write it to the ``SYNTH_TUNE`` latch, then take
       ``NUM_AVGS + 1`` counter readings.
    3. For each reading pair, compute ``DELTA_FREQ / (reading2 - reading1)``
       and accumulate.
    4. Divide the accumulated sum by ``NUM_AVGS + 1`` to get the mean
       sensitivity for that code.
    5. Store the 51-element result array through the calibration store helper
       (``FUN_1010_0859`` with arguments ``0x89, 0xb, 0x33`` — 0x33 = 51).
    6. If the status read back exceeds 3200, raise a warning.

    What this port does: it asks the provider for the resulting sensitivity
    and compares it against the datapack limit.  It does not re-run the sweep,
    because the sweep needs a counter the user does not have, and because the
    two clamp constants are floats at fixed data addresses whose values are
    not recovered.  The sweep is documented here so a future run with a
    counter can implement it exactly.
    """

    name = "AKVFRQ"
    title = "SD Kv vs Frequency Cal"
    datapack_name = "akvfrq.000"
    required_ete = ("DIGITAL VOLT METER", "UNIVERSAL COUNTER")
    DISPATCH_SOURCE = "AKVFRQ.DLL 0001:1a58 (var 0x3c6e)"

    ACTION_ENUM = {
        "HOOKUP": 1,
        "CAL": 2,
        "STORE": 3,
    }
    ENUM_KIND = {
        1: Kind.SETUP,
        2: Kind.COUNTER,
        3: Kind.SETUP,
    }

    #: Number of DAC codes the original sweeps.
    SWEEP_POINTS = 51
    #: Latch the sweep writes to, from AKVFRQ.DLL segment 5 offset 0x201.
    TUNE_LATCH = "SYNTH_TUNE"


# ---------------------------------------------------------------------------
# ATBASE
# ---------------------------------------------------------------------------


class Atbase(Adjustment):
    """Time Base DAC Cal — coarse and fine time-base DAC calibration.

    Dispatch ladder: ``ATBASE.DLL`` segment 1, code ``0x1928``-``0x1a10``,
    dispatch variable ``0x3c5e``.  Enums: ``TIMEBASE_CAL_HKUP``=1,
    ``WARMUP_CHECK``=2, ``COARSE_DAC_CAL``=3, ``FINE_DAC_CAL``=4,
    ``STORE``=5.

    The datapack gives ``WARMUP_CHECK`` a lower limit of 0.5 in ``P/F`` units
    and both DAC rows a range of 25 to 235 ``DAC #``.  All rows are
    ``PRT=NON``.

    The DLL's own strings are ``TIME BASE DAC CAL``, ``GATE TIME,.5,SEC``,
    `` A1E5``, ``Press the Cancel button to abort.``, ``Setup Change``,
    ``?TIMEBASE_CAL_HKUP``, ``WARMUP_CHECK``, ``COARSE_DAC_CAL``,
    ``FINE_DAC_CAL`` and ``STORE``.  ``GATE TIME,.5,SEC`` is the counter gate
    the adjustment sets before measuring, and `` A1E5`` is the option tag it
    checks for.
    """

    name = "ATBASE"
    title = "Time Base DAC Cal"
    datapack_name = "atbase.000"
    required_ete = ("DIGITAL VOLT METER", "UNIVERSAL COUNTER")
    DISPATCH_SOURCE = "ATBASE.DLL 0001:1928 (var 0x3c5e)"

    ACTION_ENUM = {
        "TIMEBASE_CAL_HKUP": 1,
        "WARMUP_CHECK": 2,
        "COARSE_DAC_CAL": 3,
        "FINE_DAC_CAL": 4,
        "STORE": 5,
    }
    ENUM_KIND = {
        1: Kind.SETUP,
        2: Kind.FLAG,
        3: Kind.DAC,
        4: Kind.DAC,
        5: Kind.SETUP,
    }

    #: Counter gate the original sets, from ATBASE.DLL segment 1 offset 0x1380.
    GATE_TIME = "GATE TIME,.5,SEC"
    GATE_TIME_SOURCE = "ATBASE.DLL 1000:137f"
    #: Option tag the adjustment requires.
    REQUIRED_OPTION_TAG = "A1E5"
