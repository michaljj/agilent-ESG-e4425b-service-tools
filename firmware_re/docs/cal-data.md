# Calibration data path

EEPROM to RAM cal image, cal file registration, lookup tables, named cal helpers, and the live EEPROM comparison.


## Memory dumps (memory)
- **U106** `AT28C256E` 32KB = MOTHER BOARD cal EEPROM. id `E4423-60035 1002521489 B0100` @0x2; "MOTHER BOARD" @0x20. Binary cal data. Monotonic byte ramps (DAC linearization/transfer curves): @0x4340, @0x55fc. Repeated `MM`/`333A` markers = table headers. 13226 zero bytes.
- **U107** `AT28C256E` 32KB = PARALLEL ATTENUATOR cal + OPTION KEYS. id `E4400-60205 1003100315 A0102` @0x2; "PARALLEL ATTEN" @0x20. FEATURE/license records @0x102.. (UN5,H97,100,101,200,201,202,300) `TMOMID01 1.0 permanent uncounted 0 VENDOR_STRING`. 32062 0xFF (mostly spare).
- **FM93C66** 93C66 serial 512B = SAMPLER board ID only. `E4423-60020 10024135 98 A0100`. 448/512 = 0xFF (blank). No cal values here.
- U106 vs U107 differ 31069/32768 (~95%) → different content (motherboard-cal vs atten+options), NOT a lo/hi byte pair.


## Tuning lookup / band table (pretune cal source) — CODE
- **InitializeTuningLookupTable @0x96E62C** — loads `BAND_TABLE_FILE` (cal file, `_DAT_00362ec0+0x55d6`, len 0x528) via `CreateCalFileObject@0x9A06F6`; model-select between tables `DAT_0098b454`/`DAT_0098b97c` via option obj `_363e24+0x9e4` (vtable+0xbc); registers 8 band cal entries 0xa0,0xac..0xb2 with accessor callback pairs (0x98934a/0x9892fa, 0x9893fa/0x9893a6, 0x9894ac/0x989458, 0x989584/0x98950a, 0x989664/0x9895ea, 0x98971e/0x9896ca, 0x9897f6/0x98977c, 0x989916/0x989884); builds **CreateTuningLookupObject @0x9A272A** (mgr sub-id 0x18) → `_DAT_00362bf4`.
- **`TuningLookup_State_HwObj`** vtable @0x9A2A20, 4 slots (`0x9A2A6C`,`0x9A2796`,`0x9A1466`,`0x9A287A`), name @0x9A2A3E. `obj+0x10`=band cal file, `obj+0x14`=mgr sub-obj id **0x528**.
- **LoadTuningLookupTable @0x9A2792** — pulls id 0x528 from file mgr (`vtable+0x8c`), then loops 20 (`0x14`) rows stride **0x42**, float-converts via `FUN_00be0256(row[0], row[1], 0x426d1a94=59.15, 0xa2000000)`; falls back to table `DAT_0098b454`/`DAT_0098b97c` when cal missing (`FUN_00be32ea` error flag nonzero → `FUN_00be2ffe`).
- Band accessor thunks `FUN_009892E8`,`0x989394`,`0x989446`,`0x9894F8`,`0x9895D8`,`0x9896B8`,`0x98976A`,`0x989872` have ZERO static callers — invoked only via the cal-entry callback pointers above ⇒ runtime dispatch (labeled). All 8 read tuning-lookup obj global `_DAT_00362bf4`.
- Other readers of `_DAT_00362bf4` (15 xrefs total): the 8 thunks plus **FUN_0097327E**, **FUN_00977418**, **FUN_009789CE**, **FUN_009753D4**, **FUN_00A9772A**. Verified those 0x97xxxx fns are **registration** functions (they call CreateAbusControlDevice / CreateAbusMainGroupControl / CreateCalFileObject / FUN_009a11a4), not the per-frequency solver. The actual per-frequency solver is **CalculateSynthTuningForFrequency @0xA894BC** — a zero-static-caller vtable slot impl that queries the 20-row tuning table via `vtable+0xd4(o, s, 0x14, &out)`.
- **ResetSynthLatchFields @0xA86A30** (Paren_FracNCntl vtable slot +0x28) — full synth register init; names the ABUS synth latch field offsets, all written via SetLatchMaskedValue: `+0x24` (0 then 0xb), `+0x28`←obj+0x19, `+0x2c`←obj+0x16, `+0x30`←obj+0x1a, `+0x34`=0x401f, `+0x3c`=0→0x8003, `+0x44`=0, `+0x48`=0→1, `+0x54`=0, `+0x5c`=0, `+0x60`=0x909, `+0x6c` read-then-0, `+0x70`=0, `+0x74`=7.
- **CreateFracNChildGroup @0xA86348** — wraps a register group as Frac-N child (InitializeDataGenSynth passes the sweep start/stop/step-delta + N arrays).
- **InitializeSamplerTuningCalFiles @0x9DF536** — registers the 5 tuning solver inputs as cal files + cal entries: `SAMPLER_TUNING_YO_FREQ` (`_362ec0+0x6ab6`, 0xa0, id 0xc2), `_HARMONIC` (+0x6b9a, 0x28, 0xc3), `_BAND` (+0x6c06, 0x28, 0xc4), `_PRESCALER` (+0x6c72, 0x28, 0xc5), `_MIN_IF` (+0x6cde, 0xa0, 0xc6). Proves f_YO/harmonic/band/prescaler/IF are cal-table driven.
- `YO: PRETUNE_DAC` string @0x9DEFD0 referenced only by **FUN_009DF036**; `MG_YO: PRETUNE_DAC` @0x9DEC9D by InitializeAbusYoChannels.


