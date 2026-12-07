# Function ledger

VA to name to role tables. VA = file offset + 0x7FFFE4 for firmware/main_b0386.bin.


## Function ledger (Ghidra E4425B base 0x7FFFE4; VA=file+0x7FFFE4; renamed in DB)
### ABUS device/latch layer (abus-layer)
- **InitAbusDeviceObjects @0x96D184** builds ABUS device table; handles MG_SYNTH@_00362c2c, MG_YO@_00362c38, MG_SMP@_00362c3c, OUTPUT@_00362c30, reference@_00362c34, cpu_latch@_00362c50, IQM@_00362c40. ABUS mgr obj _DAT_003651dc (vtable+0x14 create-sub id 0x24..0x38); option obj _DAT_00363e24+0x9e4 (vtable+0x124 has-option). YO:ABUS base=FUN_008003e2(0)+0x200.
- Factories renamed: **CreateAbusMainGroupControl @0x9A0FEE**, **CreateAbusLatchDevice @0x99F86E**, **CreateAbusControlDevice @0x99F6E2**, **CreateAbusMmrcDevice @0x99D7BC**, **CreateAbusDummyDevice @0x99D860**, **CreateAbusSelectionDevice @0x9A1582**.
- ABUS write path (DATA/CLK/LATCH): recovered to `Latch_HwObj`/`Ser_Latch_HwObj`/`Ser_SBRC_HwObj` vtables (see "ABUS hardware-object (HwObj) class layer"). Leaf pin-toggle still open. Sweep DAC fns: FUN_0096dc80, FUN_0096c666.
### YO/pretune (pretune)
- MG_YO dev _00362c38; users: **InitializeAbusYoChannels @0x9DED1E** (was FUN_009ded1e) registers 8 YO ABUS sub-channels via CreateAbusMainGroupControl@0x9A0FEE into YO dev A3+0x00..0x18 (ch names @0x9901e0/1e4/1ec/1f0/1f4/1f8/1fc; ctrl-dat 0x990d3e/4a/56/62) = pretune/pll_drvr/fm_drvr/... channels. **GetAbusYoDevice @0x9DEB04**. Other MG_YO user FUN_0096c04a. Final mgr FUN_009dcf82.
- Pretune DAC field write primitive recovered: **SetLatchMaskedValue @0x99F1B8** (mask from **InitializeLatchHwObject @0x99F102**) on the `YO: PRETUNE_DAC` channel object (registered **FUN_009DF036**, name @0x9DEFD0). YO driver DAC code from cal: **SetYoDriverDacCodeFromCal @0x9DCFE8** (cal entry 0xBE). Word encoders **EncodeYoDriverWord @0x9DD248**, **EncodeSamplerTuneWord @0x9DD2AA**. NOTE: "pretune kick" assert/release naming was withdrawn — those two fns are `SetSamplerField2C`/`ClearSamplerField2C` on `Sampler_State_HwObj` (see correction section).
### Synth writer (freq-ctrl, pending)
- MG_SYNTH dev _00362c2c: **InitializeAbusSynthRegisters @0x96FF88** (was FUN_0096ff88) registers full Frac-N/synth ABUS register set: sweep start/stop/step-delta (F_low/mid/high_16 + N group via FUN_00a85b1e), phase_adjust_strobe(FUN_00a85dc2), config_register, prescaler_register, quiet_time_register, run_control_register, load_CW_freq_strobe_register, sweep_status/run_pause/read_reset, step_sweep_strobe, mod_test_data, diag_config/data, ext_sig_ctrl, filter_coef/timer/status, parallel_output, spur_elimination_register (writable=FUN_009a00ce, rw=FUN_00a855b6, strobe=FUN_00a85dc2, group=FUN_00a86348). Writers: FUN_00972148, FUN_0097129e; init FUN_0096c04a/FUN_0096bed8.
- **InitializeSynthDriver @0x972148** (was FUN_00972148) assembles Migen_Synth (FUN_00a8b11c id 0x412): MG_SYNTH objects LPF_SELECT, DIVIDER_CONTROL, DIVIDER_MODULUS (Frac-N P/N), L_HIGH_POUT, H_DIVIDER_PWR_ON/ENABLE, MOD_CONTROL, L_FM, L_01/1/10MHZ_PM, EE_POT_CONTROL, UP_DOWN, INCREMENT, synth_gain_control, SDFM_in_band_gain, synth_FM_out_band_level_DAC + synth_FM_in_band_offset_DAC (FM DACs), L_FM_OFF/L_SD_OFF, L_WIDELBW, mod_deviation_register, L_POS_PHASE_INCR, **synth_unlock_ctrl** (FUN_0099ff0e), Paren_Frac_N_control (FUN_00a8689e). Loads cal: PM_cal/PM_COUPLING_FILE, FM_SENS_KV_FREQ/PATH/MULT/ATTN_FILE, FM_DB_ATTN_FILE, FM_DCFM_CAL_FILE (cal-file obj FUN_009a06f6 + file mgr _DAT_00362ca2/+0x3c). Reg writers: FUN_009a00ce(w), FUN_00a855b6(rw), FUN_00a85b1e(group), FUN_00a85dc2(strobe), FUN_009a11a4(dac/cal). Per-freq N/fif arithmetic recovered: **CalculateFracNDividerWords @0xA86DD6** + **SetFracNDividerValues @0xA87814** (see "Frac-N divider compute"). Frequency->N/fif + 12-bit DAC-code producer recovered: **CalculateSynthTuningForFrequency @0xA894BC** (see "Per-frequency tuning solver").
### Unlock/521 path (fm-lock) — CODE
- **PollAbusUnlockStatus @0x96C358** — zero static callers ⇒ registered via task/vtable, not called directly. Sole caller of `CheckSynthUnlockStatus @0x96C04A`; siblings `FUN_0096c2a0` and `FUN_00982c82` (alternate status word). This is the lock-status poll entry point.
- **NOT FOUND (labeled)**: a discrete unlock *timer* — no timeout/counter loop located around `PollAbusUnlockStatus` or `CheckSynthUnlockStatus`; the post is purely status-bit driven (`if (u & 0x100000) PostStatusMessage(...)`).
- **WriteUnlockHoldoffRecords @0x96C2A0** — checked as the timer candidate and rejected: it holds no timeout. It reads alternate status `FUN_00982c82()`, and when reference bit 0x2000 is **clear**, writes either 0 or stored values (`DAT_008bfb3c/008bfb3e`, `DAT_008bfb38/008bfb3a`) into holdoff arrays at `0x365306`/`0x365316`/`0x365326`/`0x365336`, indexed by `DAT_0098fa94`. Called by `PollAbusUnlockStatus` and `FUN_00a952dc`. So unlock handling = status-bit post + holdoff record write, no timer.
- **CheckSynthUnlockStatus @0x96C04A** (was FUN_0096c04a): status = **GetAbusStatusWord @0x982C82** (`link.w; move.l _362f54,D0; unlk; rts`); per set bit → PostStatusMessage@0x9C2F72(queue DAT_008bfa8c, GetAbusUnlockMessage@0x999F4C(dev)). `SetAbusStatusBit @0x982C94` is a **setter** (`moveq #1,D0; move.l (0x8,A6),D1; lsl.l D1,D0; or.l D0,_362f54`), not a reader — an earlier draft of this file wrongly called it `ReadAbusStatusWord`. Bits: 0x800 OUTPUT(_362c30), 0x2000 reference(_362c34), **0x100000 MG_YO(_362c38)=YO unlock/521**, 0x200000 MG_SMP(_362c3c). Model branch via cfg obj _363e24+0x9e4 (vtable+0xbc). This is the actual 521 raise path (device→msg→queue), bridged at runtime (GetAbusUnlockMessage returns catalog msg for device).
- FM: **SetSynthModulationMode @0xA86F08** = named FM/PM mode writer (case1 `+0x54=0x2200`, case2 `0x3200`+`+0x68`, case4 `0x2100`, case5 `0x3100`+`+0x68`, plus `+0x60`) on synth latch fields. Amplitude control = Migen_Synth DAC objects synth_FM_out_band_level_DAC / synth_FM_in_band_offset_DAC (InitSynthDriver) + YO_FM_DRVR channel (InitializeAbusYoChannels). FM_SENS_* cal files loaded there.
### Sweep + CPU ABUS MMIO (sweep) — CODE
- **InitializeCpuBoardAbusDevices @0x96C666** (was FUN_0096c666) registers CPU-board ABUS MMIO (base addrs): CPU abus control @0x702000(_362c50), CPU swp control @0x702200(_362c54), **lower sweep DAC @0x701600(_362ec4)**, **upper sweep DAC @0x701c00(_362ec8)**, Misc Control Lines @0x700200(_362c48), latches SIO_tri_state/SIO_int_ctrl/RTS_Latch/HPIB_SC/LCD_Light_On/DCC_TRIG_EN, CPU board EEPROM @0x80000(_362c4c) + cal files (CreateCalFileObject@0x9A06F6). MMIO base via FUN_008003e2(0). Other sweep ref FUN_0096dc80.
### ABUS write mechanism (concrete)
- Every synth/ABUS DAC write routes via runtime mgr obj `_DAT_003651dc`: `(**(mgr+0x14))(mgr,id)` factory (id 0x10..0x7c) returns a register/cal object; objects carry a **vtable set at construction** — e.g. ABUS reg cal obj vtable = `DAT_009a73ce` (methods `0x9A6D96`,`0x9A6DD0`). Constructors: `FUN_009a6d06` (reg/cal obj builder), `CreateAbusCalEntry@0x9A7078` (writes entry into table). Runtime per-freq value writers dispatch through ABUS object vtables (registration recovered: InitializeAbusYoChannels/InitializeSynthDriver/InitializeDataGenSynth@0xADEE82).
- **CORRECTION (vtables ARE statically resolvable)**: vtable pointers are static data symbols written by ctors (`*(obj+4)=&DAT_xxxx`). Tables = 8-byte stride, 6-byte BE code ptr + 2-byte pad, each terminated by a mangled class-name string (`<len><name>`). Recovered this way: full `*_HwObj` ABUS hardware-object hierarchy below.


