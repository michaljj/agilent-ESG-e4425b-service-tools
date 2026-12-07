# DAC Pretune Subsystem — E4425B firmware B.03.86

Base E4425B. VA(file)=off+0x7FFFE4, 68k big-endian. Evidence: firmware `firmware/main_b0386.bin` and dumps in `memory/`.

## 1. What "pretune" is

Pretune here means the open-loop tuning value computed for a requested frequency and written before
the loop closes. The firmware evidence for that path is `ComputePretuneDacCodeAndHarmonic @0xA8D7A0`,
which produces a 12-bit rounded DAC code plus a harmonic index, and `YO: PRETUNE_DAC`, the ABUS latch
device the code is written to.

> Correction: the names `YO_PRETUNE` @0xA904C, `SMP_VCO_TUNE` @0xA90B6 and `SMP_VCO_BIAS` @0xA90A8 are
> entries in a compressed node-name dictionary and have **zero** code references, confirmed through
> Ghidra's xref API. They are not what the firmware calls these objects. The real ABUS object names are
> `YO: PRETUNE_DAC` (0x9DEFD0), `ref coarse DAC` (0x979CF6), `1GHz VCO control` (0x972E9A),
> `HET SELECT L` (0x972E8D) and `OUTPUT LP FILTER SELECT` (0x972E75). The earlier phrase "pretune
> kick" was withdrawn for two misattributed Sampler_State functions (0x9DD396/0x9DD3BA). *(See `abus-layer.md` and `cal-data.md` for `H_PRESET_EN` / `L_YOPLL_PRESET` findings.)*

## 2. Firmware objects (write layer)
ABUS driver-object dictionary @0x16C500–0x16D190 (name-compressed `N^Nu`):
| off | object | role |
|---|---|---|
| 0x16C539 / 0x16C549 | lower / upper sweep DAC | sweep endpoint DACs |
| 0x16D009 / 0x16D018 / 0x16D02B | MG_SYNTH: ABUS / synth abus control / cpu abus latch | synth ABUS bus master |
| 0x16D138 | MG_SMP: ABUS | sampler-group ABUS |
| 0x16D145 | **MG_YO: ABUS** | main-group YO ABUS writes (PREDAC/pretune) |
| 0x16D15E | **YO: ABUS** | YO ABUS device (DAC select) |
| 0x16D190 | abus selection | ABUS device mux |
| 0x16CFF8 | dummy abus latch | latch strobe |
Node enum @0xA9020–0xA93E0: YO_PRETUNE 0xA904C, YO_PLL_DRVR 0xA9058, YO_FM_DRVR 0xA9065, SMP_VCO_TUNE 0xA90B6, SMP_VCO_BIAS 0xA90A8, SMP_YO_PHSLK 0xA90C4, SYNTH_TUNE 0xA93A1, SYNTH_LOOP 0xA9395, ABUS_DISABLE 0xA93C6.
Cal strings: YO Cal 0x87976/0x8CC2C; Execute YO Cal 0x8CC24; yo fm gain trim cal file 0x16EA52; "yo const file"; Ref Osc Coarse 0x8C6A2; Coarse Setting 0x8C6C6.