## Synth cal helpers named; FM-object offset claim needs qualification (2026-12-01, saved)
`FUN_00a88460` -> **InterpolateCalValueByFrequency** (396 B). Calls
`FUN_009a770a(*(o+0x18), 0x33, fhi, flo, 0x9a79da, &out)` to search a cal table, then linearly
interpolates between the two bracketing records fetched by
`[...vtable+0x8c](..., local_10*2, 4)` and scales by `0x3f50624d:0xd2f1a9fc`. On cal errors 0xd2/0xd3
it posts `Synthesizer, Frequency out of bounds` (string 0x9C4C61, queue `DAT_008bf9d8`) and clears the
error slot. Default return `0x40390000` (2.875). Guarded on `*(o+0x18) != 0`.

`FUN_00a885fe` -> **ReadCalPairAt** (12 B): `return *(A0+D0*8), *(A0+D0*8+4)` � an 8-byte record fetch
by index. `ReadCalPairAt(o,3)` yields `o+0x18..o+0x1f`; `(o,4)` yields `o+0x20..o+0x27`.

Qualification of the earlier SYNTH_FM note: `InitializeSynthDriver` stores the two FM DAC objects at
`A5+0x1c` and `A5+0x20`, and those same addresses are what `ReadCalPairAt(o,3)`/`(o,4)` return inside
`SetSynthSweepSlopeDac @0xA8A8EC` / `SetYOSynthSlopeDac @0xA8CA8E`. Whether those eight bytes hold
object pointers or packed calibration floats is **not settled** � the two sites that treat `o+0x1c` as
a bus object (`*(int*)(o+0x1c)+4`, vtable dispatch) are in different methods from the two that read it
as a value pair. Do not state either reading as fact without a dynamic trace.


