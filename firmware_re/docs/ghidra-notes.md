# Ghidra setup and tooling defects

Memory blocks, MC68332 register labels, reanalysis results, analyzer defects, and xref-method corrections.


## Arithmetic helper chain — Ghidra mis-boundaries, NOT a RAM library (corrected)
An earlier draft of this section claimed the float helpers resolved to a RAM-resident library outside the image. **That was wrong.** Verified: byte-scan finds **zero** occurrences of `0x013e286e` or `0x013e3244` anywhere in `firmware/main_b0386.bin`, so those `func_0x...` renderings are bogus, not real call targets.
Real situation: Ghidra's function boundaries in the math library at ~0xBE22xx–0xBE23xx are wrong, so the decompiler prints a target that lands *mid-function* in the previous routine. Proof: `0xBE2308` is not a function start — disassembly of `FUN_00be22F6` (0xBE22F6, `link.w` + `movem.l {D2-D7},-(SP)` register-save stub) contains `move.l A2,(A4)` at exactly 0xBE2308.
**Refinement:** `FUN_00bdff8a` (0xBDFF8A) disassembles as a stack-pushing wrapper — `move.l A6,-(SP) / movea.l SP,A6 / adda.l #0,SP / move.l (0x14,A6),-(SP) / move.l (0x10,A6),-(SP)` — and Ghidra truncates it at 18 bytes, before its call. So `0xBE2308` is best read as an **alternate entry point into a single multi-entry Motorola math routine** (entry points at different offsets inside one body, standard for these libraries), *not* a separate function and *not* out-of-image. Leaf arithmetic is ordinary in-image ROM.
So the leaf primitives of the DAC-code math are ordinary in-image ROM code in that library region, just mis-framed by the analyzer. **Correcting the record:** the *formula* remains documented (`(8000 - x)` → `FUN_00b78844` → `*0xfff + 5000` → `/10000`, clamped 0–0xfff) and is fully in-image; only exact leaf rounding is imprecise until those library boundaries are repaired. `FUN_00b78844` (230 B) is real inline table code: fixed-point reciprocal using `DAT_00b78988` (16-bit coeffs), `DAT_00b7893c` (32-bit coeffs), `DAT_00b78978`/`DAT_00b78979` (exponent bytes), saturating to `0x7fffffff` above `0x48e8`, with 0→1 and negatives→0.
Next concrete step if resumed: fix the mis-framed math-library boundaries around 0xBE22A0–0xBE2310 (create correct function starts), then re-decompile `FUN_00bdff8a` / `FUN_00be00fa` / `FUN_00be00e8`.


## Memory map added by hand (replaces mc68332_defs.py, which cannot run)
`GHIDRA_MCP_ALLOW_SCRIPTS` is empty and `run_script_inline` returns "Script execution disabled", so the Jython register script is unusable through this bridge. Equivalent map created with `create_memory_block` instead:
- **CPU_BOARD_APERTURE** 0x700000–0x7FFFE3, rw, volatile, uninitialized (sized to stop below the ROM at 0x7FFFE4).
- **RAM_GLOBALS** 0x000000–0x3FFFFF, rw, uninitialized (holds `_DAT_00362c2c` MG_SYNTH, `_DAT_00362c38` MG_YO, `_DAT_003651dc` ABUS mgr, `_DAT_00363e24` option cfg, `_DAT_00362bf4` tuning lookup).
- **Effect**: previously these addresses were unmapped, which is exactly why ABUS/MMIO targets printed as raw computed numbers. After mapping, `CheckSynthUnlockStatus @0x96C04A` now also exposes **`DAT_00700C00`** — a CPU-board status byte whose low 4 bits drive "Power supply self test failure" posts via `FUN_009c368a` — and the full 3-way model branch (option `+0xbc` == 0 / 1 / 2; MG_YO bit **0x100000** → 521 only in the `==1` branch; IQM `_362c40` via `FUN_00982c82` bit 0x800000 in `==2`).
- **Resolved**: the `0x982C94` discrepancy was a wrong rename by me, not a decode problem. Getter = `GetAbusStatusWord @0x982C82`; setter = `SetAbusStatusBit @0x982C94`. Both disassemblies quoted in the ledger section.
- **CPU32 validation**: user switched language to `68000:BE:32:CPU32`. `WriteMmioRegisterWindow @0xBE2FFE` disassembles identically (`link.w`/3×`move.l -(SP)`/`jsr 0xbe3260.l`/`unlk`/`rts`), so the write-chain finding is variant-independent.


