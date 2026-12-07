"""Shared numerical helpers and DAC root-finder from the Borland test library.

Reproduced verbatim from the 16-bit NE binaries — including original quirks:

* :func:`round_fraction` (``APRETUNE.DLL 1018:4da0``, ``PSAMYO.DLL 1020:4dca``,
  ``PFRACN.DLL 1020:4da0``) always adds ``+0.5 / 10**abs(n)`` before truncating
  toward zero, even when ``x < 0``.
* :func:`c_sign` (``APRETUNE.DLL 1018:0000``) returns ``1``, ``-1``, or ``0``.
* :func:`solve_dac` (``APRETUNE.DLL 1018:007b``) implements the bracketed
  secant DAC root-finder used by ``PRETUNE_CAL`` cases ``0x10e4`` and
  ``0x10e5``, including its original comparison ordering and boundary rules.
"""

from __future__ import annotations

import math
from typing import Callable

#: ``APRETUNE.DLL`` ``1028:5c49`` (`9e+99` sentinel for uninitialised bracket y).
UNSET_Y = 9e99


def c_int16(value: float) -> int:
    """Truncate toward zero and wrap to signed 16-bit (Borland ``FTOL``/``int``)."""
    n = int(value) & 0xFFFF
    return n - 0x10000 if n & 0x8000 else n


def c_div_trunc(num: int, den: int) -> int:
    """C89/x86 ``idiv`` signed integer division (truncation toward zero)."""
    return int(num / den)


def c_sign(x: float) -> int:
    """Three-way sign matching ``APRETUNE.DLL`` ``1018:0000``."""
    if x > 0.0:
        return 1
    if x < 0.0:
        return -1
    return 0


def round_fraction(x: float, n: int) -> float:
    """Exact port of Borland ``round_fraction`` (``APRETUNE.DLL 1018:4da0``).

    Original quirk: ``+ 0.5 / 10**abs(n)`` is added unconditionally regardless
    of the sign of ``x``, then truncated toward zero via signed 32-bit cast.
    That differs from Python's ``round()`` both on half-ties (``12.5 -> 13.0``)
    and on negative numbers (``-12.7 -> -12.0``).  If ``x > 2147483647.0``,
    the original shows a ``MessageBox`` and returns ``0.0``.
    """
    p = abs(int(n))
    if x > 2147483647.0:
        return 0.0
    scale = 10.0**p
    ipart = int(x)
    frac = (x - ipart) + 0.5 / scale
    rfrac = int(frac * scale)
    return ipart + rfrac / scale