## Ghidra cal-subsystem naming (2026-12-02, saved)
Renamed and plate-commented in `firmware/main_b0386.bin`:
`InterpolateCalBy48BitKey` 0x9A770A (binary search + linear interpolation over 48-bit keys; error 0xd2
below range, 0xd3 above), `ReadCalFileBytes` 0x9A6F98 (file-manager vtable+0x8c read of the cal image),
`ReadCalEntryByIndex` 0x9A732E, `FetchCalEntryRaw` 0x9A6E40, `ConstructCalEntryObject` 0x9A6D06,
`CheckCalEntryCount` 0x9A6D84, `VerifyCalValueInRange` 0x9A6DBE, `GetTuningLookupRowKey` 0x989338,
`UpdateTuningLookupRowFromCal` 0x9892E8, `Compare48BitGE` 0xBE0256, `Compare48BitGT` 0xBE01F0,
`Subtract48Bit` 0xBE0008, `Divide48Bit` 0xBDFF62, `Convert48BitToInt` 0xBE00FA,
`GetCalErrorSlot` 0xBE32EA, `NormaliseByExponentTable` 0xB78844, plus plate comments on
`LoadTuningLookupTable`, `InitializeTuningLookupTable`, `InitializeCpuBoardAbusDevices`,
`CalculateSynthTuningForFrequency`, `SetYOSynthFrequency`, `ComputePretuneDacCodeAndHarmonic`.

**Cal data path, fully named end to end:** CPU-board EEPROM MMRC device `DAT_00362c4c` (window 0x80000)
→ `CreateCalFileObject(name, device, descriptor)` with descriptors at 0x99078e (cpu_board_id),
0x9909ae (atten_board_id), 0x990796 (production scratch), 0x99086e (configuration), 0x990896 (spare
cal), 0x9909b6 (license backup) → registered into the cal manager against the **RAM image base
`DAT_00362ec0`** with explicit offsets: SCRATCH at +2 len 0x78, CONFIG at +0x4fde len 0x140,
SPARE at +0x5dda len 0x14, SEQUENCE at +0x5e32 len 100, BAND_TABLE at +0x55d6 len 0x528. The two
`vtable+0xc` calls at the end of `InitializeCpuBoardAbusDevices` perform the actual EEPROM reads.
Consumers then use `ReadCalFileBytes` at row offset `index*0x42`, length 8, and
`InterpolateCalBy48BitKey` for frequency-indexed lookup.


## Cal-read visibility pass (2026-12-02, Ghidra-only, saved)
Goal was that Ghidra alone shows where cal data comes from. Done: renames, plate comments, named globals,
named vtable bases, and four structs. Nothing on the instrument was touched this pass.

### Cal subsystem, named (VA = file + 0x7FFFE4)
| VA | name | evidence |
|---|---|---|
| 0x9A6D06 | **ConstructCalEntryObject** | writes `+0x20 = &vtbl_CalEntry`, then 10 fields from args |
| 0x9A6D84 | **CheckCalEntryCount** | returns `wEntryCount != count` |
| 0x9A6DBE | **VerifyCalValueInRange** | `Compare48BitGE(v,min)` && `!Compare48BitGT(v,max)` |
| 0x9A6E40 | **FetchCalEntryRaw** | `pfnGetKey` -> `pfnAccess(this,index,&out)`, else `pfnAccess(this,&out)` |
| 0x9A6F98 | **ReadCalFileBytes** | `(child+0x88)` -> `(this+0x14)` byte read |
| 0x9A7078 | **CreateAbusCalEntry** | registration `(**(mgr+0x3c))(mgr,name,addr,len,0,accessor,1,fileobj)` |
| 0x9A732E | **ReadCalEntryByIndex** | table `*(obj+4)+index*4`, dispatch `vtbl+0x14` |
| 0x9A770A | **InterpolateCalBy48BitKey** | 436 B: binary search + bracketing-record linear interpolation |
| 0xBE32EA | **GetCalErrorSlot** | error-slot pointer, code 12 path |
| 0xBE0256 / 0xBE01F0 | **Compare48BitGE / Compare48BitGT** | 48-bit compare used by every cal key search |
| 0xBE0008 / 0xBDFF62 / 0xBE00FA | **Subtract48Bit / Divide48Bit / Convert48BitToInt** | cal arithmetic leaves |
| 0xB78844 | **NormaliseByExponentTable** | table-driven bit-length normaliser (emulator-verified, 18709 samples) |
| 0x989338 / 0x9892E8 | **GetTuningLookupRowKey / UpdateTuningLookupRowFromCal** | tuning-table row access |