## 3. Value source (cal) — now code-anchored
Pretune/tuning values come from per-unit **cal tables**, and the firmware that loads them is recovered:
- **InitializeTuningLookupTable @0x96E62C** loads `BAND_TABLE_FILE` (cal blob `_DAT_00362ec0+0x55d6`, len **0x528**) via **CreateCalFileObject @0x9A06F6**, picks model variant table (`DAT_0098b454` vs `DAT_0098b97c`, via option obj `_363e24+0x9e4` vtable+0xbc), registers 8 band cal entries (ids 0xa0, 0xac..0xb2) with accessor callback pairs, then builds **CreateTuningLookupObject @0x9A272A** (mgr sub-id 0x18) → global `_DAT_00362bf4`.
- **`TuningLookup_State_HwObj`** vtable @0x9A2A20 (4 slots). **LoadTuningLookupTable @0x9A2792** fetches mgr sub-id **0x528** and scans **20 rows, stride 0x42**, float-converting each row through `FUN_00be0256(row0, row1, 0x426d1a94 /*59.15*/, 0xa2000000)`.
- **InitializeSamplerTuningCalFiles @0x9DF536** registers the solver inputs as cal files/entries: `SAMPLER_TUNING_YO_FREQ` (+0x6ab6, 0xa0, id 0xc2), `_HARMONIC` (+0x6b9a, id 0xc3), `_BAND` (+0x6c06, 0xc4), `_PRESCALER` (+0x6c72, 0xc5), `_MIN_IF` (+0x6cde, 0xc6) — i.e. f_YO / harmonic / band / prescaler / min-IF are table-driven, matching f_YO = N·fs + fif.
- Frac-N arithmetic: **SetFracNDividerValues @0xA87814** stores N (`obj+0x20`) and fif (`obj+0x24`); **CalculateFracNDividerWords @0xA86DD6** does `N' = N - (cachedN + (fif < cachedFif))`, `fif' = fif - cachedFif`, packs the 48-bit pair into 3 words with bit0 set, then writes the child divider latch fields.
- **Service-guide text is used only to name hardware blocks** (YO_PREDAC → integrator → A22 YIG driver, L_YOPLL_PRESET, L_YOL_UNLK). All firmware claims above are from decompiled code.

## 4. Sequence
```
set/retune freq  (SetYOSynthFrequency @0xA8B7AC, YO_Synth slot +0x58)
  -> SelectYOSynthHighRangeMode @0xA8DA46
  -> ComputePretuneDacCodeAndHarmonic @0xA8D7A0   code=(prod+0x80)>>8 & 0xfff; harm=0x416-(exp&0x7ff)
  -> SetYoFmGainAndAtten @0xA8D8BA / SetYoFmDriveFromFrequency @0xA8D846
       -> SetYoFmGainDacCode @0x9DD09C -> SetLatchMaskedValue @0x99F1B8 on YO: FM_GAIN_DAC
  -> SetYOSynthDacCodePair @0xA8DDA0 -> SetLatchMaskedValue on o+0xce and *(o+0xd2)+0x10
  -> SetFracNDividerValues @0xA87814 / CalculateFracNDividerWords @0xA86DD6   (N, fif)
  -> [vtable+0xe4](o, &mode, 0xa0a|0x300)  DCM/run-config push
  -> sweep table download: BuildYOSynthSweepTables @0xA8C284
       -> ComputeYOSynthSweepPoint @0xA8C8CE, EncodeYoDriverWord @0x9DD248, EncodeSamplerTuneWord @0x9DD2AA
unlock reporting (status-bit driven, no timer in this closure):
  PollAbusUnlockStatus @0x96C358 -> CheckSynthUnlockStatus @0x96C04A
  -> GetAbusStatusWord @0x982C82 (RAM 0x362F54) -> bit 0x100000 (MG_YO)
  -> GetAbusUnlockMessage @0x999F4C -> PostStatusMessage @0x9C2F72  = "YO Loop unlocked" (521)
  hardware unlock inputs are registered ABUS channels: MG_SMP: YO_UNLOCK_CTRL (0x9DFA67,
  field desc DAT_00990244) via CreateAbusUnlockControlRegister @0x99FF0E, plus
  "synth board interrupt status" (0x96BEA0) and "ref board interrupt status" (0x96BEBD).
```

### Diagram A — control flow (mermaid)
```mermaid
flowchart TD
 A[Set frequency] --> B[Compute N,P,fs,fif + pretune DAC code]
 B --> C[Cal lookup: U106 table + yo const file]
 B --> D[MG_YO:ABUS / YO:ABUS write YO_PRETUNE kick]
 D --> E[Coarse: SMP_VCO_TUNE / L_CRSPLL_PRETUNE]
 E --> F[Close YO PLL; sampler phase detector]
 F --> G{SMP_YO_PHSLK locked?}
 G -- yes --> H[Fine tune YO_PLL_DRVR; loop locked]
 G -- no, past timer --> I[Post 521 Yig / 508 YO Loop unlocked]
```

