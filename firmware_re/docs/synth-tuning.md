# Synth / YO tuning code paths

Per-frequency solver, frac-N divider, pretune and FM drive chains, sweep table builders, band select, synth object globals, and the entry-chain limit.


## Frac-N divider compute (freq -> N, fif) — CODE
- **`Paren_FracNCntl_State_HwObj`** ctor **FUN_00a8689E** (called from InitializeSynthDriver as `Paren_Frac_N_control`, mgr sub-id 0x30, masks 0x50/0xf0, defaults `{0x8168,0xf,0x304}`): sets `+4=&DAT_00a87daa`, `+0x16/+0x18/+0x1a`=three 16-bit reg fields, `+0x1c`=child, `+0x20..+0x2c`=N/fif caches.
- vtable `DAT_00a87daa` @0x9A7DAA, 15 slots: `+00 0xA87E78 / +08 0x9A145E / +10 0xA8673C / +18 0xA86916 / +20 0xA86936 / +28 0xA866C4 / +30 0xA86A42 / +38 0xA86DE8 / +40 0xA86F1A / +48 0xA87826 / +50 0xA87C8C / +58 0xA87082 / +60 0xA87280 / +68 0xA87288`.
- **SetFracNDividerValues @0xA87814** — stores `N=obj+0x20`, `fif=obj+0x24`, then dispatches `vtable+0x3c` with cached raw pair (`obj+0x28`,`obj+0x2c`).
- **CalculateFracNDividerWords @0xA86DD6** — the arithmetic: `N' = N - (cachedN + (fif < cachedFif))`, `fif' = fif - cachedFif`; packs 48-bit result into 3 words, low bit set (`(fif'&~0x3f)|1`), then writes child regs and clears two latch fields (`SetLatchMaskedValue(*(iVar+0xc)+0x40 / +0x44, 0)`).
- **SetSynthModulationMode @0xA86F08** — mode switch writing synth latch fields: case1 `+0x54=0x2200`, case2 `+0x54=0x3200`+`+0x68`, case4 `+0x54=0x2100`, case5 `+0x54=0x3100`+`+0x68`, plus `+0x60`.


## Per-frequency tuning solver — CODE (was the main gap, now closed)
**CalculateSynthTuningForFrequency @0xA894BC** (2638 bytes, **zero static callers** ⇒ invoked through its Synth/YO_Synth vtable; `YO_Synth_State_HwObj` name @0xA8E0B5). Signature `void f(int o, int p2, uint p3, int p4, uint p5, char p6)` where `(p4,p5)` is the **48-bit target frequency**, cached at `o+0x11e`/`o+0x122` with derived value at `o+0x126`; returns early if the pair is unchanged (`local_38 >= 0` fast path).
- **Band/harmonic search**: walks a table of **stride 0xe** rows from `*(o+0xee)` (+0x38 offset when `o+0xa0==0`), comparing with `FUN_00bdff8a` (48-bit sub/compare) and `FUN_00be00e8`/`FUN_00b787b6`; row trailer `*(row+10)` (0..3) selects the modulation/branch mode; row field `*(row+8)` seeds the harmonic base (+10000 / +0xd46=3398, step **-0x25a = -602**, max 15 iterations, capped `uVar14 < 0xf`).
- **Tuning-table query**: `local_4c = [o.vtable+0xd4](o, sVar10, 0x14, &local_36)` — **0x14 = 20 rows**, matching LoadTuningLookupTable's 20-row band table. On change it pokes the sweep counter objects (`*(o+0xe6)+4` vtable+0x24 with 0x7ffe/0x7fff) and `FUN_00aa1434(_DAT_00362d56)`.
- **12-bit DAC code** (the pretune/tune code): `iVar7 = FUN_00b78844((short)(8000 - sVar10)); uVar6 = iVar7 * 0xfff + 5000; code = (short)((int)uVar6/10000) + rounding;` clamped `0..0xfff`, then `SetLatchMaskedValue(*(o+0xda)+0x10, code)`; a second code goes to `SetLatchMaskedValue(o+0xce, ...)`. Band index written via `SetLatchMaskedValue(*(o+0xda)+4, uVar14)` only when it differs from the bus read-back (`[bus vtable+0x2c]`).
- **Float constants observed**: 0x416c9c38 = 14.794934 (top clamp), 0x412e8480 = 10.908203, 0x40f86a00 = 7.824219 (used with `FUN_00bdff8a` for the -10000 offset term), 0x40590000 = 100.0, 0x40490000 = 3.140625, 0x40578fdb:0x9effea46 = 48-bit 3.749999964.
- **DCM/run config push**: `[o.vtable+0xec](o, &local_1a, 0xa0a)` with `local_1a = o+0x48`, `local_16 = o+0x4c`; error path calls `FUN_00bbedb2(code)` (does not return).
- **Zero-frequency path** (`p4==0 && p5==0` or `p4<0`): restores cached `o+0x11e/0x122/0x126`; if resulting N < 1 it writes all-zero synth fields, sets `o+0x106/0x108=0xffff`, `o+0x10a=0xffffffff`, and returns.