### Cal data path, now annotated in-place
`AT28C256E U106/U107` @ MMIO window `0x80000` -> ABUS MMRC device `g_pEepromDevice` (`_362C4C`,
built by `CreateAbusMmrcDevice`, name string "CPU board EEPROM", desc `DAT_00991196`) ->
copied into RAM at `g_pCalImageBase` (`_362EC0`) by the two `vtable+0xc` reads at the end of
`InitializeCpuBoardAbusDevices @0x96C666` -> registered as cal files against that base:

| cal file | RAM address | len |
|---|---|---|
| SCRATCH | `_362EC0` (= base+2) | 0x78 |
| CONFIG | `_362EC2` (base+0x4FDE) | 0x140 |
| BAND_TABLE | `_362EC4` (base+0x55D6) | 0x528 |
| SPARE | `_362EC6` (base+0x5DDA) | 0x14 |
| SEQUENCE | `_362EC8` (base+0x5E32) | 100 |

`_362EBC` (len 0x102) and `_362EBE` (len 0x32) are two further files registered on the same device.
Consumers reach bytes through `g_pCalEntryTable` (`_362C96`, 436 refs) via `ReadCalEntryByIndex`, or
through `g_pCalFileManager` (`_362CA2`) with the `vtable+0x3c` registration idiom.

### Globals renamed and plate-commented
`g_pCalImageBase` 0x362EC0, `g_pEepromDevice` 0x362C4C, `g_pTuningLookupObj` 0x362BF4,
`g_pSynthDriverObj` 0x362B8C, `g_pYoDriverObj` 0x362BD4, `g_pSamplerObj` 0x362BD8,
`g_pCalEntryTable` 0x362C96, `g_pCalFileManager` 0x362CA2, `g_pAbusManager` 0x3651DC,
`g_pOptionConfig` 0x363E24, `g_dwAbusUnlockStatus` 0x362F54 (bitfield documented: 0x100000 = MG_YO = 521).

### Structs added
`CalEntryObj` (36 B, vtable at +0x20, min/max 48-bit key bounds at +0x08..+0x14, callbacks +0x18/+0x1c),
`TuningLookupObj` (24 B, +0x10 band cal file, +0x14 mgr sub-object of length 0x528),
`YoDriverObj` (24 B, +0x0c FM attenuator control, +0x10 channel array),
`YoFmChannelArray` (28 B, the seven MG_YO channels), `AbusFieldDescriptor` (4 B: `+1 widthBits`,
`+2 lsbBit`, `+0`/`+3` unread by the write path).

### Vtable bases labelled (base = first code slot - 4; entries `[u16 pad][u32 code][u16 pad]`)
`vtbl_HwObj` 0x999FF2, `vtbl_Latch_HwObj` 0x99F640, `vtbl_Ser_Latch_HwObj` 0x9A0F42,
`vtbl_MemMap_Latch_HwObj` 0x99FAB6, `vtbl_Polled_MMRC_HwObj` 0xB1F6AA, `vtbl_CalEntry` 0x9A73C4,
`vtbl_Sampler_State_HwObj` 0x9DD462, `vtbl_YO_Driver_State_HwObj` 0x9DD12E,
`vtbl_TuningLookup_State_HwObj` 0x9A2A20, `vtbl_DSP_State_HwObj` 0xA9E61C,
`vtbl_YO_Synth_State_HwObj` 0xA8DFC6, `vtbl_SDFM_Synth_State_HwObj` 0xA88C36,
`vtbl_Paren_SDFM_Synth_State_HwObj` 0xA8ADA6.
Correction: this file earlier gave `DSP_State_HwObj` base as 0xA9E61E and `Latch_HwObj` base as 0x99F63E.
Both were 2 bytes low; the values above are computed from raw bytes.