## Signal → function ledger (one line each; VA = file + 0x7FFFE4)
| Signal / criterion item | Ghidra function @VA | Role | Key address |
|---|---|---|---|
| cpu abus latch | `CreateAbusLatchDevice` @0x99F86E | build latch HwObj on ABUS | dev `_362c50` |
| abus selection | `CreateAbusSelectionDevice` @0x9A1582 | build ABUS select mux obj | — |
| synth abus control | `CreateAbusControlDevice` @0x99F6E2 | build main-group control obj | `_362c2c` |
| latch field write | `SetLatchMaskedValue` @0x99F1B8 | mask + write-if-changed, 348 callers | vtable+0x64 |
| latch mask setup | `InitializeLatchHwObject` @0x99F102 | `~(~0<<width)` into `o+0x20` | — |
| DATA/CLK/LATCH | `ProcessQspiTransferDescriptor` @0x99AE12, `WriteQspiCommandRams` @0x99B226, `WaitQspiTransferComplete` @0x99B27C | MC68332 QSPI, no firmware bit-bang | `QSPI_TR` 0xFFFD20, `SPSR` 0xFFFC1F |
| MMIO write leaf | `WriteMmioRegisterWindow` @0xBE2FFE → `CopyBytesToDeviceWindow` @0xBE3260 | byte copy into device window | — |
| YO pretune channel | `InitializeAbusYoChannels` @0x9DED1E, `GetAbusYoDevice` @0x9DEB04 | register 8 YO channels | `YO: PRETUNE_DAC` 0x9DEFD0 |
| pretune DAC code | `CalculateSynthTuningForFrequency` @0xA894BC | freq→band/harmonic→12-bit code | clamped 0–0xfff |
| YO driver DAC from cal | `SetYoDriverDacCodeFromCal` @0x9DCFE8 | cal entry 0xBE → 2 latch fields | — |
| coarse/ref DAC | `InitializeRefCoarseDac` @0x979D68 | register coarse DAC | `ref coarse DAC` 0x979CF6 |
| freq→N, fif | `SetFracNDividerValues` @0xA87814, `CalculateFracNDividerWords` @0xA86DD6 | N−cachedN, fif−cachedFif, 3-word pack | — |
| synth FM/PM mode | `SetSynthModulationMode` @0xA86F08 | latch writes per mode | `+0x54`, `+0x68` |
| synth reg defaults | `ResetSynthLatchFields` @0xA86A30 | init all synth latch fields | `+0x24`…`+0x74` |
| lock poll | `PollAbusUnlockStatus` @0x96C358 → `CheckSynthUnlockStatus` @0x96C04A | status-bit driven | bit 0x100000 |
| status word getter | `GetAbusStatusWord` @0x982C82 | returns `_362f54` | 0x362f54 |
| status bit setter | `SetAbusStatusBit` @0x982C94 | `_362f54 |= 1<<*(o+8)` | 0x362f54 |
| 521 post | `GetAbusUnlockMessage` @0x999F4C → `PostStatusMessage` @0x9C2F72 | MG_YO dev → msg → queue | queue `0x8bfa8c` |
| unlock holdoff | `WriteUnlockHoldoffRecords` @0x96C2A0 | holdoff arrays, not a timer | 0x365306+ |
| bus lock | `AcquireBusSemaphore` @0x9B1AC2, `ReleaseBusLockRestoreIpl` @0x992344 | OS mutex + IPL-7 | — |
| lower/upper sweep DAC | `InitializeCpuBoardAbusDevices` @0x96C666 | register MMIO DAC objects | 0x701600 / 0x701c00 |
| PIT tick | `SetPeriodicInterruptTimer` @0x991A94 | `trap #11`, PICR=0x650 | 0xFFFA22 |

