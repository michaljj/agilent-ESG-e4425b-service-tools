"""Spectrum-analyzer-assisted Pretune Calibration (``APRETUNE``) utility.

Standalone alternative to the 1-to-1 ``esg_svc`` ``APRETUNE`` procedure for
operators who do not have an HP 53131A / 53132A Universal Counter with the
Channel 3 RF input option.  Leaves the 1-to-1 port in ``esg_svc/`` untouched.

What stays identical to ``APRETUNE.DLL``
----------------------------------------
* Exact ``HOOKUP`` DUT sequence: ``SERV:PRODUCTION:PUP``, ``reset_full``,
  ``preset_dut("CAL")``, ``:POWER:AMPL 0.000000 ``, ``clear_errors``,
  ``zero_abus``, ``CPU_P10V_REF`` read, ``DIAG:BLOC:ABUS SMP_YO_PHSLK``.
* Exact calibration frequencies: ``4502.0 MHz`` (tuned at ``562.75 MHz``) and
  ``7500.0 MHz`` (tuned at ``937.50 MHz``), prescale ``8.0``.
* Exact stage-1 solver (``solve_dac(0x10e4)``) and exact automatic stage-2
  internal ABUS fine solver (``solve_dac(0x10e5)`` zeroing ``SMP_YO_PHSLK``
  to ``0.0 V +/- 0.1 V`` within ``[dac - 15, dac + 15]``).
* Exact ``YO_OFFSET`` / ``YO_GAIN`` formulas using ``2.44140625`` (``2500/1024``)
  and Borland asymmetric ``round_fraction`` (``1018:4da0``).
* Exact NV record ``190`` read-modify-write preserving indices ``2..9`` and
  exact post-store reload sequence (``clear_errors``, ``PUP``, ``reset_full``,
  ``preset_dut("CAL")``, ``CPU_P10V_REF``).

Spectrum-analyzer adaptations & safety guards
---------------------------------------------
* Prompts accept human-friendly frequency units (``562.75M``, ``562.75 MHz``,
  ``562750k``, ``0.56275G``, ``562750000Hz``) with sanity checks against
  missing-zero typos, manual DAC nudges (``+10``, ``-5``, ``=1820``), live
  ``SMP_YO_PHSLK`` ABUS readout, and ``ok`` to hand straight off to automatic
  ABUS fine centering once a clean locked carrier sits on target.
* Resets ``meas_freq`` between point 1 and point 2 so point 2 reads your
  starting marker before jumping (pass ``--strict-quirks`` to reproduce the
  original DLL's unreset ``meas_freq`` reuse).
* **Double store guard:** EEPROM record ``190`` is NEVER written unless you
  BOTH pass ``--store`` on the command line AND answer ``y`` / ``yes`` to the
  explicit ``[y/N]`` confirmation prompt after reviewing old vs. new constants.
* Automatically backs up the existing 10-element record ``190`` to a JSON file
  on live ``--resource`` runs (restorable via ``--restore <file> --store``).

Examples
--------
Offline practice run against a built-in simulated YIG plant::

    python tools/apretune_sa.py

Live read-only calibration preview (will NOT write EEPROM)::

    python tools/apretune_sa.py --resource GPIB0::19::INSTR

Live calibration over RS-232, armed to store after interactive y/N prompt::

    python tools/apretune_sa.py --resource ASRL1::INSTR --baud 38400 --store

Restore a saved record-190 backup::

    python tools/apretune_sa.py --resource GPIB0::19::INSTR --restore backup.json --store
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import math
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from esg_svc.driver import CAL_RECORDS, Driver, DriverError
from esg_svc.procedures.adj_source import Apretune
from esg_svc.solver import c_int16, round_fraction, solve_dac
from esg_svc.transport.base import (
    DryRunTransport,
    RecordingTransport,
    Transport,
    TransportError,
)
from esg_svc.transport.trace import Clock

CAL_ID = Apretune.CAL_RECORD_ID        # 190 (0xbe)
CAL_LEN = Apretune.CAL_RECORD_LEN      # 10
FREQ_POINTS = Apretune.FREQ_POINTS     # (4502.0, 7500.0) MHz
PRESCALE = Apretune.PRESCALE           # 8.0
GAIN_SCALE = Apretune.GAIN_SCALE       # 2.44140625 (2500 / 1024)
FREQ_TOL_MHZ = Apretune.FREQ_TOL_MHZ   # 0.001 MHz (+/- 1 kHz)
ERR_VOLT_TOL_V = Apretune.ERR_VOLT_TOL_V  # 0.1 V
OFFSET_LIMITS = Apretune.OFFSET_LIMITS  # (-100.0, 100.0)
GAIN_LIMITS = Apretune.GAIN_LIMITS      # (-1.05, 1.05)
CPU_REF_WARN_LO = 9.97
CPU_REF_WARN_HI = 10.03
DAC_MIN = 0
DAC_MAX = 4095
PLAUSIBLE_MIN_MHZ = 100.0
PLAUSIBLE_MAX_MHZ = 2000.0

_FREQ_RE = re.compile(
    r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([a-zA-Z]*)\s*$"
)
_UNIT_TO_MHZ: dict[str, float] = {
    "hz": 1e-6,
    "k": 1e-3,
    "khz": 1e-3,
    "m": 1.0,
    "mhz": 1.0,
    "g": 1e3,
    "ghz": 1e3,
}


class OperatorAbort(Exception):
    """Raised when the operator enters ``q`` or closes stdin."""


class _ManualDacJump(Exception):
    """Internal control transfer when the operator nudges the DAC directly."""

    def __init__(self, new_dac: int) -> None:
        super().__init__(str(new_dac))
        self.new_dac = new_dac


@dataclass
class PointResult:
    yo_freq_mhz: float
    target_mhz: float
    initial_dac: int
    coarse_dac: int
    fine_dac: int
    final_err_v: float
    fine_status: int


@dataclass
class CalOutcome:
    old_cal: list[float]
    new_cal: list[float]
    points: list[PointResult]
    offset: float
    gain: float
    flag: float
    driver_bounds_ok: bool
    stored: bool
    backup_path: Path | None
    verified_cal: list[float] | None = None


def parse_frequency_mhz(raw: str) -> tuple[float, bool]:
    """Parse a user-entered frequency into ``(mhz, needs_unit_confirm)``.

    Explicit units (``Hz``, ``k``/``kHz``, ``M``/``MHz``, ``G``/``GHz``) convert
    unambiguously with ``needs_unit_confirm = False``.  Bare numbers ``>= 1e7``
    are treated as Hz; bare numbers in ``[100, 5000]`` are returned as MHz with
    ``needs_unit_confirm = True`` so the caller confirms intent instead of
    silently applying a wrong scale.
    """
    m = _FREQ_RE.match(raw)
    if not m:
        raise ValueError(f"not a valid frequency: {raw!r}")
    val = float(m.group(1))
    unit = m.group(2).lower()
    if not math.isfinite(val) or val <= 0.0:
        raise ValueError(f"frequency must be positive and finite, got {raw!r}")
    if unit:
        scale = _UNIT_TO_MHZ.get(unit)
        if scale is None:
            raise ValueError(
                f"unknown unit {m.group(2)!r}; use Hz, k/kHz, M/MHz, or G/GHz"
            )
        return val * scale, False
    if val >= 10_000_000.0:
        return val * 1e-6, False
    if 100.0 <= val <= 5000.0:
        return val, True
    raise ValueError(
        f"ambiguous bare number {raw!r} — include a unit (e.g. 562.75M or 562750000Hz)"
    )


def parse_dac_command(raw: str, current_dac: int) -> int | None:
    """Parse ``=N``, ``+N``, or ``-N`` DAC nudge commands; return ``None`` if not one."""
    s = raw.strip()
    if not s:
        return None
    if s.startswith("="):
        return max(DAC_MIN, min(DAC_MAX, int(s[1:].strip())))
    if (s.startswith("+") or s.startswith("-")) and s[1:].strip().isdigit():
        delta = int(s.replace(" ", ""))
        return max(DAC_MIN, min(DAC_MAX, current_dac + delta))
    return None


def confirm_yes(
    prompt: str,
    *,
    default: bool = False,
    stdin: TextIO = sys.stdin,
    stdout: TextIO = sys.stdout,
) -> bool:
    """Ask a strict yes/no question.  EOF always returns ``False``."""
    stdout.write(prompt)
    stdout.flush()
    line = stdin.readline()
    if line == "":
        return False
    ans = line.strip().lower()
    if ans == "":
        return default
    return ans in ("y", "yes")


def save_backup(path: Path, cal: list[float], *, idn: str = "") -> Path:
    """Write the 10-element record 190 backup as human-readable JSON."""
    payload = {
        "record_id": CAL_ID,
        "length": len(cal),
        "saved_at": _dt.datetime.now().isoformat(timespec="seconds"),
        "idn": idn,
        "yo_offset": cal[0],
        "yo_gain": cal[1],
        "values": [float(v) for v in cal],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def load_backup(path: Path) -> list[float]:
    """Load and validate a record 190 backup JSON file."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("record_id") != CAL_ID:
        raise ValueError(
            f"{path}: expected record_id={CAL_ID}, got {data.get('record_id')!r}"
        )
    values = data.get("values")
    if not isinstance(values, list) or len(values) != CAL_LEN:
        raise ValueError(
            f"{path}: expected 'values' list of length {CAL_LEN}"
        )
    return [float(v) for v in values]