### Excerpt (real decompiled lines)
```c
sVar11 = *(short*)(o+0x102);
uVar17 = FUN_00bdff8a(local_14, local_10, 0x40490000, 0);
uVar5  = FUN_00be00e8(uVar17);
sVar8  = FUN_00b787b6(uVar5);
sVar11 = sVar11 + 0xd46;
  sVar10 = sVar11 - sVar8;
  for (uVar14 = 0; (0x259 < sVar10 && uVar14 < 0xf); uVar14 = uVar14 + 1)
      sVar10 = sVar10 + -0x25a;          // 602-step harmonic search
...
local_4c = [o.vtable+0xd4](o, (int)sVar10, 0x14, &local_36);   // 20-row tuning table
...
iVar7 = FUN_00b78844((int)(short)(8000 - sVar10));
uVar6 = iVar7 * 0xfff + 5000;
SetLatchMaskedValue(*(o+0xda)+0x10,
   (short)((int)uVar6/10000) + (short)((int)uVar6>>0x1f) + (ushort)CARRY4(uVar6,uVar6));  // 12-bit DAC
```

### Real decompiled excerpts (evidence, ABUS + Frac-N)
- `SetLatchMaskedValue @0x99F1B8`: `v = *(uint*)(o+0x20) & v; if (*(char*)(o+0x1a)=='\0') { if ((*(char*)(o+0x18)=='\0' || DAT_00363500!='\0') || *(char*)(o+0x19)!='\0') { (**(code**)(*(int*)(o+4)+100))(*(short*)(*(int*)(o+4)+0x60)+o, v); } else if (v != *(uint*)(o+0x1c)) { (**(code**)(*(int*)(o+4)+100))(...); *(uint*)(o+0x1c)=v; } *(undefined1*)(o+0x19)=0; }` — mask + write-if-changed cache; leaf write is `vtable+0x64`.
- `InitializeLatchHwObject @0x99F102`: `*(int*)(o+0x20) = ~(-1 << (*(byte*)(*(int*)(o+0x14)+1) & 0x3f));` — bit-field width to mask.
- `SetSerialLatchBits @0x9A0E6A`: `puVar1=*(ushort**)(o+0x24); if (*(char*)((int)puVar1+0xb)<'\0') { i=*(int*)(*(int*)(o+0xc)+4); (**(code**)(i+0xac))(*(short*)(i+0xa8)+*(int*)(o+0xc), *puVar1, p3, p2); } else { ... (**(code**)(i+0x8c))(..., (short)*(char*)((int)puVar1+0xb)); }` — serial field write w/ signed bit count.
- `FUN_0099E1F6` (Ser_SBRC field RMW): `mask=~(-1<<(lsb_w&0x3f)); AcquireBusSemaphore(*(o+0x16)); v=(mask&val)<<lsb | ~(mask<<lsb)&*(uint*)(o+0x1e); *(uint*)(o+0x1e)=v; (**(code**)(*(int*)(o+4)+0x10c))(...,**(ushort**)(o+0x1a),**(uchar**)(o+0xc),1,v); ReleaseBusSemaphore(*(o+0x16));`
- `FUN_0099CE54` (serial transfer, excerpt): `AcquireBusSemaphore(*(o+0x16)); i=**(int**)(o+8); (**(code**)(i+0x4c))(...); ... (**(code**)(i+0x2c))(i|*(short*)(i+0x28), p2|8,0,1,3,1,0,...); (**(code**)(i+0x34))(...,p2|8,0,1,uVar2,1,0,1,...); i=**(int**)(o+8); (**(code**)(i+0x54))(...); ReleaseBusSemaphore(*(o+0x16)); return ~((byte)local_10 ^ local_12[0]) & 1;`
- `CalculateFracNDividerWords @0xA86DD6`: `o+0x28=*p2; o+0x2c=p2[1]; c=o+0x20; f=o+0x24; *p2 -= ((uint)(p2[1] < f) + c); p2[1] -= f; uStack_e = (ushort)(p2[1]&0xffffffc0) | 1;` then child reg writes + `SetLatchMaskedValue(...+0x40,0); SetLatchMaskedValue(...+0x44,0);`
- `LoadTuningLookupTable @0x9A2792`: `do { i=o+0xc; r=FUN_00be0256(*(int*)(*(int*)(o+0x14)+i*0x42), *(int*)(*(int*)(o+0x14)+4+i*0x42), 0x426d1a94, 0xa2000000); if (-1 < r) return; *(int*)(o+0xc)=i+1; } while (i+1U < 0x14);` — 20-row band scan.

### Real decompiled excerpts (evidence, prior)
- `GetAbusUnlockMessage @0x999F4C`: `undefined4 f(undefined4*p){ return *p; }` — device object's first field = its unlock-message ptr (MG_YO _362c38 -> "YO Loop unlocked").
- `CheckSynthUnlockStatus @0x96C04A` (excerpt): `u=GetAbusStatusWord(); if(u&0x100000){ PostStatusMessage(DAT_008bfa8c, GetAbusUnlockMessage(_362c38)); }` (bit20=MG_YO=521). `GetAbusStatusWord` @0x982C82 returns `_362f54`, which `SetAbusStatusBit` @0x982C94 had OR'd in.
- ABUS write primitive: `_DAT_003651dc` = runtime RAM manager ptr; create-sub via vtable `[mgr+0x14](mgr, id)` id 0x24..0x7c. Bit-bang DATA/CLK/LATCH behind runtime vtable -> NOT statically resolvable (label). Runtime per-freq N/P/fs/fif compute + pretune/pll/fm value writers also reached via ABUS channel-object vtables (registration recovered: InitializeAbusYoChannels/InitializeSynthDriver) but not isolated as static fns.