**Resolved naming error:** the two status functions were previously conflated under one wrong name. Disassembly settles it: `GetAbusStatusWord @0x982C82` = `link.w A6,0 / move.l _362f54,D0 / unlk / rts` (getter, returns word); `SetAbusStatusBit @0x982C94` = `moveq #1,D0 / move.l (0x8,A6),D1 / lsl.l D1,D0 / or.l D0,_362f54` (setter, no return). Ghidra's stale symbol made `CheckSynthUnlockStatus` appear to call the setter for its value; the callee actually used for reads is `0x982C82`.


## Task-2 ledger additions (renamed + saved this session)
| VA | new name | role (from decompiled code) |
|---|---|---|
| 0x9A85FE | WriteSynthSubRegisterQuad | writes one value across 4 synth sub-registers at `+0x14[0..3]`; when `+0x10==0` calls `LAB_0099f1c8_2` per sub-register, else read-modify-write via `ReadSynthSub`-style `FUN_00a8563c` then vtable+`0x84` burst `(0,4,0x18,0x1f,&buf)`; caches at `+0x18/+0x1c` |
| 0x9A8D2A -> 0xA85D2A | ReadCachedSynthQuadWords | returns the cached quad through `in_A1` |
| 0xA86438 | WriteSynthQuadSlot0 | `WriteSynthSubRegisterQuad(**(obj+0xc), &v)` |
| 0xA86484 | WriteSynthQuadSlot1 | same, slot `+4` |
| 0xA864B0 | WriteSynthQuadSlot2 | same, slot `+8` |
| 0xA86462 | ReadCachedSynthQuadSlot0 | `ReadCachedSynthQuadWords(**(obj+0xc))` |
| 0xA87276 | WriteFracNDividerWordsAndStrobe | 48-bit delta vs `_DAT_003677b0/b4/b8/bc`, writes slots 0/1/2, strobes `+0x40`=0 then `+0x44`=1 |
| 0xA87784 | PulseSynthLoadStrobe | `+0x48`=0, `+0x44`=1, `+0x48`=1 load-strobe triple |


