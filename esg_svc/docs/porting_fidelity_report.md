# Porting fidelity report: APRETUNE, PSAMYO, PFRACN

Verified against the shipped 16-bit NE binaries in `../HP_SVC/` (read-only):

* `HP_SVC/ESG_APDP/Adj/apretune.dll` + `DP/apretune.000` (data group seg 6 = `1028`)
* `HP_SVC/ESG_APDP/Perf/PSAMYO.DLL` + `DP/psamyo.000` (data group seg 7 = `1030`)
* `HP_SVC/ESG_APDP/Perf/pfracn.dll` + `DP/pfracn.000` (data group seg 7 = `1030`)
* `HP_SVC/DRIVERS/drv4400B.dll` (used by `E4423B..E4437B` per `devices.ini`)
* `HP_SVC/DRIVERS/drv53131.dll` (HP 53131A/53132A Universal Counter)
* `HP_SVC/BIN/test_lib.dll`

Address notation: `paragraph:offset`, where `paragraph = 0x1000 + (seg - 1) * 8`
(code segments `1008` = seg 2, `1010` = seg 3, `1018` = seg 4).

This report replaces an earlier draft that contained misidentifications of
`DRV4400B.dll` / `drv53131.dll` token handlers, `libRangeTest`, `CPU_P10V_REF`,
and IEEE floats in `PSAMYO.DLL`.

---

## 1. What "Pretune Calibration" (`APRETUNE.DLL`) calibrates and writes

### 1.1 Calibrated quantities

`APRETUNE.DLL` (`TSMEASURE` at `1008:00c1`, dispatch ladder `1008:098e..0b1f`,
var `1028:6dfc`) calibrates the linear **YIG Oscillator (YO) pretune curve** by
solving for the settled 12-bit `MG_YO: PRETUNE_DAC` (`0x1100`, range `0..4095`)
code at two YO frequencies:

* `f0 = 4502.0` MHz (`1028:11fc`, programmed at `4502 / 8 = 562.75 MHz`)
* `f1 = 7500.0` MHz (`1028:1204`, programmed at `7500 / 8 = 937.5 MHz`)
* Prescale constant: `8.0f` (`1028:1319`)

At each frequency, a two-stage secant/bracket solver (`FUN_1018_007b`,
`1018:007b..11ba`) runs:

1. **Coarse stage (`0x10e4`)**: sweeps `MG_YO: PRETUNE_DAC` within `[0, 4095]`,
   waits 50 ms after each write, and reads RF OUT frequency on HP 53131A/53132A
   Channel 3 (`READ:FREQ?`, divided by `1e6` to MHz) until within `±0.001` MHz
   (`1028:1296`) of `f / 8`, locking onto the correct sampler comb tooth.
2. **Fine stage (`0x10e5`)**: sweeps `MG_YO: PRETUNE_DAC` within
   `[dac - 15, dac + 15]`, waits 50 ms after each write, and reads the DUT's
   internal ABUS node `SMP_YO_PHSLK` (`DIAG:BLOC:ABUS:AVER? 1024,20` via
   `0xd02b(" ")`) until within `±0.1` V (`1028:131d`) of `0.0` V.

From settled DAC codes `c0`, `c1`, `APRETUNE.DLL` fits two constants rounded
through `FUN_1018_4da0` (`round_fraction`, which adds `+0.5 / 10^|n|` before
truncation toward zero even when `x < 0`):

```text
YO_OFFSET = round_fraction((c0 * f1 - c1 * f0) / (f1 - f0), 0)          ; 1008:0563..058e
YO_GAIN   = round_fraction(((c1 - c0) * 2.44140625) / (f1 - f0), 6)     ; 1008:05b2..05d6
```

where `2.44140625 = 2500 / 1024` (`1028:1325`). Pass/fail checks inside
`PRETUNE_CAL` (`1008:0640..0689`) compare against hard-coded bounds:
`YO_OFFSET` in `[-100.0, 100.0]` (`1028:1329`/`1331`) and `YO_GAIN` in
`[-1.05, 1.05]` (`1028:1335`/`133d`), returning `1.0` (pass) or `0.0` (fail).

### 1.2 Exact memory destinations and memory-modifying commands