## Vtable recovery: the "unreachable" 0xA88-0xA8E cluster IS reachable (2026-12-01)
The zero-xref conclusion for the tuning cluster was an artifact of Ghidra never defining the
method tables as data. Raw scan (python, 4-byte BE values in 0xA86000-0xA8C000) plus 8-byte-stride
table walk found **three complete C++ vtables with class-name trailers**, entry layout
`[2-byte this-delta @+0][4-byte code ptr @+2]`:
- `SDFM_Synth_State_HwObj` vtable @**0xA88C38**, 25 slots, name string @0xA88D00
- `Paren_SDFM_Synth_State_HwObj` vtable @**0xA8ADA8**, 31 slots, name string @0xA8AEA0
- `YO_Synth_State_HwObj` vtable @**0xA8DFC8**, 30 slots, name string @0xA8E0B8
- `Clock_Paren_SDFM_Synth_State_HwObj` name string @0xA8E4B8 (fourth class, table not yet walked)
Shared base impls across all three: +0x10 `0xA8897E`, +0x48 `0xA88432`, +0x88 `0xA88BD2`,
+0x90 `0xA88BEA`, +0x98 `0xA88886`.
`CalculateSynthTuningForFrequency @0xA894BC` is `Paren_SDFM_Synth_State_HwObj` slot **+0x58**
(table entry `0xA894CE`); it is a virtual method of a named class, not orphan code.
Ghidra ctor evidence: `FUN_00a8b254` sets `obj+4 = &DAT_00a8dfd8` (inside the YO_Synth table).

### YO_Synth_State_HwObj slot map (vtable 0xA8DFC8)
+00 0xA8E0DE | +08 0xA8B386 | +10 0xA8897E | +18 0xA8B266 | +20 0xA8B286 | +28 0xA8B4F0
+30 0xA8D2D0 | +38 0xA8D2E4 | +40 0xA8B528 | +48 0xA88432 | +50 0xA8B530 | +58 0xA8B7BE
+60 0xA8D3D2 | +68 0xA8BE28 | +70 0xA8C296 | +78 0xA8CAA0 | +80 0xA8BD72 | +88 0xA88BD2
+90 0xA88BEA | +98 0xA88886 | +A0 0xA8BDB0 | +A8 0xA8B066 | +B0 0xA8C16A | +B8 0xA8C150
+C0 0xA88C40 | +C8 0xA8BCFC | +D0 0xA8AF00 | +D8 0xA8AF1A | +E0 0xA8B5D0 | +E8 0xA8C238

### CODE: YO_Synth_State_HwObj::+0x58 = FUN_00a8b7ac — per-frequency tuning orchestrator
Signature `void f(int o, uint fhi, uint flo, int p4, int p5, char p6)`; 48-bit target freq =
(p2,p3), cached at `o+0x3f4/0x3f8`. Calls the previously-unreachable tuning helper chain:
`FUN_00a8da46` (mode/band select) → `[vtable+0x2c]` (write) → `LAB_00a8da8c_2` (twice, 48-bit
compute) → `FUN_00a8d7a0` → `FUN_00a8d8ba` → `FUN_00a8d9a4` → `FUN_00a8db30` →
`FUN_00a8dca8` → `FUN_00a8dda0`, then `[vtable+0xe4](o,&mode,0xa0a|0x300)` DCM push and
`SetLatchMaskedValue(iVar7,uVar6)` restore. Zero-frequency path writes 0xf/0 to `*(o+0xd2)+0x10`
etc. and sets `*(o+0x10e)=0xffff`. Float clamps seen: 0x416c9c38 (14.794934), 0x40fbd500,
0x41316520, 0x40f84900.

### CODE: YO_Synth_State_HwObj::+0x68 = FUN_00a8be16 — sweep/multi-band setter
Calls `ClearSamplerField2C(_DAT_00362bd8)` … read `[o+0x1c].vtable+0x7c` … `SetSamplerField2C`
— i.e. brackets a sampler read with the Sampler_State field-2C assert/clear pair. Branch mode
from `o+0x48` (0..4) mapped to 1/2/4; writes `o+0x68[i]*2^32 + o+0x100...[i]` pairs via
`[vtable+0xac]`.