### Diagram B — ABUS signal map (ASCII)
```
       A14 CPU/MOTHERBOARD
   MG_SYNTH:ABUS  MG_YO:ABUS  MG_SMP:ABUS   (0x16D009/45/38)
        \            |            /
         \      abus selection (0x16D190)
          \         |           /
            ABUS serial DATA/CLK/LATCH  (cpu abus latch 0x16D02B)
                   |
   +---------------A23 SAMPLER board----------------+
   | YO_PREDAC DAC -> YO PLL INTEGRATOR -> TUNE +2MHz/V -> A22 YIG DRIVER -> YTO
   | YO_PRETUNE (kick)   L_YOPLL_PRESET
   | YO PLL PHASE DETECTOR (microwave sampler), f_YO = N*fs + fif
   | LOCK DETECTOR -> L_YOL_UNLK / YO_PHSLK -> INT3 -> CPU
   | coarse: SMP_VCO_TUNE/BIAS, CRS PLL, L_CRSPLL_PRETUNE
   +------------------------------------------------+
```

### Diagram C — cal-data flow (mermaid)
```mermaid
flowchart LR
 U106[U106 motherboard cal EEPROM\nDAC transfer curves 0x4340/0x55fc] --> FW[Firmware ABUS layer\nMG_YO/YO: ABUS]
 YC[yo const / yo fm gain trim cal file 0x16EA52] --> FW
 FW --> DAC[YO_PRETUNE + YO_PREDAC DAC]
 DAC --> DRV[A22 YIG driver -> YTO]
```

## 5. Code (Ghidra project E4425B, base 0x7FFFE4) — recovered + renamed
Now anchored to decompiled code (not service-guide inference):
- **InitAbusDeviceObjects @0x96D184** builds ABUS device table; device handles MG_SYNTH _00362c2c, MG_YO _00362c38, MG_SMP _00362c3c, cpu latch _00362c50, OUTPUT _00362c30, reference _00362c34. ABUS mgr _DAT_003651dc (vtable+0x14 create-sub).
- ABUS factories: **CreateAbusMainGroupControl @0x9A0FEE** (100 xrefs), **CreateAbusLatchDevice @0x99F86E** (434), **CreateAbusControlDevice @0x99F6E2** (36), **CreateAbusMmrcDevice @0x99D7BC**, **CreateAbusSelectionDevice @0x9A1582**.
- **InitializeAbusYoChannels @0x9DED1E** registers 8 YO ABUS sub-channels (pretune/pll_drvr/fm_drvr) into MG_YO dev; **GetAbusYoDevice @0x9DEB04**.
- **InitializeSynthDriver @0x972148**: Frac-N DIVIDER_CONTROL/DIVIDER_MODULUS (P/N), FM level+offset DACs, synth_gain, **synth_unlock_ctrl**, Paren_Frac_N_control, FM_SENS_*/PM cal files → Migen_Synth. **InitializeAbusSynthRegisters @0x96FF88**: sweep start/stop/step, prescaler/config/quiet_time/load_CW_freq_strobe/phase_adjust_strobe.
- **InitializeCpuBoardAbusDevices @0x96C666**: lower sweep DAC MMIO @0x701600, upper sweep DAC @0x701c00, CPU abus control @0x702000, EEPROM @0x80000. **CreateCalFileObject @0x9A06F6** (76 xrefs).
- ABUS hardware-object class layer (from static vtables; tables = 8-byte stride, ptr+pad, terminated by mangled class name): `HwObj` @0x999FFC (2 slots) → `Latch_HwObj` @0x99F64A (11 slots, name @0x99F6A0) → `Ser_Latch_HwObj` @0x9A0F42 (13 slots, name @0x9A0FAA) → `Ser_SBRC_HwObj` @0x99E480 (26 slots, name @0x99E55B, abstract: several stub slots). Renamed: **ConstructHwObjectBase-style `FUN_00999E2E`**, **ConstructLatchHwObject @0x99ED78**, **InitializeLatchHwObject @0x99F102**, **SetLatchMaskedValue @0x99F1B8**, **SetLatchBuffer @0x99F2B4**, **GetLatchBuffer @0x99F2F4**, **SetSerialLatchBits @0x9A0E6A**, **SetSerialLatchSecondWord @0x9A0EE2**, **GetLatchFieldWidth @0x9A0F2C**, **AcquireBusSemaphore @0x9B1AC2**, **ReleaseBusSemaphore @0x9B1AD4**.
- Tuning/pretune cal layer: **InitializeTuningLookupTable @0x96E62C**, **CreateTuningLookupObject @0x9A272A**, **LoadTuningLookupTable @0x9A2792**, **InitializeSamplerTuningCalFiles @0x9DF536**. Pretune DAC channel object: `YO: PRETUNE_DAC` @0x9DEFD0 registered by **FUN_009DF036**.
- Frac-N: `Paren_FracNCntl_State_HwObj` vtable @0x9A7DAA (15 slots), ctor **FUN_00a8689E**; **SetFracNDividerValues @0xA87814**, **CalculateFracNDividerWords @0xA86DD6**, **SetSynthModulationMode @0xA86F08**.