## MC68332 register map added to project (labels verified vs datasheet)
`mc68332_defs.py` could not run (`GHIDRA_MCP_ALLOW_SCRIPTS` empty; `run_script_inline` → "Script execution disabled"), so the map was built with native tools: block **MC68332_INTERNAL_MODULES** 0xFFF000–0xFFFFFF (rw, volatile, uninitialized) + **92 labels** via `create_label`.
- **Mapping = $FFFxxx (MM=1)**, deduced: ROM occupies 0x7FFFE4–0xBEE97B, which overlaps the $7FF000–$7FFFFF aperture, so internal modules cannot live there. Confirmed by firmware constants: `QSMCR` 0xFFFC00 (12×), `QSPI_RR` 0xFFFD00 (10×), `SIMCR` 0xFFFA00 (6×), `SCCR0`/`QSPI_TR`/`QSPI_CR`/`SPSR`/`TPUMCR` also referenced.
- **Datasheet is internally inconsistent** — its two-column summary table lists SIMCR `$YFFA02`/SYPCR `$YFFA42`, while the per-register chapter (authoritative) says SIMCR `$YFFA00`, SIMTR `$YFFA02`, SYNCR `$YFFA04`, SYPCR `$YFFA21`, QSMCR `$YFFC00`, QILR `$YFFC04`, QIVR `$YFFC05`, SCCR0 `$YFFC08`, SCCR1 `$YFFC0A`, SCSR `$YFFC0C`, SCDR `$YFFC0E`, SPSR `$YFFC1F`, TPUMCR `$YFFE00`, TRAMBAR `$YFFB04`. The 92 labels follow the chapter values (matches `mc68332regs.csv`). Do not trust the summary table.
- `create_label` reports snake_case naming-gate warnings for all-caps mnemonics; writes still land (`labels_created:92, labels_failed:0`).


## Tooling fix: `xref` group was never loaded (2026-12-01)
`get_xrefs_to` exists in Ghidra MCP tool group `xref` and had to be enabled with
`load_tool_group("xref")`. Every earlier "zero xrefs" conclusion in this file came from lexical
string search or raw byte scans, **not** from the xref API. Raw scans cannot see base-relative
(`pea -0x3dd(PC)`, `movea.l (disp,A3)`) references, which is how this firmware addresses its
strings. Re-run the important ones through `get_xrefs_to` before reusing them.


## xref API recheck of prior zero-xref claims (2026-12-01)
Re-run through `get_xrefs_to` (real API, not byte scan):
- ABUS node-name enum strings confirmed still zero-xref: `SMP_VCO_TUNE` 0x8A909A,
  `SMP_VCO_BIAS` 0x8A908C, `SYNTH_TUNE` 0x8A93A1, `SYNTH_LOOP` 0x8A9395, `YO_PLL_DRVR` 0x8A9058,
  `YO_FM_DRVR` 0x8A9065, `YO_PRETUNE` 0x8A904C, `SMP_YO_PHSLK` 0x8A90C4. They are dictionary data.
- FM DAC field descs 0x98FC78 / 0x98FC7C / 0x990A02 / 0x990A0E have refs from
  `InitializeSynthDriver` and `RegisterSynthDriverDevices` only � construction sites, still no
  runtime writer. That earlier conclusion holds.


## Analyzer defect found: `FUN_00bbedb2` was flagged `noreturn` but returns (2026-12-01, saved)
`FUN_00bbedb2 @0xBBEDB2` disassembles to a linear-congruential random generator ending in `rts`:
```
link.w A6,0x0
movea.l (0x003644e4).l, A0
move.w  (0x1e,A0), D0w        ; seed
ext.l   D0
muls.l  (0x8,A6), D0          ; * argument
addi.l  #0x3e7, D0            ; + 999
mulu.l  #0x10624dd3, D0-D1    ; 64-bit scale
lsr.l   #0x6, D0
unlk A6 / rts
```
Its Ghidra signature was `noreturn`, which truncated every caller at its call site. Cleared with
`set_function_no_return no_return=false` and renamed **GetScaledRandomValue**. Renames preserved;
program saved (modification_number advanced 247 -> 275, so the analyzer re-ran affected callers).