### Musashi harness WORKING (task-5 unblocked)
Root cause of all earlier "crashes": the firmware path was passed **unquoted** through a shell
variable, so `fopen` got a truncated name, returned NULL, and `fseek(NULL)` segfaulted. Quote it.
Working build (no softfloat needed — link `-Wl,--unresolved-symbols=ignore-all`, no FPU ops used):
`gcc -O2 -I. h5.c m68kcpu.o m68kops.o m68kdasm.o -o h5 -lm -Wl,--unresolved-symbols=ignore-all`
Stop detection: write `0x60FE` (bra.b self-loop) at 0x400, push 0x400 as return address, poll
`m68k_get_reg(PC)==0x400`. Files: `~/mus/h5.c` (sweep), `~/mus/h9.c` (single-arg step trace).
Recorded output: `~/mus/rec_b78844.csv`, 18709 rows, **all returned**, for `FUN_00b78844`
(arg = -8..18700, 68k cdecl long arg at SP+4):
- arg<0 → 0 ; arg==0 → 1 ; arg>0x48e7(18663) → 0x7fffffff  (confirms prior claims)
- 1..9030 → 16-bit table path (A0 lands 0xB78988..0xB789A2); 9031..18663 → 32-bit path (A0 0xB7893c..0xB78940)
- output is NOT monotonic in arg (12500→0x3ef, 13700→1, 14500→9, 15700→0x2017, 16100→0x212,
  16500..17700→0). So "fixed-point reciprocal" was wrong: it is a table-driven
  bit-length/exponent normaliser, mostly zero outside a narrow band.


## FM path RESOLVED � earlier "fine tune" naming was wrong (2026-12-01, saved)
`CreateYoDriverChannels @0x9DF036` builds the YO driver state object's channel array and hands it to
`CreateYoDriverStateObject(mgr, "YO Driver" @0x9DED14, child1, channels, child3)`. The channel array
`puVar1` is indexed as follows (each entry built by `CreateAbusLatchDevice`):

| index | offset from `*(o+0x10)` | ABUS channel name | string VA |
|---|---|---|---|
| puVar1[0] | +0x00 | `YO: PRETUNE_DAC` | 0x9DEFD0 |
| puVar1[1] | +0x04 | `YO: FM_GAIN_DAC` | 0x9DEFC0 |
| puVar1[2] | +0x08 | `YO: FM_ATTEN_L` | 0x9DEFE0 |
| puVar1[3] | +0x0C | `YO: FM_ATTEN_H` | 0x9DEFEF |
| puVar1[4] | +0x10 | `YO: FM_FREQ_COMP` | 0x9DEFFE |
| puVar1[5] | +0x14 | `YO: FM_FREQ_COMP_L` | 0x9DF00F |
| puVar1[6] | +0x18 | `YO: FM_FREQ_COMP_H` | 0x9DF022 |

`CreateYoFmAttenControlDevice @0x9DEBCE` builds child1: `YO: FM_ATTEN` latch (0x9DEBC0) plus the
`yo fm atten control` selection device (0x9DEAF0). So `_DAT_00362bd4` + `0xc` = FM attenuator
control, + `0x10` = the channel array above.

**Consequence: the writer previously named `SetYoDriverFineTuneField` writes `YO: FM_GAIN_DAC`, not
a PLL fine-tune field.** Renamed accordingly, and all siblings corrected:

| VA | old name (withdrawn) | new name | writes |
|---|---|---|---|
| 0x9DD09C | SetYoDriverFineTuneField | **SetYoFmGainDacCode** | `SetLatchMaskedValue(*(o+0x10)+4, v)` = `YO: FM_GAIN_DAC` |
| 0x9DD0BA | WriteYoDriverBusField | **SetYoFmAttenControl** | FM attenuator selection device |
| 0x9DD0F0 | ClearYoDriverBusField | **ClearYoFmAttenControl** | same device, value 0xffffffff |
| 0xA8D846 | SetYoDriverFineTuneFromFrequency | **SetYoFmDriveFromFrequency** | `SetYoFmAttenControl`; `v = round(f/60.0) - 4096`; `SetYoFmGainDacCode` |
| 0xA8D8BA | SetYoDriverTunePair | **SetYoFmGainAndAtten** | `SetYoFmAttenControl(p3)`, `SetYoFmGainDacCode(p2)` |
| 0x9DF036 | FUN_009df036 | **CreateYoDriverChannels** | channel-array builder above |
| 0x9DEBCE | FUN_009debce | **CreateYoFmAttenControlDevice** | FM attenuator device builder |

`SetYoDriverDacCodeFromCal @0x9DCFE8` writes `*(o+0x10)+0x14` and `+0x18` = `FM_FREQ_COMP_L` /
`FM_FREQ_COMP_H` from cal entry 0xBE � consistent, that function is an FM compensation writer too.