## Renamed + saved this session (2026-12-01) — YO tuning chain, positive evidence
Global `_DAT_00362bd4` = the **YO driver state object** (layout matches `SetYoDriverDacCodeFromCal`:
child `+0xc` = bus/latch object, child `+0x10` = fine-tune latch object).
| VA | new name | role (from code) |
|---|---|---|
| 0x9DD09C | **SetYoDriverFineTuneField** (renamed -> SetYoFmGainDacCode) | `SetLatchMaskedValue(*(o+0x10)+4, v)` — YO_PLL fine-tune DAC field |
| 0x9DD0BA | **WriteYoDriverBusField** | `[*(o+0xc)+4 .vtable+0x24](*(short*)(…+0x20)+*(o+0xc), v, 0)` |
| 0x9DD0F0 | **ClearYoDriverBusField** | same with `0xffffffff` — release/reset |
| 0xA8D846 | **SetYoDriverFineTuneFromFrequency** (renamed -> SetYoFmDriveFromFrequency) | `WriteYoDriverBusField(_362bd4,p4); v = round(f/60.0) - 0x1000; SetYoDriverFineTuneField(_362bd4,v)` |
| 0xA8D8BA | **SetYoDriverTunePair** (renamed -> SetYoFmGainAndAtten) | `WriteYoDriverBusField(_362bd4,p3); SetYoDriverFineTuneField(_362bd4,p2)` |
| 0xA8D7A0 | **ComputePretuneDacCodeAndHarmonic** | `code=(prod+0x80)>>8 & 0xfff` (12-bit, rounded); `harm = 0x416 - (prod>>0x14 & 0x7ff)`, `-1` if `harm>0x11` |
| 0xA8D9A4 | **ComputeScaledPretuneDacCode** | same shape, clamp threshold `0x15` |
| 0xA8DCA8 | **ComputeHarmonicScaledDacCode** | `i=(x&0xfffff+0x100100)>>9`, then `while(h>15){i>>=1;h--;}` |
| 0xA8DA46 | **SelectYOSynthHighRangeMode** | `return (*p2 != 0) && (f > 4.586…)` → 1/0 (const 0x41124f80) |
| 0xA8DB30 | **SetYOSynthSweepDeltaPair** | `WriteYOSynthSweepCounter(o,p3); SetYOSynthTuneChildField(o,p2)` |
| 0xA8DB5C | **WriteYOSynthSweepCounter** | `[*(o+0xf2)+4 .vtable+0x24](…, v, 0)` |
| 0xA8DBD4 | **SetYOSynthTuneChildField** | `SetLatchMaskedValue(*(o+0xd2)+0x1c, v)` |
| 0xA8DB92 | **ResetYOSynthTune** | sweep counter ← 0xffffffff; `ClearYoDriverBusField(_362bd4)` |
| 0xA8DDA0 | **SetYOSynthDacCodePair** | `round16(v); SetLatchMaskedValue(o+0xce, v); SetLatchMaskedValue(*(o+0xd2)+0x10, mode)` |
| 0xA8B7AC | **SetYOSynthFrequency** | YO_Synth vtable slot +0x58 — per-frequency orchestrator (see above) |
| 0xA8BE16 | **SetYOSynthSweepBands** | YO_Synth slot +0x68 — brackets sampler read with Set/ClearSamplerField2C |
| 0xA8B274 | **InitYOSynthStateObject** | YO_Synth slot +0x20 — defaults 0x41bf4add/0x40000000, calls FUN_00a88612/00a88702/00a8dde8/00a8de82/00a8df68 |
| 0xA8B254 | **ConstructYOSynthStateObject** | `o+4 = &DAT_00a8dfd8` (inside `vtbl_YO_Synth_State_HwObj`), base `FUN_00a88b64` |
Labels added: `vtbl_SDFM_Synth_State_HwObj` @0xA88C38, `vtbl_Paren_SDFM_Synth_State_HwObj`
@0xA8ADA8, `vtbl_YO_Synth_State_HwObj` @0xA8DFC8. Program saved.