def solve_dac(
    action_code: int,
    target: float,
    dac_init: int,
    slope_init: float,
    tol: float,
    meas_init: float,
    measure_fn: Callable[[int], float],
) -> tuple[int, float, float, int, int]:
    """Instruction-exact port of ``FUN_1018_007b`` (``APRETUNE.DLL 1018:007b``).

    Parameters
    ----------
    action_code:
        Dispatch code passed to ``FUN_1018_11f1`` (``0x10e4`` = coarse counter
        search on ``[0, 4095]``; ``0x10e5`` = fine ABUS ``SMP_YO_PHSLK`` search
        on ``[dac_init - 15, dac_init + 15]``).
    target:
        Target measurement value (``f / 8.0`` MHz for ``0x10e4``; ``0.0`` V for
        ``0x10e5``).
    dac_init:
        Initial signed 16-bit DAC code (``*param_4`` at ``[bp+0x18]``).
    slope_init:
        Initial ``d(dac)/d(meas)`` slope estimate (``*param_5`` at ``[bp+0x1c]``).
    tol:
        Strict convergence tolerance (``fabs(meas - target) < tol``).
    meas_init:
        Initial cached measurement (``*param_7`` at ``[bp+0x28]``).  Per
        ``1018:022e``, if ``round_fraction(meas_init, -6) != 0.0``, the initial
        measurement at ``dac_init`` is skipped and ``meas_init`` is reused as
        ``y_prev``.
    measure_fn:
        Callback representing ``FUN_1018_11f1`` for a single DAC code.

    Returns
    -------
    tuple[int, float, float, int, int]
        ``(dac_out, slope_out, meas_out, iters, status)`` where ``status`` is
        ``0`` (within tolerance), ``1`` (bracket width <= 1), ``2`` (max
        iterations exceeded / unbracketed), ``3`` (clamped step hit bracket),
        ``4`` (low rail hit > 4 times), or ``5`` (high rail hit > 4 times).
    """
    dac_ptr_val = c_int16(dac_init)
    slope = float(slope_init)
    restarted = 0
    max_iter = 0x23  # 35 (1018:009b)

    # Initial min_dac (1018:012a..0172)
    if action_code in (0x10E6, 0x10E9):
        min_dac = c_int16(dac_ptr_val * 0.5)
    elif action_code in (0x10E7, 0x10E8):
        min_dac = c_int16(dac_ptr_val * 0.95)
    else:
        min_dac = 0

    # Initial max_dac (1018:0172..01e0)
    if action_code == 0x10E5:
        min_dac = c_int16(dac_ptr_val - 15)
        max_dac = c_int16(dac_ptr_val + 15)
    elif action_code in (0x10E6, 0x10E9):
        max_dac = c_int16(dac_ptr_val * 1.5)
    elif action_code in (0x10E7, 0x10E8):
        max_dac = c_int16(dac_ptr_val * 1.05)
    elif 0x10EA <= action_code <= 0x10FB:
        max_dac = 0xFF
    else:
        max_dac = 0xFFF

    lo_dac = min_dac
    hi_dac = max_dac
    span_step = c_div_trunc(max_dac - min_dac, 50)  # 0x32 (1018:01ef)
    init_step = 1 if 1 > span_step else span_step

    prev_dac = dac_ptr_val
    cur_dac = 0
    rail_hits = 0
    iters = 0
    status = 0
    prev_step_int = 0
    y_cur = 0.0
    step = 0.0
    y_hi = UNSET_Y
    y_lo = UNSET_Y

    # 1018:022e..02ba: skip first probe if round_fraction(*meas_ptr, -6) != 0
    if round_fraction(meas_init, -6) != 0.0:
        y_prev = float(meas_init)
    else:
        cur_dac = prev_dac
        y_cur = float(measure_fn(cur_dac))
        y_prev = y_cur

    # 1018:02bc..0319: already within tolerance?
    if math.fabs(y_prev - target) < tol:
        return (prev_dac, slope, y_prev, iters, status)

    # Outer loop covers the single restart jump `jmp 0x31a` at 1018:075c.
    while True:
        # Label 1018:031a: choose first step from current prev_dac / y_prev.
        if slope != 0.0:
            step = (target - y_prev) * slope
            step_dir = c_sign(step)
            if math.fabs(step) > init_step * 10.0:
                step = step_dir * 10.0 * init_step
            if step == 0.0:
                step = 1.0
            if math.fabs(step) < 1.0:
                step = step_dir * 1.0
            if step > 0.0:
                cur_dac = c_int16(c_int16(step + 0.5) + prev_dac)
            elif step < 0.0:
                cur_dac = c_int16(c_int16(step - 0.5) + prev_dac)
            else:
                cur_dac = prev_dac
            if cur_dac > hi_dac or cur_dac < lo_dac:
                cur_dac = c_int16(hi_dac - 1) if cur_dac > hi_dac else c_int16(lo_dac + 1)
                step = float(c_int16(cur_dac - prev_dac))
                step_dir = c_sign(step)
        else:
            # 1018:04af: original reads *param_4 (dac_ptr_val), even on restart.
            if c_int16(dac_ptr_val + init_step) >= hi_dac:
                step = float(init_step) * -1.0
            else:
                step = float(init_step)
            cur_dac = c_int16(c_int16(step) + prev_dac)
            step_dir = c_sign(step)

        prev_step_dir = step_dir
        prev_err_sign = c_sign(target - y_prev)

        # Label 1018:0525: main secant/bracket iteration loop.
        do_restart = False
        while True:
            if iters > max_iter:
                # 1018:0530..075e: probe both endpoints [min_dac, max_dac].
                cur_dac = min_dac
                y_cur = float(measure_fn(cur_dac))
                y_min = y_cur
                cur_dac = max_dac
                y_cur = float(measure_fn(cur_dac))
                y_max = y_cur

                hi_end = y_min if y_min > y_max else y_max
                lo_end = y_min if y_min < y_max else y_max
                if hi_end < target or lo_end > target or restarted != 0:
                    status = 2
                    if lo_dac != min_dac and hi_dac != max_dac:
                        mid = c_div_trunc(lo_dac + hi_dac, 2)
                        cur_dac = c_int16(round_fraction(float(mid), 0))
                else:
                    if math.fabs(target - y_min) < math.fabs(target - y_max):
                        prev_dac = c_int16(min_dac + 1)
                        y_prev = y_min
                        step = float(init_step)
                    else:
                        prev_dac = c_int16(max_dac - 1)
                        y_prev = y_max
                        step = float(init_step) * -1.0
                    iters = c_div_trunc(iters, 2)
                    lo_dac = min_dac
                    hi_dac = max_dac
                    y_hi = UNSET_Y
                    y_lo = UNSET_Y
                    slope = 0.0
                    restarted = 1
                    do_restart = True
                    break

            # Label 1018:075f: evaluate candidate cur_dac.
            y_cur = float(measure_fn(cur_dac))
            cur_err_sign = c_sign(target - y_cur)
            if math.fabs(y_cur - target) < tol:
                return (cur_dac, slope, y_cur, iters, status)

            # 1018:07f6..0cc5: update bracket [lo_dac, hi_dac].
            err_cur = math.fabs(y_cur - target)
            err_prev = math.fabs(y_prev - target)
            if prev_err_sign != cur_err_sign:
                if prev_step_dir == 1:
                    if cur_dac < hi_dac and err_cur <= math.fabs(y_hi - target):
                        hi_dac = cur_dac
                        y_hi = y_cur
                    if prev_dac > lo_dac and err_prev <= math.fabs(y_lo - target):
                        lo_dac = prev_dac
                        y_lo = y_prev
                if prev_step_dir == -1:
                    if prev_dac < hi_dac and err_prev <= math.fabs(y_hi - target):
                        hi_dac = prev_dac
                        y_hi = y_prev
                    if cur_dac > lo_dac and err_cur <= math.fabs(y_lo - target):
                        lo_dac = cur_dac
                        y_lo = y_cur
            elif hi_dac != max_dac and lo_dac != min_dac:
                if err_cur <= err_prev:
                    if prev_step_dir == 1 and cur_dac > lo_dac:
                        err_lo = math.fabs(y_lo - target)
                        if err_cur <= err_lo or math.fabs(y_hi - target) <= err_lo:
                            lo_dac = cur_dac
                            y_lo = y_cur
                    if prev_step_dir == -1 and cur_dac < hi_dac:
                        err_hi = math.fabs(y_hi - target)
                        if err_cur <= err_hi or math.fabs(y_lo - target) <= err_hi:
                            hi_dac = cur_dac
                            y_hi = y_cur
                else:
                    # 1018:0b58..0cc5: original tests err_cur (not err_prev) before
                    # assigning prev_dac / y_prev.
                    if prev_step_dir == -1 and prev_dac > lo_dac:
                        err_lo = math.fabs(y_lo - target)
                        if err_cur <= err_lo or math.fabs(y_hi - target) <= err_lo:
                            lo_dac = prev_dac
                            y_lo = y_prev
                    if prev_step_dir == 1 and prev_dac < hi_dac:
                        err_hi = math.fabs(y_hi - target)
                        if err_cur <= err_hi or math.fabs(y_lo - target) <= err_hi:
                            hi_dac = prev_dac
                            y_hi = y_prev

            # 1018:0cc6..0e54: bracket collapsed to width <= 1?
            if (
                abs(c_int16(hi_dac - cur_dac)) <= 1
                and abs(c_int16(cur_dac - lo_dac)) <= 1
            ) or abs(c_int16(hi_dac - lo_dac)) <= 1:
                eh = math.fabs(y_hi - target)
                el = math.fabs(y_lo - target)
                ec = math.fabs(y_cur - target)
                if eh < el and eh <= ec:
                    y_cur = y_hi
                    cur_dac = hi_dac
                elif el < eh and el <= ec:
                    y_cur = y_lo
                    cur_dac = lo_dac
                status = 1

            # 1018:0e54
            if status != 0:
                return (cur_dac, slope, y_cur, iters, status)

            # 1018:0e5d..1038: compute next_dac
            if c_int16(hi_dac - lo_dac) == 2:
                next_dac = c_int16(lo_dac + 1)
                step = float(c_int16(next_dac - cur_dac))
                step_dir = c_sign(step)
            else:
                dy = y_cur - y_prev
                if math.fabs(dy) == 0.0:
                    step = 2.0 * step
                else:
                    slope = float(c_int16(cur_dac - prev_dac)) / dy
                    step = (target - y_cur) * slope
                step_dir = c_sign(step)
                if math.fabs(step) > init_step * 10.0:
                    step = step_dir * 10.0 * init_step
                    if float(c_int16(-prev_step_int)) == step:
                        step = 2.0 * step
                if math.fabs(step) < 1.0:
                    step = step_dir * 1.0
                if step > 0.0:
                    next_dac = c_int16(c_int16(step + 0.5) + cur_dac)
                elif step < 0.0:
                    next_dac = c_int16(c_int16(step - 0.5) + cur_dac)
                else:
                    next_dac = cur_dac

            # 1018:1038..10f9: clamp next_dac inside (lo_dac, hi_dac)
            if next_dac >= hi_dac or next_dac <= lo_dac:
                if hi_dac != max_dac and lo_dac != min_dac:
                    next_dac = c_int16(c_int16(hi_dac + lo_dac) / 2.0 + 0.5)
                else:
                    next_dac = (
                        c_int16(hi_dac - 1) if next_dac >= hi_dac else c_int16(lo_dac + 1)
                    )
                step = float(c_int16(next_dac - cur_dac))
                if step == 0.0:
                    if c_int16(cur_dac + 1) < hi_dac:
                        step = 1.0
                    elif c_int16(cur_dac - 1) > lo_dac:
                        step = -1.0
                    next_dac = c_int16(float(cur_dac) + step)
                step_dir = c_sign(step)

            # 1018:10f9..1141: rail / bracket termination checks
            if next_dac >= hi_dac or next_dac <= lo_dac:
                status = 3
            if c_int16(min_dac + 1) >= next_dac:
                rail_hits += 1
                if rail_hits > 4:
                    status = 4
            if c_int16(max_dac - 1) <= next_dac:
                rail_hits += 1
                if rail_hits > 4:
                    status = 5
            if status != 0:
                return (cur_dac, slope, y_cur, iters, status)

            # 1018:1141..116c: advance iteration
            iters += 1
            prev_dac = cur_dac
            y_prev = y_cur
            cur_dac = next_dac
            prev_err_sign = cur_err_sign
            prev_step_dir = step_dir
            prev_step_int = c_int16(step)

        if not do_restart:
            return (cur_dac, slope, y_cur, iters, status)