**Absence item (a) FM half now CLOSED with positive evidence**: the FM drive path is
`SetYOSynthFrequency @0xA8B7AC` -> `SetYoFmGainAndAtten @0xA8D8BA` /
`SetYoFmDriveFromFrequency @0xA8D846` -> `SetYoFmGainDacCode @0x9DD09C` /
`SetYoFmAttenControl @0x9DD0BA` -> `SetLatchMaskedValue @0x99F1B8`.
Real ABUS channel names for the FM path exist as registration strings with code references
(`MG_YO: FM_GAIN_DAC` 0x9DEC8A, `MG_YO: FM_ATTEN_L/H` 0x9DECB0/0x9DEC C2,
`MG_YO: FM_FREQ_COMP/_L/_H` 0x9DECD4/E8/FE, `MG_SMP: FM_MODE` 0x9DFA23,
`synth FM out-band level DAC` 0x97112E, `synth FM in-band offset DAC` 0x97114A,
`FM OFFSET DAC 1/2` 0x9772CE/0x9772D8, `yo fm gain trim cal file` 0x96EA36 /
`YO_FM_GAIN_TRIM` 0x96EA4F). The `YO_FM_DRVR` string at 0x8A9065 stays zero-xref: it is enum
dictionary, and the real channel names are `FM_GAIN_DAC` / `FM_ATTEN` / `FM_FREQ_COMP`.


## 1 GHz VCO / output band select + DSP host interface � CODE (2026-12-01, saved)
Coarse/band selection is registered by a model-branching dispatcher chain under
`InitializeSynthSubsystem`:

`FUN_0097327E` -> `RegisterOutputBandSelectDevices @0x97323A` (58 B, selects a variant)
-> `RegisterOutputBandSelectVariant1 @0x972EC2` or `RegisterOutputBandSelectVariant2 @0x973098`
(both 418 B, identical structure, different field descriptors: variant 1 uses `DAT_0098FCA0` /
`DAT_0098FD90`, variant 2 uses `DAT_0099024C` / `DAT_0098FD90`). Both build the same four ABUS
selection objects, names at 0x972E62-0x972EAB:

| string VA | name |
|---|---|
| 0x972E62 | `output band select` |
| 0x972E75 | `OUTPUT LP FILTER SELECT` |
| 0x972E8D | `HET SELECT L` |
| 0x972E9A | `1GHz VCO control` |
| 0x972EAB | `output band selection` |

Both call `CreateAbusControlDevice`, `CreateAbusMainGroupControl`, `CreateAbusSelectionDevice`, and
attach to MG_SYNTH `_362c2c`, OUTPUT `_362c30`, reference `_362c34`. `InitializeRefCoarseDac
@0x979D68` (which registers `ref coarse DAC`, string 0x979CF6, ref @0x979E34) is called directly by
`InitializeSynthSubsystem` @0x96F434.

So the coarse/VCO presetune hardware control is `1GHz VCO control` + `ref coarse DAC` +
`HET SELECT L` + `OUTPUT LP FILTER SELECT`, reached through named registration code. The enum names
`SMP_VCO_TUNE` / `SMP_VCO_BIAS` remain dictionary-only � they are not what the firmware calls these
objects.

Also renamed: `FUN_0097939C` -> **RegisterDspHostInterfaceDevices** (898 B). Registers the ADSP-2101
host-interface ABUS latches, names 0x9792F6-0x979391: `DSP Strobe`, `DSP Reset 1`, `DSP Reset 2`,
`DSP  Data 1`, `DSP Data 2`, `DSP Strobe Latch`, `DSP Reset 1 Latch`, `DSP Reset 2 Latch`,
`DSP Data 1 Latch`, `DSP Data 2 Latch`, `DSPI`, `DSPM`, `DSP State`. Callees
`CreateAbusLatchDevice`, `CreateAbusMmrcDevice`, `FUN_00a9d238`. Caller
`FUN_00979778` <- `InitializeSynthSubsystem`. Out of scope for tuning, but it confirms the
ADSP-2101 host-port hardware-block note with code rather than datasheet inference.


### Excerpt: `RegisterOutputBandSelectVariant2 @0x973098` (decompiled, saved)
```c
puVar1 = mgr->create_sub(0x10);
puVar1[0] = CreateAbusControlDevice(mgr->create_sub(0x24), s_MG_SYNTH__FREQ_CONTROL_00973064,
                                    _DAT_00362c2c, &DAT_0099024c);
puVar1[1] = CreateAbusControlDevice(..., s_OUTPUT_LP_FILTER_SELECT_00972e75, _DAT_00362c30, &DAT_0098fcf4);
puVar1[2] = CreateAbusControlDevice(..., s_HET_SELECT_L_00972e8d, _DAT_00362c30, &DAT_0098fcf8);
puVar1[3] = CreateAbusMainGroupControl(mgr->create_sub(0x2c), s_1GHz_VCO_control_00972e9a,
                                       _DAT_00362c34, &PTR_LAB_0098fd90, &DAT_00990d02);
return CreateAbusSelectionDevice(mgr->create_sub(0x28), s_midgen_output_band_selection_0097307b,
                                 puVar1, &DAT_0098b2b6, 0);
```
Two names here matter for the ledger: `MG_SYNTH: FREQ_CONTROL` (0x973064) is the real ABUS object
behind the enum entry `SYNTH_TUNE`/`SYNTH_LOOP`, and `1GHz VCO control` (0x972E9A) is attached to the
**reference** main group `_DAT_00362c34`, not to MG_SMP � so the 1 GHz VCO is a reference-group
device, and `SMP_VCO_TUNE`/`SMP_VCO_BIAS` are not its firmware names.