**Absence item (a) now CLOSED with positive evidence.** A dedicated YO_PLL_DRVR fine-tune writer
exists: `SetYOSynthFrequency @0xA8B7AC` → `SetYoDriverFineTuneFromFrequency @0xA8D846` →
`SetYoDriverFineTuneField @0x9DD09C` → `SetLatchMaskedValue @0x99F1B8`. The earlier zero-xref
"no dedicated writer" claim was wrong; it rested on node-name strings, which are a data-only
dictionary, and on Ghidra's undefined vtables.


## Renamed batch 2 (2026-12-01, saved)
| VA | new name | role (from code) |
|---|---|---|
| 0xA8C284 | **BuildYOSynthSweepTables** | YO_Synth slot +0x70. Per-point loop: `ComputeYOSynthSweepPoint(o,…)` → `EncodeYoDriverWord(_362bd8,local_24,local_10)` → `EncodeSamplerTuneWord(_362bd8,o+0x150,local_c)`, then installs the 6 arrays as ABUS objects via `FUN_009aa2ca/009aa376/009aa41e/009aa67a/009aa722` and stores handles at `o+0xde/0x14/0x10/0xe2/0xe6/0xea`. **First runtime callers ever found for `EncodeYoDriverWord @0x9DD248` and `EncodeSamplerTuneWord @0x9DD2AA`.** |
| 0xA8C8CE | **ComputeYOSynthSweepPoint** | per-sweep-point tuning compute, called from BuildYOSynthSweepTables |
| 0xA8A556 | **BuildSynthSweepTables** | Paren_SDFM slot +0x70 — same shape, 3 arrays (`[vtable+0xf4]`, `+0xb4`, `+0xbc` per point) |
| 0xA8A8EC | **SetSynthSweepSlopeDac** | Paren_SDFM slot +0x78 — writes sweep DAC latch `SetLatchMaskedValue(*(o+8), (span*range/(f/100.0) - off + 50)/100)`; saves/restores latch `*(o+0xda)+0x20` around it; `[vtable+0xe4]` DCM push |
| 0xA8A04C | **RefreshSynthTuneWord** | Paren_SDFM slot +0x80 — `[vtable+0x5c](o, o+0x54, o+0x58, 0xbff00000,0,0)` |
Globals: `_DAT_00362bd8` = YO driver/sampler word-encoder object; `_DAT_00362bd4` = YO driver state
object (see batch-1 table). Both distinct from `_362c38` MG_YO.