## 6. Limitation
Pretune/lock **registration + unlock-status path** recovered to code (§5, §7, and CheckSynthUnlockStatus in unlock-521.md). Recovered since: the latch write primitive, the serial ABUS class chain, the band/tuning lookup loader, the Frac-N N/fif arithmetic (§7), the QSPI transport, and the **per-frequency solver itself: `CalculateSynthTuningForFrequency @0xA894BC`** — 48-bit target frequency → band/harmonic (602-step search, 20-row tuning table via `vtable+0xd4(...,0x14,...)`) → **12-bit DAC code** (`(8000-x)*0xfff+5000` /10000, clamped 0–0xfff) written with `SetLatchMaskedValue`. **SUPERSEDED**: (a) `YO_PLL_DRVR` / `YO_FM_DRVR` dedicated writers - a chain was later found — those two channel objects are written generically through `SetLatchMaskedValue`, and `EncodeYoDriverWord @0x9DD248` / `EncodeSamplerTuneWord @0x9DD2AA` are their word encoders; (b) band-table accessor thunks `FUN_009892E8`..`FUN_00989872` have zero static callers — invoked only through cal-entry callback pointers; (c) `CalculateSynthTuningForFrequency` itself has zero static callers (vtable-dispatched).

**RESOLVED since (corrects an earlier wrong claim)**: there is **no DATA/CLK/LATCH bit-bang loop in firmware**. The ABUS write chain is fully named: `SetLatchMaskedValue @0x99F1B8` → `Latch_HwObj` vtable+0x64 → `MemMap_Latch_HwObj` `WriteMemMapField @0x99F9F4` / `Polled_MMRC_HwObj` `WritePolledMmrcField @0x99DF3E` → `WriteMmioRegisterWindow @0xBE2FFE` → `CopyBytesToDeviceWindow @0xBE3260` (overlap-aware byte copy into a memory-mapped register window), guarded by `AcquireBusSemaphore @0x9B1AC2` and `ReleaseBusLockRestoreIpl @0x992344` (IPL-7 mask). Pin strobing is done by the **MC68332 QSPI peripheral**, code-verified (replacing an earlier PLA guess): `ProcessQspiTransferDescriptor @0x99AE12` / `WriteQspiCommandRams @0x99B226` load `QSPI_TR` 0xFFFD20 + `QSPI_CR` 0xFFFD40 from a descriptor array (`obj+0x160`/`+0x180`, count `obj+0x21`) then write `SPCR0` 0xFFFC18; `WaitQspiTransferComplete @0x99B27C` spins on `SPSR` 0xFFFC1F bit7 and clears it. Register labels live in project block `MC68332_INTERNAL_MODULES` (0xFFF000–0xFFFFFF, MM=1), 92 labels verified against the datasheet per-register chapter.
```c
void WritePolledMmrcField(int o, val, int off, size) {   // @0x99DF3E
  AcquireBusSemaphore(o+0xc);
  WriteMmioRegisterWindow(*(int*)(o+0x28) + off, val, size);
  ReleaseBusLockRestoreIpl(o+0xc);
}
```