def _default_backup_path() -> Path:
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    return Path(f"apretune_rec190_backup_{stamp}.json")


def _suggest_span(last_err_mhz: float | None) -> str:
    if last_err_mhz is None:
        return "200 MHz (wide search; narrow once carrier is found)"
    err = abs(last_err_mhz)
    if err > 50.0:
        return "200 MHz - 500 MHz"
    if err > 10.0:
        return "50 MHz - 100 MHz"
    if err > 1.0:
        return "10 MHz - 20 MHz"
    if err > 0.1:
        return "1 MHz - 2 MHz"
    return "50 kHz - 200 kHz (verify clean locked peak, then type 'ok' or marker freq)"


def _set_pretune_dac(driver: Driver, transport: Transport, dac: int) -> None:
    driver.set_dac_enum(
        0x1100,
        dac,
        sel_source=Apretune._DAC_SEL_W_SOURCE,
        val_source=Apretune._DAC_VAL_W_SOURCE,
    )
    transport.wait(0.05)


def _post_store_reload(driver: Driver, stdout: TextIO) -> None:
    """Exact ``APRETUNE.DLL 1008:06c9..0752`` post-store reload sequence."""
    stdout.write("\nReloading calibration via SERV:PRODUCTION:PUP (reboot) ...\n")
    stdout.flush()
    driver.clear_errors()
    driver.powerup_preset()
    driver.reset_full()
    driver.preset_dut(
        "CAL",
        am_wid_source=Apretune._AM_WID_SOURCE,
        lnf_source=Apretune._LNF_SOURCE,
    )
    driver.meas_abus("1024, 20, CPU_P10V_REF")