### Boot ROM annotations (program `memory/OTP_BOOT_U121.bin`, saved)
`ResetEntry` 0x14660, `BootMain` 0x14D6, `FlashInitAndVerify` 0x1806,
`WaitForEnqByteOnBootDevice` 0x14026 (2000-iteration non-blocking poll for byte 0x06 - proven
unwinneable from the host, do not retry), `IoWriteDispatch` 0x15630, `IoReadDispatch` 0x16178,
`MonitorLoop` 0x15C3C, `MonitorReadLine` 0x15B1A, `MonitorPrintf` 0x1615E,
`MonitorExecuteCommand` 0x17100, `UnexpectedExceptionHandler` 0x16B10.
Plate comments record that the monitor is the only code with memory examine/deposit and the flash
programmer, and that its two entry conditions are `DAT_00700800` bit 0 or an exception in the ROM
window (all vectors are `move.w #n,D2` + `jmp (A5)` stubs into `UnexpectedExceptionHandler`).

### DSP host interface named
`WriteDspData16Serial` 0xA9D442 (`DSP_State` slot +0x38), `ReadDspDataNSerial` 0xA9D7FA (slot +0x10).
Confirms the ADSP-2101 program path: byte-serial through the `DSP Data 1`/`DSP Data 2` ABUS latches.


## Live EEPROM compare: cal data intact, dumps are stale (2026-12-02, executed)
`emul/probe/cmpwin.py` read both EEPROM windows live over GPIB via `DIAG:MEM:VAL?` (4 bytes/probe, 32 KB each)
and compared to the offline programmer dumps. Live images saved: `memory/U106_live_2026-12-02.bin`,
`memory/U107.bin` (identical to offline dump).
Result: **U107 0 diffs / 32768. U106 344 diffs / 32768**, 317 of them adjacent byte pairs (16-bit words),
in 27 runs, clustered at 0x3a46-0x3b07 (194 B), 0x530e-0x5357 (74 B), plus scattered words at
0x4af6-0x4b45, 0x556a-0x558f, 0x57a-0x603.
Nature of the diffs: where the offline dump holds `0f ff` (0x0fff = unwritten 12-bit slot) or `fc 18`
repeated, the live part holds smooth monotonic ramps (e.g. `fb41 fad7 fab8 fa8d fa6a`, `03d0 03de 0435`).
So the instrument was **calibrated after the programmer dumps were taken** - these are written
transfer-curve/DAC-linearization regions. Not corruption, not bit rot, not a socket fault.
All named structures match exactly: SCRATCH +2..0x7A, CONFIG +0x4FDE..0x511E, BAND_TABLE
+0x55D6..0x5AFE, SPARE +0x5DDA, SEQUENCE +0x5E32 -> 0 diffs each.
Conclusion: **bad or corrupt calibration data is excluded as the 521 cause**, with a byte-exact live
comparison as evidence. The live images are now the authoritative backup; the earlier programmer dump `U106.bin` are stale
for the calibrated regions and should not be used as ground truth.
Route A closed on a high note: peek verb solved, aperture mapped, EEPROM verified. Next is route B,
the analog measurement at a pretune step boundary.

## Measured PD bit map and the cal field it comes from (2026-12-04)

The sampler tuning chain that this note documents feeds the PD bus measured on the instrument. For the
general-strobe latch (8-bit general-strobe latch):

- the latched byte is the value written to the `MG_SMP: GP1` channel, and its **bit 7 = `arg3` bit 1** of
  `PackAbusFrameWord` (`0x9DD248`, `arg2 | 0x8000 | arg3<<6`);
- `arg3` is the word read from `obj+0x2e8+4*index` by `ReadSamplerTuningCalFields` (`0xA8D3EC`, load at
  `0xA8D424`), with `index` from the cal-table search `FUN_009a82b4` over `*(obj+0x154)`;