## 7. Decompiled excerpts (real code, Ghidra)
`SetLatchMaskedValue @0x99F1B8` — the ABUS field write every pretune/DAC value goes through (mask + write-if-changed cache):
```c
void SetLatchMaskedValue(int o, uint v) {
  v = *(uint*)(o+0x20) & v;
  if (*(char*)(o+0x1a) == '\0') {
    if ((*(char*)(o+0x18)=='\0' || DAT_00363500!='\0') || *(char*)(o+0x19)!='\0') {
      (**(code**)(*(int*)(o+4)+100))(*(short*)(*(int*)(o+4)+0x60)+o, v);
    } else if (v != *(uint*)(o+0x1c)) {
      (**(code**)(*(int*)(o+4)+100))(*(short*)(*(int*)(o+4)+0x60)+o, v);
      *(uint*)(o+0x1c) = v;
    }
    *(undefined1*)(o+0x19) = 0;
  }
}
```
`InitializeLatchHwObject @0x99F102` — field width to mask:
```c
*(int*)(o+0x20) = ~(-1 << (*(byte*)(*(int*)(o+0x14)+1) & 0x3f));
```
`CalculateFracNDividerWords @0xA86DD6` — N/fif subtraction + 3-word pack:
```c
*(int*)(o+0x28) = *p2;  *(int*)(o+0x2c) = p2[1];
c = *(int*)(o+0x20);  f = *(uint*)(o+0x24);
*p2    = *p2    - ((uint)(p2[1] < f) + c);
p2[1]  =  p2[1] - f;
uStack_e = (ushort)(p2[1] & 0xffffffc0) | 1;   // enable bit
```
`SetSerialLatchBits @0x9A0E6A` — serial ABUS field write, signed bit count:
```c
ushort *p = *(ushort**)(o+0x24);
int i = *(int*)(*(int*)(o+0xc)+4);
if (*(char*)((int)p+0xb) < '\0') (**(code**)(i+0xac))(*(short*)(i+0xa8)+*(int*)(o+0xc), *p, a3, a2);
else                             (**(code**)(i+0x8c))(... , (short)*(char*)((int)p+0xb));
```
`FUN_0099E1F6` (Ser_SBRC read-modify-write, semaphore-guarded):
```c
AcquireBusSemaphore(*(o+0x16));
uint m = ~(-1 << (w & 0x3f));
uint v = (m & val) << lsb | ~(m << lsb) & *(uint*)(o+0x1e);
*(uint*)(o+0x1e) = v;
(**(code**)(*(int*)(o+4)+0x10c))(..., **(ushort**)(o+0x1a), **(uchar**)(o+0xc), 1, v);
ReleaseBusSemaphore(*(o+0x16));
```
`LoadTuningLookupTable @0x9A2792` — 20-row band scan:
```c
do {
  int i = *(int*)(o+0xc);
  int r = FUN_00be0256(*(int*)(*(int*)(o+0x14) + i*0x42),
                       *(int*)(*(int*)(o+0x14) + 4 + i*0x42), 0x426d1a94, 0xa2000000);
  if (-1 < r) return;
  *(int*)(o+0xc) = i + 1;
} while (i + 1U < 0x14);
```
`SetSynthModulationMode @0xA86F08` — FM/PM mode latch writes: case1 `+0x54=0x2200`, case2 `+0x54=0x3200` then `+0x68`, case4 `+0x54=0x2100`, case5 `+0x54=0x3100` then `+0x68`; `+0x60` written on every path.

`Sampler_State_HwObj` latch field `+0x2c` (name @0x9DD47A; earlier mis-attributed to `YO_Driver_State_HwObj` and mis-named as a pretune kick — that naming is withdrawn, the code only sets/clears this latch bit):
```c
void SetSamplerField2C(int o) {                      // @0x9DD3BA
  SetLatchMaskedValue(*(o+0xc)+0x2c, 1);
}
void ClearSamplerField2C(int o) {                     // @0x9DD396
  if (cRam00365904 == '\0') SetLatchMaskedValue(*(o+0xc)+0x2c, 0);   // flag-suppressed
}
uint EncodeYoDriverWord(_, uint v, int n)    { return v | 0x8000 | n << 6; }   // @0x9DD248
uint EncodeSamplerTuneWord(_, int v, int n)  { return -n & 0xf | 0x880 | v << 4; } // @0x9DD2AA
```