def run_pretune_sa(
    transport: Transport,
    *,
    allow_store: bool = False,
    backup_path: Path | None = None,
    strict_quirks: bool = False,
    show_abus: bool = True,
    stdin: TextIO = sys.stdin,
    stdout: TextIO = sys.stdout,
) -> CalOutcome:
    """Execute spectrum-analyzer-assisted ``APRETUNE`` on ``transport``."""
    driver = Driver(transport, "APRETUNE")
    spec = CAL_RECORDS[CAL_ID]

    stdout.write(
        "====================================================================\n"
        "  E4425B Pretune Calibration — Spectrum Analyzer Mode (APRETUNE)\n"
        "====================================================================\n"
        f"  Store mode : {'ARMED (--store; will still ask y/N)' if allow_store else 'PREVIEW ONLY (pass --store to enable EEPROM write)'}\n"
        "  Hookup     : DUT RF OUT    -> Spectrum Analyzer RF IN (0 dBm)\n"
        "               DUT 10 MHz OUT -> Spectrum Analyzer 10 MHz Ref In\n"
        "--------------------------------------------------------------------\n"
    )
    stdout.flush()

    if not confirm_yes(
        "Confirm hookup is ready and press Enter to begin [Y/n]: ",
        default=True,
        stdin=stdin,
        stdout=stdout,
    ):
        raise OperatorAbort("aborted at hookup prompt")

    # -- Exact APRETUNE.DLL HOOKUP sequence (1008:0285..03bf) ----------------
    stdout.write("\n[1/4] Running original APRETUNE HOOKUP (PUP, reset, preset CAL, ABUS zero) ...\n")
    stdout.flush()
    driver.powerup_preset()
    driver.reset_full()
    driver.preset_dut(
        "CAL",
        am_wid_source=Apretune._AM_WID_SOURCE,
        lnf_source=Apretune._LNF_SOURCE,
    )
    driver.amplitude_dbm_raw(0.0)
    driver.clear_errors()
    driver.zero_abus()
    cpu_ref = driver.meas_abus("1024, 20, CPU_P10V_REF")
    stdout.write(f"      ABUS CPU_P10V_REF = {cpu_ref:.4f} V")
    if not (CPU_REF_WARN_LO <= cpu_ref <= CPU_REF_WARN_HI):
        stdout.write(
            f"  [WARNING: outside {CPU_REF_WARN_LO}..{CPU_REF_WARN_HI} V; "
            "original APRETUNE.DLL does not abort here, consider running ABUS Cal]"
        )
    stdout.write("\n")
    driver.msg_output(
        "DIAG:BLOC:ABUS SMP_YO_PHSLK", source=Apretune._ABUS_HOOKUP_SOURCE
    )

    # -- Read & back up NV record 190 (APRETUNE.DLL 1008:03e2) ---------------
    stdout.write("\n[2/4] Reading existing NV calibration record 190 (10 elements) ...\n")
    stdout.flush()
    old_cal = driver.retrieve_cal_data(CAL_ID, CAL_LEN)
    stdout.write(
        f"      Current YO_OFFSET (cal[0]) = {old_cal[0]:.6f}\n"
        f"      Current YO_GAIN   (cal[1]) = {old_cal[1]:.6f}\n"
        f"      Preserved cal[2..9]        = {[round(x, 6) for x in old_cal[2:]]}\n"
    )
    saved_backup: Path | None = None
    if backup_path is not None:
        saved_backup = save_backup(backup_path, old_cal)
        stdout.write(f"      Backup written to          : {saved_backup}\n")

    # -- Two-point calibration (4502.0 MHz & 7500.0 MHz, prescale 8) ---------
    stdout.write("\n[3/4] Running 2-point coarse (SA) + fine (ABUS) DAC search ...\n")
    stdout.flush()
    codes = [0.0, 0.0]
    point_results: list[PointResult] = []
    slope = 0.0
    meas_freq = 0.0

    for idx, yo_freq in enumerate(FREQ_POINTS):
        target_mhz = yo_freq / PRESCALE
        driver.frequency(target_mhz, "MHZ")
        init_dac = c_int16(
            driver.get_dac_enum(
                0x1100,
                sel_source=Apretune._DAC_SEL_R_SOURCE,
                val_source=Apretune._DAC_VAL_R_SOURCE,
            )
        )
        dac = init_dac
        if not strict_quirks:
            meas_freq = 0.0
        last_err_mhz: float | None = None
        step_num = 0

        stdout.write(
            f"\n--- Point {idx + 1}/2: YO = {yo_freq:.1f} MHz  "
            f"(RF OUT target = {target_mhz:.4f} MHz @ 0 dBm, init DAC = {init_dac}) ---\n"
            "    Commands: <freq with unit> (e.g. 562.75M, 562750k, 562750000Hz)\n"
            "              ok     -> locked right on target; start automatic ABUS fine zero\n"
            "              +N/-N  -> nudge DAC relatively (e.g. +10, -25)\n"
            "              =N     -> jump DAC to code N (0..4095)\n"
            "              r      -> re-read ABUS SMP_YO_PHSLK voltage\n"
            "              q      -> abort (no EEPROM write)\n"
        )
        stdout.flush()

        def _prompt_coarse_mhz(d: int) -> float:
            nonlocal last_err_mhz, step_num
            step_num += 1
            _set_pretune_dac(driver, transport, d)
            while True:
                abus_note = ""
                if show_abus:
                    v_err = driver.meas_abus(" ")
                    abus_note = f" | SMP_YO_PHSLK = {v_err:+.4f} V"
                stdout.write(
                    f"\n  [step {step_num}] MG_YO: PRETUNE_DAC = {d}{abus_note}\n"
                    f"  SA center = {target_mhz:.4f} MHz, suggested span: {_suggest_span(last_err_mhz)}\n"
                    f"  Marker freq / command: "
                )
                stdout.flush()
                line = stdin.readline()
                if line == "":
                    raise OperatorAbort("input stream closed")
                text = line.strip()
                low = text.lower()
                if low in ("q", "quit", "abort"):
                    raise OperatorAbort("aborted by operator")
                if low in ("r", "read"):
                    if not show_abus:
                        v_err = driver.meas_abus(" ")
                        stdout.write(f"    SMP_YO_PHSLK = {v_err:+.4f} V\n")
                    continue
                if low in ("ok", "lock", "locked"):
                    stdout.write(
                        f"    Accepted DAC = {d} as locked on {target_mhz:.4f} MHz; "
                        "starting automatic ABUS fine centering.\n"
                    )
                    last_err_mhz = 0.0
                    return target_mhz
                try:
                    nudge = parse_dac_command(text, d)
                except ValueError:
                    nudge = None
                if nudge is not None:
                    stdout.write(f"    Manual DAC override -> {nudge}\n")
                    raise _ManualDacJump(nudge)
                try:
                    mhz, needs_unit_confirm = parse_frequency_mhz(text)
                except ValueError as exc:
                    stdout.write(f"    Invalid input: {exc}\n")
                    continue
                if needs_unit_confirm:
                    if not confirm_yes(
                        f"    Interpret bare number as {mhz:.6f} MHz? [Y/n]: ",
                        default=True,
                        stdin=stdin,
                        stdout=stdout,
                    ):
                        continue
                if not (PLAUSIBLE_MIN_MHZ <= mhz <= PLAUSIBLE_MAX_MHZ):
                    if not confirm_yes(
                        f"    WARNING: {mhz:.6f} MHz is outside "
                        f"{PLAUSIBLE_MIN_MHZ:.0f}..{PLAUSIBLE_MAX_MHZ:.0f} MHz "
                        "(missing zero?). Use anyway? [y/N]: ",
                        default=False,
                        stdin=stdin,
                        stdout=stdout,
                    ):
                        continue
                err_mhz = mhz - target_mhz
                last_err_mhz = err_mhz
                stdout.write(
                    f"    Recorded {mhz:.6f} MHz (offset {err_mhz:+.6f} MHz / "
                    f"{err_mhz * 1000.0:+.2f} kHz)\n"
                )
                return mhz

        # Loop allows seamless manual DAC jumps while running exact solve_dac(0x10e4).
        while True:
            try:
                dac, slope, meas_freq, _, coarse_status = solve_dac(
                    0x10E4,
                    target_mhz,
                    dac,
                    slope,
                    FREQ_TOL_MHZ,
                    meas_freq,
                    _prompt_coarse_mhz,
                )
                break
            except _ManualDacJump as jump:
                dac = c_int16(jump.new_dac)
                meas_freq = 0.0

        coarse_dac = c_int16(dac)
        stdout.write(
            f"\n  Coarse done at DAC = {coarse_dac} (status={coarse_status}). "
            "Running automatic fine ABUS solve_dac(0x10e5) ...\n"
        )
        stdout.flush()

        def _measure_fine_v(d: int) -> float:
            _set_pretune_dac(driver, transport, d)
            v = driver.meas_abus(" ")
            stdout.write(f"    [fine] DAC = {d:4d} -> SMP_YO_PHSLK = {v:+.4f} V\n")
            stdout.flush()
            return v

        dac, slope, meas_err_v, _, fine_status = solve_dac(
            0x10E5,
            0.0,
            coarse_dac,
            slope,
            ERR_VOLT_TOL_V,
            0.0,
            _measure_fine_v,
        )
        fine_dac = c_int16(dac)
        codes[idx] = float(fine_dac)
        point_results.append(
            PointResult(
                yo_freq_mhz=yo_freq,
                target_mhz=target_mhz,
                initial_dac=init_dac,
                coarse_dac=coarse_dac,
                fine_dac=fine_dac,
                final_err_v=meas_err_v,
                fine_status=fine_status,
            )
        )
        stdout.write(
            f"  Point {idx + 1} settled: DAC = {fine_dac}, "
            f"SMP_YO_PHSLK = {meas_err_v:+.4f} V (fine status={fine_status})\n"
        )
        stdout.flush()

    # -- Exact APRETUNE.DLL fit & rounding (1008:0563..0689) -----------------
    f0, f1 = FREQ_POINTS
    c0, c1 = codes
    new_cal = list(old_cal)
    new_cal[0] = round_fraction((c0 * f1 - c1 * f0) / (f1 - f0), 0)
    new_cal[1] = round_fraction(((c1 - c0) * GAIN_SCALE) / (f1 - f0), 6)
    offset, gain = new_cal[0], new_cal[1]

    lo_o, hi_o = OFFSET_LIMITS
    lo_g, hi_g = GAIN_LIMITS
    flag = 1.0
    if offset < lo_o or offset > hi_o:
        flag = 0.0
    if gain < lo_g or gain > hi_g:
        flag = 0.0
    driver_bounds_ok = all(spec.lo <= v <= spec.hi for v in new_cal)

    stdout.write(
        "\n====================================================================\n"
        "  [4/4] Calibration Fit Summary (APRETUNE Record 190)\n"
        "====================================================================\n"
        f"  c0 @ 4502.0 MHz (562.75 MHz) : DAC = {int(c0)} "
        f"(err = {point_results[0].final_err_v:+.4f} V)\n"
        f"  c1 @ 7500.0 MHz (937.50 MHz) : DAC = {int(c1)} "
        f"(err = {point_results[1].final_err_v:+.4f} V)\n"
        f"  YO_OFFSET (cal[0]) : {old_cal[0]:>12.6f} -> {offset:>12.6f}  "
        f"[limit {lo_o:g} .. {hi_o:g}]\n"
        f"  YO_GAIN   (cal[1]) : {old_cal[1]:>12.6f} -> {gain:>12.6f}  "
        f"[limit {lo_g:g} .. {hi_g:g}]\n"
        f"  cal[2..9] unchanged: {[round(x, 6) for x in new_cal[2:]]}\n"
        f"  PRETUNE_CAL verdict: {'PASS (1.0)' if flag == 1.0 else 'FAIL (0.0) — OUT OF LIMITS!'}\n"
        "--------------------------------------------------------------------\n"
    )
    if not driver_bounds_ok:
        stdout.write(
            f"  ERROR: value(s) outside DRV4400B record-190 limits "
            f"[{spec.lo:g}, {spec.hi:g}] (error 0x4001) — cannot store.\n"
        )
    stdout.flush()

    stored = False
    verified_cal: list[float] | None = None
    if not allow_store:
        stdout.write(
            "  [NOT STORED] Run again with --store to arm EEPROM write.\n"
            "  Note: record 190 in EEPROM was NOT modified.\n"
        )
    elif not driver_bounds_ok:
        stdout.write("  [NOT STORED] Aborted before write due to driver range limit.\n")
    else:
        if flag == 0.0:
            stdout.write(
                "  WARNING: Calculated YO_OFFSET / YO_GAIN is OUTSIDE APRETUNE's\n"
                "  pass/fail limits! (Original APRETUNE.DLL stores anyway.)\n"
            )
        if saved_backup is not None:
            stdout.write(f"  Original backup saved at: {saved_backup}\n")
        if confirm_yes(
            "\nStore new record 190 to DUT non-volatile EEPROM now? [y/N]: ",
            default=False,
            stdin=stdin,
            stdout=stdout,
        ):
            driver.store_cal_data(CAL_ID, new_cal)
            stored = True
            stdout.write("  Stored record 190 (SERV:PRODUCTION:CAL:STORE 190;).\n")
            _post_store_reload(driver, stdout)
            verified_cal = driver.retrieve_cal_data(CAL_ID, CAL_LEN)
            stdout.write(
                f"  Readback YO_OFFSET = {verified_cal[0]:.6f}, "
                f"YO_GAIN = {verified_cal[1]:.6f}\n"
            )
        else:
            stdout.write("  [NOT STORED] Cancelled by operator; record 190 untouched.\n")
    stdout.flush()

    return CalOutcome(
        old_cal=old_cal,
        new_cal=new_cal,
        points=point_results,
        offset=offset,
        gain=gain,
        flag=flag,
        driver_bounds_ok=driver_bounds_ok,
        stored=stored,
        backup_path=saved_backup,
        verified_cal=verified_cal,
    )