Effect on `DispatchSynthServiceCall @0x800DF2`: `clear_flow_and_repair` dry-run then reported
`noreturn_call_boundaries_in_seed: []` and zero instruction delta, and delete + recreate still yields
a 62-byte body ending at 0x800E2F. So the remaining truncation is **not** the no-return flag;
`create_function` does not re-run flow into already-disassembled territory. Only a full `reanalyze`
would extend it, which churns all 19883 functions � not done. The body content is nevertheless
recovered and documented above by direct disassembly.

Side effect to keep in mind: any other function whose body ends right after a
`bsr.l 0x00bbedb2` may now analyse correctly on a future re-run, and earlier notes in this file that
say "error path calls FUN_00bbedb2(code) (does not return)" are wrong � that call returns a scaled
random value.


## Full reanalyze run � result (2026-12-01, saved)
User authorised a full `reanalyze`. `mcp reanalyze` timed out client-side but completed server-side;
`analysis_status` then reported `analyzing: false, analyzed: true`, function_count **19883 -> 20010**
(+127). All renames survived; `GetScaledRandomValue @0xBBEDB2` now carries **87** xrefs, which is why
the count moved � clearing that bogus `noreturn` flag let the analyzer extend 87 call sites.
`InterpolateCalValueByFrequency @0xA88460` xref_count 9.

What did **not** change: `DispatchSynthServiceCall @0x800DF2` is still 62 bytes ending 0x800E2F, and
no function covers 0x800E30-0x8013D1. The cut is `thunk_EXT_FUN_00bc4546 @0xBBEE82` (external, no
body, flagged `noreturn`), which reanalysis cannot resolve. Confirmed conclusion: the operator
frequency-entry chain above the generic trampoline is not recoverable statically; only the external OS
symbol table with correct return semantics, or a dynamic trace with the instrument boot ROM, can
extend it. Do not re-run reanalyze for this purpose.

Tooling note: `find_functions name_pattern` is substring by default � a `|` alternation returns zero
matches unless `regex: true` is passed. Verified names with regex and got 10/10.

## Renames added 2026-12-04 (H_PRESET_EN ledger work)

All additive; program saved after the batch.

| VA | new name | role |
|---|---|---|
| `0x99FE16` | `ApplyLatchDescriptorField` | device method that hands descriptor bytes +2/+1 to vtable `+0x34`; only descriptor consumer found outside the mask builder |
| `0x99FDC6` | `ConstructAbusGroupControl` | constructor of the group control (vtable `DAT_0099fe6c`) used by the sampler group object |
| `0x99F478` | `FindRegisteredLatchByName` | name→object lookup behind the DIAG latch route |

**These renames were reverted in the same session** because the ledger's goal forbids renaming existing
symbols. Current state, checked after the save: `0x99F478` = `FUN_0099f478` (revision token
`1796427437655:acc655e8:11`, `unsaved_changes: false`), `0x99FE16` = `FUN_0099fe16`,
`0x99FDC6` = `FUN_0099fdc6`. Net effect on the database: no symbol renamed or deleted.

What the three do, recorded here instead of in the database:
`0x99FE16` hands descriptor bytes +2/+1 to device vtable `+0x34`; `0x99FDC6` constructs the group control
(vtable `DAT_0099fe6c`); `0x99F478` is the name→object lookup behind the DIAG latch route.

Not labelled: `0x99F1CA` (mid-instruction; the `0x99F1B8` mask question in O6 of the ledger must be
settled first, then a comment belongs there).

## Second pass, 2026-12-05: renames kept (operator lifted the no-rename constraint)

The operator asked for every function, parameter and local on these paths to be named, so this pass writes
and saves. Current names (program saved once at the end of the batch):