---

## Update 2026-12-01: the tuning objects are named C++ classes, and the pretune/YO-drive chain is recovered

The earlier report treated the tuning code at 0xA88000–0xA8E500 as unreachable because Ghidra
reported zero cross-references. That was an artifact: Ghidra had never defined the method tables
as data. A raw scan of the image found three complete virtual tables, each followed by its mangled
class-name string. Entry layout is `[2-byte this-adjust @+0][4-byte code pointer @+2]`, stride 8.

| Vtable VA | Class | Slots |
|---|---|---|
| 0xA88C38 | `SDFM_Synth_State_HwObj` | 25 |
| 0xA8ADA8 | `Paren_SDFM_Synth_State_HwObj` | 31 |
| 0xA8DFC8 | `YO_Synth_State_HwObj` | 30 |

`CalculateSynthTuningForFrequency @0xA894BC` is `Paren_SDFM_Synth_State_HwObj` slot +0x58. It is a
virtual method of a named class, not orphan code.

### Frequency entry → synth DAC write chain (code-verified)

`SetYOSynthFrequency @0xA8B7AC` (`YO_Synth_State_HwObj` slot +0x58) takes the 48-bit target
frequency as two longs, caches it at `o+0x3f4`/`o+0x3f8`, and drives the whole tuning computation:

```c
iVar7 = FUN_00a8da46(param_1,&local_20,uVar11);          /* SelectYOSynthHighRangeMode */
...
FUN_00a8d7a0(param_1,uVar11,local_5a,local_56,local_12,local_e,&local_34,&local_38);
FUN_00a8d8ba(param_1,local_34,local_38);                 /* SetYoDriverTunePair */
FUN_00a8d9a4(param_1,local_1a,local_5a,local_56,iVar8,iVar5,uVar11,&local_3c,&local_40);
FUN_00a8db30(param_1,local_3c,local_40);                 /* SetYOSynthSweepDeltaPair */
FUN_00a8dca8(param_1,lVar13,iVar8,iVar5,&local_44,&local_38);
FUN_00a8dda0(param_1,local_44,local_38);                 /* SetYOSynthDacCodePair */
```

The 12-bit pretune DAC code is produced by `ComputePretuneDacCodeAndHarmonic @0xA8D7A0`:

```c
iVar2 = FUN_00bdff9c(param_2,param_3,uVar3);
*param_8 = iVar2 + 0x80 >> 8 & 0xfff;              /* 12-bit code, rounded */
uVar1 = 0x416 - (iVar2 >> 0x14 & 0x7ffU);          /* harmonic / band index */
*param_9 = uVar1;
if (0x11 < uVar1) { *param_9 = 0xffffffff; }
```

The YO FM drive value (renamed: SetYoFmDriveFromFrequency) is produced by `SetYoDriverFineTuneFromFrequency @0xA8D846`:

```c
WriteYoDriverBusField(_DAT_00362bd4,param_4);
uVar1 = FUN_00bdff8a(param_2,param_3,0x40c00000,0);   /* f / 60.0 */
local_6 = FUN_009a7aec(uVar1);
local_6 = local_6 + -0x1000;                          /* minus 4096 */
FUN_009a7d42(&local_6);                               /* round */
SetYoDriverFineTuneField(_DAT_00362bd4,(int)local_6);
```

and reaches hardware through `SetYoDriverFineTuneField @0x9DD09C`:

```c
SetLatchMaskedValue(*(undefined4 *)(*(int *)(param_1 + 0x10) + 4),param_2);
```

### Sweep table download

`BuildYOSynthSweepTables @0xA8C284` (`YO_Synth_State_HwObj` slot +0x70) is the first runtime caller
ever located for the two word encoders:

```c
uVar9 = EncodeYoDriverWord(_DAT_00362bd8,local_24,local_10);
*puVar14 = uVar9;
uVar9 = EncodeSamplerTuneWord(_DAT_00362bd8,*(undefined4 *)(param_1 + 0x150),local_c);
*local_5a = uVar9;
```