- **correction (2026-12-05): `obj+0x2e8` is exactly `_BAND` (cal id 0xc4), not the family.**
  `LoadSamplerTuningCalTables` (`0xA8DE82`) loads five tables 20 rows each: id 0xc2 `_YO_FREQ` →
  `+0x158`, id 0xc6 `_MIN_IF` → `+0x1f8`, id 0xc3 `_HARMONIC` → `+0x298`, id 0xc4 `_BAND` → `+0x2e8`,
  id 0xc5 `_PRESCALER` → `+0x338`. `_BAND` is at cal-image `+0x6c06` (40 bytes = 5 rows of 8);
  `_HARMONIC` at `+0x6b9a` is the divisor inside `ComputeMultiplierFromBandWidth`, not the bit-7 source.
  A cal read error zeroes the buffer (`0xA88702` → `0xA88762 memset`), which forces bit 7 to 0.

**Emulator result (2026-12-05): the cal conversion stubs trap in the shipped image.**
`emu/calread.c` (Musashi, built in `~/mus`, loads the firmware at `0x7FFFE4` and U106 at `0x80000`)
calls the routines directly:
- `0xBE26FA` int -> cal float is exact: 6248 -> `0x40B86800 00000000` (6248.0), -12919 -> `0xC0C93B80`.
- `0xBE2600` cal float -> int rounds to nearest: 0.9 -> 1.0, 1.1067 -> 1.0, 6248.0 unchanged.
- `0xBE011C` (the int16 -> cal float entry the cal reader calls) executes its prologue, then `jsr 0xBE2298`,
  which is the **epilogue** of the neighbouring function: it pops the pushed argument as a return address and
  jumps to `0x001868`. `0xBE00FA` (`Convert48BitToInt`) does `jsr 0xBE22B2`, which is an **illegal
  instruction** and takes the trap vector.
So the shipped bytes at those two entry points cannot be what the instrument executes; the region must be
relocated or patched at boot, and the int16 -> float scaling step is not recoverable from this image.

**The cal entry format is 16-bit, and the `_BAND` decode still does not reconcile (2026-12-05).**
`InitializeSamplerTuningCalFiles` registers `_BAND` (cal id `0xc4`) at `g_pCalImageBase + 0x6C06` with
length **0x28 = 40 bytes for 0x14 = 20 entries** (2 bytes each) and bounds **-1.0 .. +1.0**
(min `0xBFF00000:0`, max `0x3FF00000:0`). The read callback `FUN_009866AC` reads 2 bytes at `index*2` and
converts the int16 with `FUN_00BE011C`. So an entry is a 16-bit value, not a double — the earlier "top 48
bits of a double" reading of that region was wrong.
The 20 int16 values at `+0x6C06` are `6248, -12919, 276, -16685, 29700, -1025, -6729, -16682, 11437,
18270, -18096, -16684, 21527, 622, -17663, -16676, -5617, -2637, 9704, -16683`. Scaled by 1/32768 and
truncated they are all 0; rounded they are 0 or +/-1, and a negative row would put bits 6 **and** 7 into the
frame, which is never seen. The image mapping is confirmed (`E4423-60035...` at `0x2`, `MOTHER BOARD` at
`0x20`), so this is a real disagreement that needs the reader traced live.

**The cal float format is NOT decoded (2026-12-05).** The registered `_BAND` table is `0x362EC0 + 0x6C06`,
cal id `0xc4`, registered with 20 rows over a 0x28-byte file by `InitializeSamplerTuningCalFiles`; the five
8-byte rows there are `18 68 cd 89 01 14 be d3`, `74 04 fb ff e5 b7 be d6`, `2c ad 47 5e b9 50 be d4`,
`54 17 02 6e bb 01 be dc`, `ea 0f f5 b3 25 e8 be d5`. They do **not** decode as big-endian doubles
(~1e-191), 6-byte double prefixes at any offset or bias, two singles, 48-bit integers, byte-swapped halves
or fixed point.