def run_restore(
    transport: Transport,
    backup_file: Path,
    *,
    allow_store: bool = False,
    stdin: TextIO = sys.stdin,
    stdout: TextIO = sys.stdout,
) -> bool:
    """Restore NV record 190 from a JSON backup (requires ``--store`` AND ``y/N``)."""
    target_cal = load_backup(backup_file)
    driver = Driver(transport, "APRETUNE")
    current_cal = driver.retrieve_cal_data(CAL_ID, CAL_LEN)
    stdout.write(
        "====================================================================\n"
        f"  Restore Record 190 from {backup_file}\n"
        "====================================================================\n"
    )
    for i in range(CAL_LEN):
        stdout.write(f"  cal[{i}]: {current_cal[i]:>12.6f} -> {target_cal[i]:>12.6f}\n")
    if not allow_store:
        stdout.write(
            "\n  [NOT RESTORED] Pass --store to arm EEPROM restore.\n"
        )
        stdout.flush()
        return False
    if not confirm_yes(
        "\nOverwrite DUT record 190 in EEPROM with backup values? [y/N]: ",
        default=False,
        stdin=stdin,
        stdout=stdout,
    ):
        stdout.write("  [NOT RESTORED] Cancelled by operator.\n")
        stdout.flush()
        return False
    driver.store_cal_data(CAL_ID, target_cal)
    _post_store_reload(driver, stdout)
    verify = driver.retrieve_cal_data(CAL_ID, CAL_LEN)
    stdout.write(
        f"  Restored and verified: YO_OFFSET = {verify[0]:.6f}, "
        f"YO_GAIN = {verify[1]:.6f}\n"
    )
    stdout.flush()
    return True