It then installs the resulting arrays as ABUS objects through `FUN_009aa2ca`, `FUN_009aa376`,
`FUN_009aa41e`, `FUN_009aa67a`, `FUN_009aa722` and records the handles at `o+0xde`, `o+0x14`,
`o+0x10`, `o+0xe2`, `o+0xe6`, `o+0xea`.

`SetSynthSweepSlopeDac @0xA8A8EC` (`Paren_SDFM_Synth_State_HwObj` slot +0x78) writes a sweep DAC
latch field directly:

```c
uVar6 = (((uint)(sVar4 * iVar5) / uVar6 - iVar7) + 0x32) / 100;
...
SetLatchMaskedValue(*(undefined4 *)(param_1 + 8),uVar6);
```

### Correction to the earlier record

The claim that no dedicated YO driver writer exists was wrong and is withdrawn. The chain
`SetYOSynthFrequency → SetYoDriverFineTuneFromFrequency → SetYoDriverFineTuneField →
SetLatchMaskedValue` is a dedicated writer, reached through a named virtual table.


`SetYOSynthSlopeDac @0xA8CA8E` (`YO_Synth_State_HwObj` slot +0x78) is the YO-side twin of
`SetSynthSweepSlopeDac @0xA8A8EC`. Both compute the same sweep-slope DAC word, write the same latch
object, and bracket the write with a save/zero/restore of a tune latch:

```c
iVar1 = *(int *)(*(int *)(param_1 + 0xd2) + 0x28);
uVar6 = (**(code **)(*(int *)(iVar1 + 4) + 0x2c))(...iVar1);    /* read back */
SetLatchMaskedValue(iVar1,0);                                   /* hold at 0 */
...
uVar8 = (((uint)(sVar5 * iVar7) / uVar8 - iVar9) + 0x32) / 100;  /* slope word */
SetLatchMaskedValue(*(undefined4 *)(param_1 + 8),uVar8);
...
if (iVar1 != 0) { SetLatchMaskedValue(iVar1,uVar6); }            /* restore */
```

The YO variant preserves `*(o+0xd2)+0x28` and tests flag `o+0x12f`; the Paren_SDFM variant
preserves `*(o+0xda)+0x20` and tests `o+0x137`.


### Correction to the section above (2026-12-01)

The chain described as the "YO PLL fine-tune" writer is in fact the **YO FM drive** writer. The
channel array built by `CreateYoDriverChannels @0x9DF036` places `YO: FM_GAIN_DAC` at index 1, so
`SetLatchMaskedValue(*(o+0x10)+4, v)` at `0x9DD09C` writes the FM gain DAC. `CreateYoFmAttenControlDevice
@0x9DEBCE` supplies the other child, the `yo fm atten control` selection device over the
`YO: FM_ATTEN` latch. Corrected names:

| VA | name |
|---|---|
| 0x9DD09C | `SetYoFmGainDacCode` |
| 0x9DD0BA | `SetYoFmAttenControl` |
| 0x9DD0F0 | `ClearYoFmAttenControl` |
| 0xA8D846 | `SetYoFmDriveFromFrequency` |
| 0xA8D8BA | `SetYoFmGainAndAtten` |

The formula in `SetYoFmDriveFromFrequency` is therefore an FM-drive scaling, not a PLL offset:

```c
SetYoFmAttenControl(_DAT_00362bd4, param_4);
uVar1 = FUN_00bdff8a(param_2, param_3, 0x40c00000, 0);   /* f / 60.0 */
local_6 = FUN_009a7aec(uVar1) - 0x1000;                  /* minus 4096 */
FUN_009a7d42(&local_6);                                  /* round */
SetYoFmGainDacCode(_DAT_00362bd4, (int)local_6);
```

Channel layout of the YO driver object `_DAT_00362bd4`: `+0x0c` = FM attenuator control device;
`+0x10` = channel array, `[0]` `YO: PRETUNE_DAC`, `[1]` `YO: FM_GAIN_DAC`, `[2]`/`[3]`
`YO: FM_ATTEN_L`/`_H`, `[4]`/`[5]`/`[6]` `YO: FM_FREQ_COMP`/`_L`/`_H`.