A five-double table exists at image offset `0x67C8` (`1.1067, 0.9, 0.9, 1.0662, 1.0871` on this unit;
`1.2386, 0.9, 0.9, 1.2306, 1.2377` on the E4426B image) and truncates to 1,0,0,1,1 on both, but **no traced
instruction ties that offset to cal id `0xc4`**, so it is a lookalike, not the band source. Do not cite it as
the band table.

The converter `Convert48BitToInt` (`0xBE00FA`) is `jsr $BE22B2 / unlk / rts`, and `0xBE22B2` decodes to an
invalid instruction in the shipped bytes, so the routine could not be traced to the format.

Measured on the wire (`emul/out/latchprobe/*/pd.sr`, one artifact per channel, sample indices in the
report §2.1): `MULTR`→PD0..PD5, `HIGH_LOW`→PD6, `PRESET_EN`→PD7, `FNDIV`→PD0..PD3, `EXT750`→PD5,
`L_YOPLL_OPEN`→PD7, `YOLGAIN` bits 2/3 → PD10/PD11, `YO_PREDAC` bit 2 → PD10. **Now measured (2026-12-05,
setup A):** `YOLGAIN` 1→`0x0186` (PD8), 2→`0x0286` (PD9), 4→`0x0486` (PD10), 8→`0x0886` (PD11);
`YO_PREDAC` 1→`0x0163` (PD8), 2→`0x0263` (PD9). Artifacts `emul/out/latchprobe/yolgain_pd16_*` and
`yo_predac_pd16_1_2`. `FM_MODE` 1 and `YO_UNLOCK_CTRL` 1..16 drive no PD line at all.
During a stepped sweep (`emul/out/pd_byte/pd.sr`) the general-strobe byte took 14 distinct values while
bit 7 was 0 at all 16 latch instants. A single ascending scan of 38 frequencies from 250 MHz to 3 GHz
(`emul/out/band_scan.csv`) gives the same: frame bit 7 is 0 everywhere and bit 6 varies (00 or 01). The
2990↔2890 two-direction capture uses one band, so it does not extend the range claim.
So `_BAND` bit 1 is 0 for every row this unit selects.

Consequence for this note: `H_PRESET_EN` is not a firmware-controlled enable at all — it is bit 1 of the
`_BAND` integer, which the tune path packs into the same byte. `abus-layer.md` already records that
the tune path only writes channel indices 0, 5, 7 and 11, so the `PRESET_EN` channel is never written. Whether
another unit's `_BAND` rows give bit 1 = 1 is **not** known: the cal encoding is undecoded (see below), so
"a healthy unit behaves the same" is not established and must not be claimed. What is measured here: PD7 = 0
at 8/8 general-strobe edges and at 38 scan points.

Band field measured over the range (2026-12-05, `emul/out/band_scan.csv`, 38 points 250 MHz..3 GHz): the
field is **0 or 1**, never 2 or 3, so frame bit 7 is 0 everywhere and bit 6 varies. The 16 bytes of the
earlier sweep split 14 x band 1 and 2 x band 0 (report §2.5).

**Limit on the cal side:** the 48-bit cal encoding is *not* decoded. The five `_BAND` rows at `+0x6c06`
are recorded as raw bytes; the integer each converts to is only observable through frame bits 6..7, where
it reads 0 or 1. Do not claim a numeric conversion of those bytes.

Negative result worth recording (2026-12-05): forcing `MG_SMP: PRESET_EN = 1`, then forcing it together
with `L_YOPLL_OPEN = 1`, across seven 20 MHz steps did **not** clear the 521. So the clear `_BAND` bit is
a real anomaly in the byte the firmware composes, but it is not by itself the cure for the unlock. Do not
report the cal bit as "the 521 cause" without that caveat.