1. **Persistent NV calibration memory (EEPROM) — Record `190` (`0xbe`), 10 doubles**
   * `DRV4400B.dll` descriptor table `1020:12f2[169]`: `max_len=10`,
     `lo=-250.0`, `hi=250.0`, `default=1.0`. Violations raise `0x4000` (length)
     or `0x4001` (value range) *before* sending any SCPI write.
   * Read-modify-write preserves elements `[2..9]` verbatim and updates only
     `[0] = YO_OFFSET` and `[1] = YO_GAIN`.
   * Read (`APRETUNE 1008:03e2`, token `0x008a`, `DRV4400B 1010:3e78`):
     `SERV:PRODUCTION:CAL? 190,0` .. `SERV:PRODUCTION:CAL? 190,9`
   * Write (`APRETUNE 1008:062d`, token `0x0089` — executed inside `case 2`
     `PRETUNE_CAL` **before** checking `[-100, 100]` / `[-1.05, 1.05]`;
     `case 7` `STORE` at `1008:091c` is an empty no-op):
     * `SERV:PRODUCTION:CAL:BEGIN;` (`DRV4400B 1010:47dd`)
     * `SERV:PRODUCTION:CAL 190,<i>,<val:.6f>;` for `i = 0..9` (`DRV4400B 1010:481e`)
     * `SERV:PRODUCTION:CAL:END;` (`DRV4400B 1010:485f`)
     * `SERV:PRODUCTION:CAL:STORE 190;` (`DRV4400B 1010:4889`)
2. **Firmware power-up preset / reboot** (token `0x0088`, `DRV4400B 1010:81ad`):
   * `SERV:PRODUCTION:PUP` (sent in `HOOKUP` `1008:0285` and post-store
     `1008:06ea` to reload NV calibration constants into active firmware RAM;
     waits 3 s, polls `*IDN?` + `SYST:ERR?` up to 400×).
3. **Volatile internal ABUS ADC offset zero-cal in RAM** (token `0xd00c`, `HOOKUP` `1008:0365`):
   * `DIAG:BLOC:ABUS CPU_ACOM;` (`DRV4400B 1010:7db7`), wait 50 ms
   * `DIAG:BLOC:ABUS:CAL 1024,20` (`DRV4400B 1010:7dfe`)
4. **Volatile hardware DAC latch register** (`1010:1d3d`, two separate `0x0081` calls,
   each pre-draining `SYST:ERR?` when `1020:3df6 == 0`):
   * `DIAG:LATCH:SEL "MG_YO: PRETUNE_DAC";` (`APRETUNE 1010:1dee`)
   * `DIAG:LATCH:VAL <dac>;` (`APRETUNE 1010:1e1e`) + 50 ms settle
5. **Volatile instrument state / ABUS mux**:
   * `SYST:PON:TYPE PRESET`, `SYST:PRES:TYPE NORMAL`, `*rst`,
     `FREQ %10.10lf MHZ`, `POWER:ATT:AUTO 1`, `:POWER:AMPL %lf ` (trailing
     space), `:SOUR:{AM1,AM2,FM1,FM2,PM1,PM2}:STAT 0`, `SOUR:AM:WID:STAT OFF`,
     `:SOUR:LFO:STATE OFF`, `:SOUR:DM:STAT OFF`, `PULM:STAT 0`,
     `SOUR:POW:ALC:STAT ON`, `OUTPUT 1`, `SOUR:BURS:STAT OFF` (digital models
     only), `FREQ:SYNT 2` (if `cal[165,20]==0`), `DIAG:BLOC:LNF:AUTO OFF` (when
     mode `"CAL"` and `cal[165,20]==1 || TAB!=0`), `DIAG:BLOC:ABUS SMP_YO_PHSLK`,
     `DIAG:BLOC:ABUS CPU_P10V_REF;`.
6. **Host DLL globals**:
   * `1028:6e32` (`YO_OFFSET`, init `9999.99`), `1028:6e2a` (`YO_GAIN`, init
     `9999.99`), `1028:6e3a` (`last_freq`, init `DBL_MAX`).

---

## 2. Corrections to earlier draft claims