## Synth object globals are assigned here � init chain closed (2026-12-01, saved)
`InitializeSynthSubsystem @0x96F33C` branches between three setup functions. Their decompiled bodies
pin down every `_DAT_00362bxx` synth global used elsewhere in this ledger:

`InitializeSynthDriverSet1 @0x96BF9E`:
```c
_DAT_00362bd4 = InitializeAbusYoChannels();       /* 0x9DED1E */
_DAT_00362b8c = InitializeSynthDriver();          /* 0x972148 */
_DAT_00362bd8 = InitializeAbusSamplerChannels();  /* 0x9DFA86 */
```
`InitializeSynthDriverSet2 @0x96BFCA`:
```c
_DAT_00362bd4 = CreateYoDriverChannels();         /* 0x9DF036 */
_DAT_00362c28 = FUN_009e2060();
_DAT_00362b8c = InitializeSynthDriver();
_DAT_00362bd8 = InitializeAbusSamplerChannels();
_DAT_00362bdc = FUN_009e14c2();
```
`RegisterSynthInterruptStatusDevices @0x96BED8`:
```c
_DAT_00362b84 = FUN_0099fdc6(sub, s_synth_board_interrupt_status_0096bea0, _DAT_00362c2c, &DAT_0098fc8c);
*(uVar3*4 + 0x362b48) = FUN_0099fdc6(sub, s_ref_board_interrupt_status_0096bebd, _DAT_00362c34, &DAT_0098fd68);
_DAT_00362b8c = RegisterSynthDriverDevices();     /* 0x97129E */
```

Consequences:
- `_DAT_00362B8C` is the **synth driver object** (Migen_Synth / `Paren_SDFM_Synth_State_HwObj`),
  created by `InitializeSynthDriver` or `RegisterSynthDriverDevices`.
- `_DAT_00362BD4` is the **YO driver object**, from `InitializeAbusYoChannels` or
  `CreateYoDriverChannels` depending on model � consistent with the FM channel map recovered earlier.
- `_DAT_00362BD8` is the **sampler object**, from `InitializeAbusSamplerChannels`.
- Hardware/board interrupt status registers ARE registered as ABUS devices:
  `synth board interrupt status` (0x96BEA0, MG_SYNTH `_362c2c`, desc `DAT_0098FC8C`) and
  `ref board interrupt status` (0x96BEBD, reference `_362c34`, desc `DAT_0098FD68`).
  Factory `FUN_0099FDC6`. This is a second, independent lock/interrupt path beyond the
  `MG_SMP: YO_UNLOCK_CTRL` channel.

The `YO_Synth` vtable `DAT_00a8dfd8` has exactly two data references: `FUN_00a8b11c` (Migen_Synth
constructor, id 0x412, called only by `InitializeSynthDriver` @0x972E4E) and
`ConstructYOSynthStateObject @0xA8B254`. Therefore `SetYOSynthFrequency @0xA8B7AC` (slot +0x58) is
dispatched only through the object in `_DAT_00362B8C`; there is no static caller, and the operator
frequency-entry chain above that point is not statically recoverable from the synth side.


## Synth driver access layer at 0x97B752-0x97BA92 (2026-12-01)
`get_xrefs_to 0x362B8C` shows the synth driver object is read only by a family of thin wrappers in
`0x97B752`-`0x97BA92`, plus `FUN_0097327E` and `FUN_00986B42`/`FUN_00986C06`. Each wrapper guards on
`_DAT_00362b8c != 0` and on the model option (`_DAT_00363e24+0x9e4`, vtable+0xbc), then either reads
a cached field or dispatches a vtable slot. Examples:

```c
FUN_0097b818: return *(o+0x3c0),*(o+0x3c4)          /* cached 48-bit value */
FUN_0097b860: return *(o+0x3c8),*(o+0x3cc)
FUN_0097b752: return *(o+0x3d8)
FUN_0097b7d6: return *(o+0x3dc)
FUN_0097b794: return *(o+0x3e0)
FUN_0097b8a8: v = clamp(param, 0x41bdcd65 .. 0x41cdcd65);           /* posts "value clipped" */
              [*(o+4)+0x7c](o, 0xfffffffe, v_lo, v_hi);
```

`FUN_0097b8a8` is the closest thing to a named frequency/value entry into the synth object: it
clamps, posts `s_value_clipped_to_upper_limit_` / `_lower_limit_` (0x9C5283 / 0x9C52A1) to queue
`DAT_008bf9d8`, then dispatches slot **+0x7c** with sentinel `-2`.
Not yet located: a wrapper dispatching slot +0x58 (`SetYOSynthFrequency`). The wrappers at
`FUN_0097b950`, `FUN_0097b998`, `FUN_0097ba66`, `FUN_0097c2f2`, `FUN_00986b42`, `FUN_00986c06`
are the remaining candidates and are not yet read.


## Synth access layer wrappers read in full � no slot +0x58 dispatcher (2026-12-01)
All remaining `_DAT_00362B8C` readers were decompiled. None dispatches slot +0x58
(`SetYOSynthFrequency`). What they do dispatch:

| VA | dispatch | clamp range | sentinel |
|---|---|---|---|
| 0x97B8A8 | `[o.vtable+0x7c](o, -2, lo, hi)` | 0x41bdcd65 .. 0x41cdcd65 | -2 |
| 0x97B998 | `[o.vtable+0x7c](o, -1, lo, hi)` | 0x4147a6b0 .. 0x4202a05f:0x20000000 | -1 |
| 0x97C2F2 | `[o.vtable+0x64](o, b)` | � | � |
| 0x97B818 / 0x97B860 / 0x97B950 / 0x97BA66 | cached reads `o+0x3c0/3c4`, `0x3c8/3cc`, `0x3d0/3d4`, `0x3b8/0x3bc` | � | � |
| 0x97B752 / 0x97B7D6 / 0x97B794 | cached reads `o+0x3d8`, `0x3dc`, `0x3e0` | � | � |
| 0x986B42 | `FUN_00985CF4(...)` then `FUN_00a88702(_362b8c)` on no-error | � | � |
| 0x986C06 | writes a 5-slot table via `FUN_009A6F98` / vtable+0x8c, then `FUN_00a88612(_362b8c)` | � | � |

Both `+0x7c` dispatchers post `value clipped to lower/upper limit` (0x9C5283 / 0x9C52A1) to queue
`DAT_008BF9D8`. Slot +0x7c with sentinel -1/-2 is therefore a two-channel limit setter
(two distinct ranges), not the frequency entry.

Conclusion for the entry-chain criterion: the operator frequency-entry path above the synth object
is **not** reachable from `_DAT_00362B8C`. `SetYOSynthFrequency @0xA8B7AC` (slot +0x58) must be
dispatched through a different holder of the `YO_Synth` object � candidates not yet examined:
`_DAT_00362BDC` (set by `FUN_009E14C2` in `InitializeSynthDriverSet2`), `_DAT_00362C28`
(`FUN_009E2060`), and `_DAT_00362D56`. That is the concrete next step.


## Generic ABUS/synth method dispatcher � disassembly evidence (2026-12-01)
`_DAT_00362D56` is **not** a service pointer: it is tested against `#0xfa` (250) through
`FUN_00aa1744` / `FUN_00aa15f0`, i.e. a counter or length. The `0x80109E`/`0x8010AC`/`0x8010C2`
reads are inside an unrecovered code block.

More important: at 0x8010CE-0x8010E8 there is a **generic virtual-call trampoline on the synth
driver object**, bracketed by lock/unlock (`bsr 0xBBED5A` / `bsr 0xBBED62`):

```
008010ce  movea.l (0x00362b8c).l, A1   ; synth driver object
008010d4  movea.l (0x4,A1), A2         ; vtable
008010d8  adda.w  #0xc0, A2            ; slot offset
008010dc  movea.w (A2), A0             ; this-adjust delta (short)
008010de  pea     (0x0,A0,A1*0x1)      ; adjusted this
008010e2  movea.l (0x4,A2), A0         ; code pointer
008010e6  jsr     (A0)
```

This confirms the method-table entry layout independently of my raw scan: **2-byte this-adjust
delta at `+0`, 4-byte code pointer at `+4`**, entry stride 8, called as
`jsr` on `vtable+slot+4` with `this + (short)(vtable+slot)` pushed. It also shows slot offsets are
taken as a runtime value, which is the mechanism by which a slot such as +0x58
(`SetYOSynthFrequency`) is invoked with no static call site.

Boundary limitation: this block lives in a region Ghidra never bounded into a function
(`FUN_00800df2` ends at 0x800E2F; the next recovered start is `FUN_008013d2` @0x8013D2), so
`get_xrefs_to` reports those reads with an empty `from_function` and no caller chain can be built.
`create_function` at 0x800DF2 fails because a 62-byte function already occupies it. The frequency
entry chain above the synth object therefore stays **open**, and the reason is now precisely
characterised: a runtime-indexed dispatcher inside an unbounded code region.


## Entry-chain root located: `FUN_00800DF2`, truncated by Ghidra, zero static callers (2026-12-01)
Raw scan for `link.w` (`4e56`) in 0x800E30-0x801082 finds **none**, and the bytes before 0x801082 are
mid-instruction. Therefore the dispatcher block at 0x8010CE has no separate prologue: it belongs to
`FUN_00800df2` @0x800DF2, whose prologue is `link.w A6,-0x4` + `movem.l {A5 A4 A3 A2 D7-D2},-(SP)`.
Ghidra declared that function as 62 bytes ending at 0x800E2F; the real body runs to about 0x8013D1
(next recovered start is `FUN_008013d2`). So `FUN_00800DF2` is a ~1.5 KB function that the analyzer
cut short, and `get_functions callers` on it returns **zero callers**.

Net position on the frequency-entry criterion: the handler exists and its synth-side body is
recovered (`FUN_00800DF2` -> generic vtable trampoline on `_DAT_00362B8C` -> synth state object
slots), but its own registration/entry is runtime-dispatched with no static call site, and Ghidra's
function boundary is wrong. Fixing the boundary (`clear_flow_and_repair` on 0x800DF2, or delete and
recreate the function) is the concrete next step; it is a write to analysis state, so it was not
done silently.