| VA | name | role |
|---|---|---|
| `0x9DD248` | `PackAbusFrameWord` | frame = multiplier \| 0x8000 \| band<<6; bits 6/7 = band bits 0/1 |
| `0x9DD2AA` | `EncodeSamplerTuneWord` | GP2 word = (-v & 0xF) \| 0x880 \| sel<<4 |
| `0x9DD1F6` | `WriteSamplerDefaultChannelWords` | start-up GP1 = 0x80E0, GP2 = 0x888 |
| `0x9DD358` | `RefreshLatchFromBus` | GP1 rewritten from a bus read-back |
| `0x9DD3D8` | `WriteSamplerTuneFramePair` | computes both frames, calls the pair writer |
| `0x9DD418` | `WriteSamplerGp1Gp2Pair` | stores +0x14/+0x18, mid-entry call for GP1 only |
| `0x99F1B8` | `SetLatchMaskedValue` | masked write; `0x99F1CA` mid-entry skips mask and cache |
| `0x99F102` | `InitializeLatchHwObject` | +0x20 mask from descriptor[1]; registers by name |
| `0x99F478` | `FindRegisteredLatchByName` | first name match wins; sets `DAT_003634f8` |
| `0x99F4E4` | `WriteRegisteredLatchObject` | DIAG write leaf |
| `0x97AF5A` | `SelectDiagLatchByName` | `DIAG:LATCH:SEL` handler |
| `0x97AF6C` | `WriteDiagLatchValue` | `DIAG:LATCH:VAL` handler |
| `0x9F1152` | `HandleDiagLatchValueCommand` | DIAG command dispatch |
| `0x9A0FEE` | `ConstructSamplerChannelLatch` | per-channel latch ctor (was `CreateAbusMainGroupControl`) |
| `0x99FDC6` | `ConstructLatchGroupControl` | group-control ctor (was `ConstructAbusGroupControl`) |
| `0x99FCBA` | `ConstructLatchGroupBase` | group-control base ctor |
| `0xA8C284` | `BuildYOSynthSweepTables` | precomputes frames for a sweep table |
| `0xA8C8CE` | `ComputeYOSynthSweepPoint` | one sweep point from the five cal rows |
| `0xA8C978` | `ApplyYoCalibrationToSamplerAndDriver` | cal-interpolated GP1 + YO driver word |
| `0xA8C9D6` | `WriteSamplerTuneFromCal` | per-frequency tune writer |
| `0xA8CA8E` | `SetYOSynthSlopeDac` | vtable entry above the tune writer |
| `0xA8D3EC` | `ReadSamplerTuningCalFields` | five cal outputs per frequency |
| `0xA8D448` | `ComputeMultiplierFromBandWidth` | multiplier count from (f - edge)/width, band field as sign |
| `0xA8DE82` | `LoadSamplerTuningCalTables` | cal ids 0xc2..0xc6 into the synth object |

Parameter names: `PackAbusFrameWord` (`multiplierWord`, `bandField`), `WriteSamplerGp1Gp2Pair`
(`samplerObject`, `gp1Frame`, `gp2Frame`), `SetLatchMaskedValue` (`latchObject`, `fieldValue`),
`ReadSamplerTuningCalFields` (`synthObject`, `freqHi`, `freqLo`, `outHarmonic`, `outPrescaler`,
`outBandField`, `outMinIfPair`).

Comments placed: `0x99F126` (mask derivation, measured mismatch), `0x99F1C8`/`0x99F1CA` (masked vs
mid-instruction entry), `0x9DD20A` (start-up 0x80E0), `0x9DD250`/`0x9DD252` (bits 6/7 and the 0x8000
constant), `0x9DD43C` (mid-entry call), `0xA8DF1E` (obj+0x2e8 = `_BAND`).

Reports and notes must use these names, not the bare addresses.

## Cal float converter (2026-12-05)

`0xBE27CC` was named `ConvertCalFloatToInt` while trying to decode the `_BAND` rows, then the claim was
withdrawn: the cal-load path calls `Convert48BitToInt` (`0xBE00FA`), which is `jsr $BE22B2 / unlk / rts`,
and `0xBE22B2` decodes to an invalid instruction in the shipped bytes. The name stays only as a note that
this region is the float library; the conversion is **not** traced and the `_BAND` encoding is **not**
decoded. See `notes/cal-data.md`.