| Earlier false claim | Verified binary reality |
|---|---|
| Tokens `0x88`, `0xd00c`, `0xd00d` unresolved | Plain handlers inside `DRV4400B.dll` (`1010:8122`, `1010:7d90`, `1010:800a`) |
| `0x89`/`0x8a` wrap `libCalInfo`/`libCalRead` | They call `DRV4400B.dll` `MSG_STORE_CAL_DATA` (`1010:47dd`) / `RETRIEVE_CAL_DATA` (`1010:3e78`) |
| `DAT_1028_162a` is a store callback | `libRangeTest` (`test_lib.dll 1008:2538`) |
| `"1024, 20, CPU_P10V_REF"` is a DAC write | `0xd02b` ABUS ADC read (1024 averages, 20 ms settle) |
| `0xf00a` with arg `3` is gate count 3 | `:FUNC 'FREQ 3'` (Channel 3) in `drv53131.dll` (`1008:1a3e`) |
| `"CAL"` is sent as a SCPI command | Compared internally via `_stricmp` inside `preset_dut` (`1010:3d7a`/`3f38`) to gate `DIAG:BLOC:LNF:AUTO OFF` |
| `PSAMYO` `DAT_1030_0540` is string `"<MSPS"` | IEEE 754 `float32 = 9999.0` sentinel |
| `PSAMYO` `1030:0874` unknown (`10` vs `20`) | IEEE 754 `float32 = 20.0` (`20 * log10(|v / ref|) + nom_db`) |
| `:POW:ATT 0dB` and `:COUP ` are emitted preambles | Zero far relocations and zero near callers in `APRETUNE.DLL`, `PSAMYO.DLL`, and `PFRACN.DLL` (dead library helpers) |

---

## 3. Porting quality verdicts (pre-fix vs. post-fix)

| Procedure | DLL | Pre-fix verdict | Post-fix status |
|---|---|---|---|
| Sampler/YO Driver Check | `PSAMYO.DLL` | **NOT identical** (stub with fake preamble, false DVM `required_ete`, omitted ABUS/DAC/preset/PUP/retry, unimplemented `FM_ATTEN`) | **1-to-1 ported** in `esg_svc/procedures/psamyo.py` |
| Frac-N Check | `PFRACN.DLL` | **NOT identical** (stub with fake preamble, false DVM `required_ete`, missing `20/63` divider `3.15x` scale, omitted `F/2` non-volatile Xicor E-pot EEPROM trim, omitted DAC/freq/PUP/retry) | **1-to-1 ported** in `esg_svc/procedures/pfracn.py` |
| Pretune Calibration | `APRETUNE.DLL` | **NOT identical** (stub with fake preamble, false DVM `required_ete`, omitted counter & ABUS & 2-stage solver & record `190` read/write & post-store PUP, banker's rounding) | **1-to-1 ported** in `esg_svc/procedures/adj_source.py` + `solver.py` + `counter_driver.py` |

### Notable non-volatile side effect in `PFRACN`

Despite being filed under `Test.ini` (performance tests), `PFRACN.DLL` `case 4`
(`F/2`, `FUN_1008_0ae4`) modifies a **non-volatile Xicor E-pot EEPROM** whenever
corrected `SYNTH_F_2` falls outside the board-revision window (`(3.0, 4.5)` V
for `A0110`, `(2.6, 4.0)` V otherwise) by pulsing `MG_SYNTH: INCREMENT`
(`0x1111`), setting direction `MG_SYNTH: UP_DOWN` (`0x1112`), and toggling
`MG_SYNTH: L_SELECT_E_POT` (`0x1113`: `1 -> 0` with `INCREMENT = 1`). It then returns the
**unrounded raw** `SYNTH_F_2` voltage (`pfracn.000` limits `0.7..1.5` Vdc are
raw, whereas `VCO_VTUNE` limits `3.0..23.2` Vdc are corrected by `1 / (20/63) = 3.15x`).

### Preserved original quirks

* `round_fraction` (`1018:4da0`) adds `+0.5 / 10^|n|` even for negative numbers.
* `APRETUNE.DLL` does not reset `meas_freq` (`[bp-0x2c]`) or `slope`
  (`[bp-0x24]`) between `4502` MHz and `7500` MHz inside `PRETUNE_CAL`.
* `APRETUNE.DLL` writes and stores record `190` *before* checking
  `[-100, 100]` / `[-1.05, 1.05]`, and discards `CPU_P10V_REF` readings without
  bounds checking.
* `DRV4400B.dll` `0xd01a..0xd021` (`modsys_off_for_abus`) emits `:SOUR:AM1:STAT off`
  with a leading colon and `SOUR:{AM2,FM1,FM2,PM1,PM2}:STAT off` without one.
* `PSAMYO.DLL` `MODE_B_YO_LOCK` restores Mode A frequency and DAC twice.
* `PSAMYO.DLL` and `PFRACN.DLL` use strict `ll < v < ul` for retry prompting
  (11 and 100 attempts respectively) vs. inclusive `ll <= v <= ul` in `libRangeTest`.
* `PFRACN.DLL` `F/2` aborts (`0x805`) specifically on `steps == 32` (`0x20`).