## Renamed batch 3 (2026-12-01, saved)
| VA | new name | role |
|---|---|---|
| 0xA8CA8E | **SetYOSynthSlopeDac** | `YO_Synth_State_HwObj` slot +0x78. Slope word `code = ((range*slope)/(f/100.0) - offset + 50)/100`, written with `SetLatchMaskedValue(*(o+8), code)` twice under a `CARRY4` guard (one side or the other of a 64-bit borrow). Preserves the YO tune latch `*(o+0xd2)+0x28` (read -> 0 -> restore) around the write; branches on flag byte `o+0x12f`; reads cal via `FUN_00a885fe(o,3)` and `(o,4)`. |

`SetSynthSweepSlopeDac @0xA8A8EC` (`Paren_SDFM` slot +0x78) is the twin: same formula, but preserves
`*(o+0xda)+0x20` and tests `o+0x137`.

Remaining open signals: `YO_FM_DRVR` dedicated writer; `SMP_VCO_TUNE`/`SMP_VCO_BIAS` presetune;
discrete unlock timer. Undecompiled YO_Synth slots: +0x00, +0x08, +0x28, +0x30, +0x38, +0x40,
+0x50, +0x60, +0x88, +0x90, +0x98, +0xA0, +0xA8, +0xB0, +0xB8, +0xC0, +0xC8, +0xD0, +0xD8, +0xE0,
+0xE8. SDFM table at 0xA88C38 not yet decompiled at all.