## SYNTH_FM amplitude: FM DAC object offsets inside the synth driver object (2026-12-01)
`InitializeSynthDriver @0x972148` builds both FM amplitude DACs with the DAC/cal factory
`FUN_009a11a4` and stores them into the object under construction (A5 = `(-0x12,A6)`, which becomes
`_DAT_00362b8c`):

```
00972682  pea     (-0x1556,PC)        ; "synth FM out-band level DAC" @0x97112E
0097267c  move.l  (0x00362c2c).l,-(SP) ; MG_SYNTH
00972676  pea     (0x98fc78).l        ; field descriptor
00972670  pea     (0x990a02).l        ; ctrl data
0097266a  pea     (0x9905d0).l        ; cal file obj
00972688  bsr.l   0x009a11a4          ; DAC/cal object factory
0097269a  move.l  D0,(0x1c,A5)        ; -> synth+0x1c

009726d8  pea     (-0x1590,PC)        ; "synth FM in-band offset DAC" @0x97114A
009726d2  move.l  (0x00362c2c).l,-(SP)
009726cc  pea     (0x98fc7c).l
009726c6  pea     (0x990a0e).l
009726c0  pea     (0x9905d3).l
009726de  bsr.l   0x009a11a4
009726f0  move.l  D0,(0x20,A5)        ; -> synth+0x20
```

So `synth+0x1c` = **FM out-band level DAC** object, `synth+0x20` = **FM in-band offset DAC** object,
both on MG_SYNTH `_DAT_00362c2c`. `FUN_009A11A4` is confirmed as the ABUS DAC/cal-object factory
(5-arg: name, bus device, field desc, ctrl data, cal file).

Runtime writers still not located: `get_xrefs_to 0x362B8C` shows only the 0x97B752-0x97BA92 wrappers,
and those touch `o+0x3b8`..`o+0x3e0`, not `+0x1c`/`+0x20`. Any writer must load `_DAT_00362b8c`, then
`movea.l (0x1c,A0)` / `(0x20,A0)` and dispatch the object's own vtable, which Ghidra records as a
reference to `0x362B8C` only if it uses absolute addressing. Since no such reference exists beyond
the wrappers, the FM amplitude values are written either from inside the synth object's own methods
(`this+0x1c`, no global reference at all) or through `DispatchSynthServiceCall`'s generic trampoline.


## `synth+0x1c` is used as an ABUS register handle inside the synth methods (2026-12-01)
The same offset that receives the `synth FM out-band level DAC` object is the object these methods
drive, always via `*(int *)(o+0x1c) + 4` (the child bus object's vtable):

| site | slot used | role in code |
|---|---|---|
| `SetYOSynthSweepBands @0xA8BE16` | `+0x7c`, `+0x84` | read a value; poll status (returns char, checked for nonzero) |
| `SetSynthSweepSlopeDac @0xA8A8EC` | `+0x2c`, `+0x34`, `+0x3c`, `+0x44`, `+0x6c` | read, strobe, write, clear-to-0, read-three |
| `SetYOSynthSlopeDac @0xA8CA8E` | same set | same pattern |
| `SetYOSynthFrequency @0xA8B7AC` | `+0x2c` (via `*(o+0xd2)+0x28` sibling) | read-back compare |

Reading this as "the FM out-band level DAC register object is the handle these sweep/slope methods
read, strobe, write and restore" is an **interpretation**, not a directly named function: the code
only shows an ABUS register object at `o+0x1c` being driven through generic read/write/strobe slots.
What is direct evidence: the object at that offset is the one `InitializeSynthDriver` built from the
name string `synth FM out-band level DAC`, field descriptor `DAT_0098FC78`, ctrl data `DAT_00990A02`,
cal file `DAT_009905D0`.

This is the closest code-backed answer the image gives for `SYNTH_FM` amplitude: there is no
`SetFmLevel(value)` function; the FM level register object is written through generic ABUS slots from
inside the synth state object's own methods, with no external call site.


## Why `DispatchSynthServiceCall`'s body cannot be extended � final (2026-12-01, saved)
Creating a probe function at 0x800E30 also stopped after 8 bytes. Cause: `bsr.l 0x00bbee82` at
0x800E32 targets **`thunk_EXT_FUN_00bc4546` @0xBBEE82**, a 6-byte thunk to an **external** OS symbol
with no body in this image, flagged `noreturn`. Unlike `FUN_00bbedb2` (verified by disassembly ending
in `rts`, so its flag was safely cleared), this one cannot be verified from the image � clearing it
would be a guess that silently changes flow analysis everywhere it is called. Probe function deleted;
program saved with prior state intact.

Practical limit: the operator frequency-entry chain above the generic trampoline stays unrecoverable
by static means, because (a) the enclosing function's flow is cut by an unverifiable external
`noreturn` thunk, (b) Ghidra's function boundary cannot be extended without a full `reanalyze`, and
(c) the enclosing function has zero static callers � it is entered through the RTOS dispatch table in
0x80092A-0x801100. Resolving it requires either the instrument boot ROM plus a dynamic trace, or the
external OS symbol table with correct return semantics.