def make_simulated_transport(
    *, true_c0: int = 1810, true_c1: int = 3005, init_dac: int = 1500
) -> DryRunTransport:
    """Offline simulated linear YIG plant for practicing without hardware."""
    state = {
        "freq_mhz": 100.0,
        "dac": init_dac,
        "node": "",
        "cal_190": [10.0, 0.95, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        "staged": {},
    }
    f0, f1 = FREQ_POINTS

    def _target_dac() -> float:
        yo_f = float(state["freq_mhz"]) * PRESCALE
        return true_c0 + (yo_f - f0) * (true_c1 - true_c0) / (f1 - f0)

    class _SimDut(DryRunTransport):
        def sim_rf_mhz(self) -> float:
            slope_mhz = (f1 - f0) / (true_c1 - true_c0)
            yo_mhz = f0 + (int(state["dac"]) - true_c0) * slope_mhz
            return yo_mhz / PRESCALE

        def _write(self, text: str) -> None:
            s = text.strip()
            up = s.upper()
            if up.startswith("FREQ ") and up.endswith(" MHZ"):
                state["freq_mhz"] = float(up.split()[1])
            elif up.startswith("DIAG:BLOC:ABUS ") and not up.startswith("DIAG:BLOC:ABUS:"):
                state["node"] = up.split(None, 1)[1].rstrip(";").strip()
            elif up.startswith("DIAG:LATCH:VAL "):
                state["dac"] = int(s.split(None, 1)[1].rstrip(";").strip())
                print(
                    f"    [offline sim] virtual SA peak is now {self.sim_rf_mhz():.6f} MHz"
                )
            elif up.startswith("SERV:PRODUCTION:CAL 190,"):
                _, idx_s, val_s = s.rstrip(";").split(",")
                state["staged"][int(idx_s)] = float(val_s)
            elif up == "SERV:PRODUCTION:CAL:STORE 190;":
                state["cal_190"] = [state["staged"][i] for i in range(CAL_LEN)]

        def _query(self, text: str) -> str:
            up = text.strip().upper()
            if up == "*IDN?":
                return "Agilent Technologies,E4425B,SIM00000,B.03.86"
            if up == "SYST:ERR?":
                return '+0,"No error"'
            if up == "SERV:PRODUCTION:CAL? 165,20":
                return "1"
            if up == "DIAG:INFO:OPT:DET?":
                return ""
            if up.startswith("SERV:PRODUCTION:CAL? 190,"):
                return str(state["cal_190"][int(up.split(",")[1])])
            if up == "DIAG:LATCH:VAL?":
                return str(state["dac"])
            if up.startswith("DIAG:BLOC:ABUS:AVER?"):
                if state["node"] == "CPU_P10V_REF":
                    return "10.0"
                return f"{(int(state['dac']) - _target_dac()) * 0.25:.6f}"
            return "0"

    return _SimDut(clock=Clock())


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=(
            "Spectrum-analyzer-assisted E4425B Pretune Calibration (APRETUNE). "
            "Safe preview by default; requires --store AND interactive y/N to write EEPROM."
        )
    )
    p.add_argument(
        "--resource",
        help='PyVISA resource, e.g. "GPIB0::19::INSTR" or "ASRL1::INSTR" (omit for offline sim)',
    )
    p.add_argument(
        "--baud",
        type=int,
        default=None,
        help="baud rate for an ASRL (RS-232) resource, e.g. 38400",
    )
    p.add_argument(
        "--timeout-ms",
        type=int,
        default=10_000,
        help="VISA I/O timeout in milliseconds (default: 10000)",
    )
    p.add_argument(
        "--store",
        action="store_true",
        help="arm EEPROM write (record 190); still prompts explicitly for y/N before writing",
    )
    p.add_argument(
        "--backup",
        type=Path,
        default=None,
        help="path to save original record 190 JSON backup (auto-named on live runs)",
    )
    p.add_argument(
        "--no-backup",
        action="store_true",
        help="skip writing the JSON backup file of original record 190",
    )
    p.add_argument(
        "--restore",
        type=Path,
        default=None,
        help="restore record 190 from a backup JSON file (still requires --store and y/N)",
    )
    p.add_argument(
        "--trace",
        type=Path,
        default=None,
        help="write the recorded SCPI trace to this text file",
    )
    p.add_argument(
        "--no-abus-preview",
        action="store_true",
        help="do not read SMP_YO_PHSLK before each coarse SA prompt (minimizes extra queries)",
    )
    p.add_argument(
        "--strict-quirks",
        action="store_true",
        help="keep APRETUNE.DLL's unreset meas_freq reuse between 4502 MHz and 7500 MHz",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    live = bool(args.resource)
    if live:
        from esg_svc.transport.pyvisa_transport import PyVisaTransport

        try:
            raw = PyVisaTransport(
                args.resource,
                timeout_ms=args.timeout_ms,
                baud_rate=args.baud,
            )
        except TransportError as exc:
            print(f"cannot open {args.resource}: {exc}", file=sys.stderr)
            return 1
        transport: Transport = RecordingTransport(raw)
    else:
        print(
            "[offline simulation] No --resource supplied; running against simulated YIG plant.\n"
        )
        transport = make_simulated_transport()

    try:
        if args.restore is not None:
            ok = run_restore(transport, args.restore, allow_store=args.store)
            return 0 if (ok or not args.store) else 1

        backup_path: Path | None = None
        if not args.no_backup:
            if args.backup is not None:
                backup_path = args.backup
            elif live:
                backup_path = _default_backup_path()

        outcome = run_pretune_sa(
            transport,
            allow_store=args.store,
            backup_path=backup_path,
            strict_quirks=args.strict_quirks,
            show_abus=not args.no_abus_preview,
        )
        return 0 if outcome.flag == 1.0 else 1
    except (OperatorAbort, KeyboardInterrupt) as exc:
        print(f"\nAborted: {exc} (record 190 was NOT modified).", file=sys.stderr)
        return 130
    except (DriverError, TransportError, ValueError, OSError) as exc:
        print(f"\nError: {exc}", file=sys.stderr)
        return 1
    finally:
        if args.trace is not None:
            args.trace.parent.mkdir(parents=True, exist_ok=True)
            args.trace.write_text(transport.trace.render() + "\n", encoding="utf-8")
            print(f"SCPI trace written to {args.trace}", file=sys.stderr)
        if live:
            transport.close()


if __name__ == "__main__":
    raise SystemExit(main())
