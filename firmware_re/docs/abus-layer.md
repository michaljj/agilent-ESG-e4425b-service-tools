# ABUS layer, HwObj classes, vtables, write path

Device/latch objects, vtable ABI, field descriptors, MG_SMP/MG_YO channel tables, QSPI, MMRC, and what is still not reversed at wire level.


## ABUS hardware-object (HwObj) class layer — recovered from static vtables
Vtable layout: entries 8 bytes (ptr + pad). Class-name string follows table.
- **`HwObj` base** vtable `DAT_00999ffc` @0x999FFC, 2 slots (`0x999F6C`,`0x999F3A`), name "5HwObj" @0x99A00C. Base ctor **ConstructHwObjectBase `FUN_00999E2E`** — sets `obj[1]=&DAT_00999ffc`, `*obj=param`, registers into manager list `FUN_009a8852`.
- **`Latch_HwObj`** vtable `DAT_0099f64a` @0x99F64A, 11 slots, name "11Latch_HwObj" @0x99F6A0:
  `+00 0x99F370 / +08 0x99F1A2 / +10 0x99F23E / +18 0xBEA0B4(pure-virt stub) / +20 0x99F2C6 / +28 0x99F306 / +30 0x99F34E / +38 0x99F358 / +40 0x99F360 / +48 0x99F368 / +50 0xBEA0B4`
  - **ConstructLatchHwObject @0x99ED78** — calls ConstructHwObjectBase, sets `+4=&DAT_0099f64a`, `+0x14`=width desc, `+0xc`=bus obj.
  - **InitializeLatchHwObject @0x99F102** — `obj+0x20 = ~(~0 << (*(byte*)(obj+0x14)+1 & 0x3f))` = bit-field mask; registers object into ABUS bus list `FUN_00a8a44` (id 8 sub-obj).
  - **SetLatchMaskedValue @0x99F1B8** — the write primitive: masks value, write-if-changed cache at `obj+0x1c`, dispatch `vtable+0x64`.
  - **SetLatchBuffer @0x99F2B4** / **GetLatchBuffer @0x99F2F4** — byte loops over SetLatchMaskedValue / `vtable+0x2c`.
  - **FUN_0099F190** — Latch dtor/attach: sets `+4=&DAT_00999ffc` (base), `FUN_00999F28`.
- **`Ser_Latch_HwObj`** (serial DATA/CLK/LATCH) vtable @0x9A0F42, 13 slots, name @0x9A0FAA. Serial-specific (non-inherited) slots: `+00 0x9A0FCE`, `+08 0x99F1C2`, `+10 0x9A0F36`, `+18 0x9A0D76`, `+28 0x9A0E22`, `+50 0x9A0E7C`, `+58 0x9A0EF4`, `+60 0x9A0D96`.
  - **SetSerialLatchBits @0x9A0E6A** — dispatch to bus obj (`obj+0xc` → `+4` → `vtable+0xac`/`+0x8c`) with bit-count from `*(obj+0x24)+0xb`.
  - **SetSerialLatchSecondWord @0x9A0EE2** — `vtable+0xb4` on bus obj, second word of field.
  - **GetLatchFieldWidth @0x9A0F2C** — `return *(obj+0x24)+8`.
- **`Ser_SBRC_HwObj`** (serial bus controller) vtable @0x99E480, 26 entries, name "214Ser_SBRC_HwObjNV" @0x99E55B. Several slots are pure-virtual stubs (`FUN_0099D260` returns void, `FUN_0099D272`/`FUN_0099D29E`/`FUN_0099D2A8` return 0) ⇒ abstract base; concrete pin driver unresolved.
  - **FUN_0099E1F6** — read-modify-write field: `obj+0x1e = (mask&val)<<lsb | ~(mask<<lsb)&obj+0x1e`, then `vtable+0x10c`; bracketed by AcquireBusSemaphore/ReleaseBusSemaphore.
  - **FUN_0099E27E** — field read: `mask & obj+0x1e >> lsb`.
  - **FUN_0099CE54** — serial transfer setup: `vtable+0x2c`/`+0x34` on `*(obj+8)` obj, `+0x4c`/`+0x54` assert/deassert.
- **Bus semaphore**: **AcquireBusSemaphore @0x9B1AC2** → `thunk_EXT_FUN_00BC4D92`; **ReleaseBusSemaphore @0x9B1AD4** → `thunk_EXT_FUN_00BC4DF6`. Wraps every bus transaction (OS mutex).
- **`MemMap_Latch_HwObj`** (memory-mapped/parallel ABUS) vtable @0x99FABE, 13 slots, name "18MemMap_Latch_HwObjNV" @0x99FAF6: `+00 0x99FB1C / +08 0x99F1C2 / +10 0x99F370 / +18 0x99F8C2 / +20 0x99F23E / +28 0x99F92A / +30 0x99F96E / +38 0x99F9BA / +40 0x99FA50 / +48 0x99FA06 / +50 0x99F360 / +58 0x99F368 / +60 0x99F8E2`.
  - **SetMemMapFieldGeometry @0x99F918** — `bus=[o+0xc]; [bus.vtable+0x2c](bus, desc[2], desc[1])` = program field shift/width into MMIO bus object.
  - **ReadMemMapField @0x99F9A8** — `[bus.vtable+0x3c](bus, desc[2], x, y, desc[1])`.
  - **WriteMemMapField @0x99F9F4** — `if (len) { [bus.vtable+0x4c](bus, len, addr, data); *errorflag=0; }` — the concrete MMIO write call.
  - ⇒ ABUS write chain fully named down to the bus-object slot: `SetLatchMaskedValue @0x99F1B8` → `Latch_HwObj` vtable+0x64 → `MemMap_Latch_HwObj` `WriteMemMapField @0x99F9F4` → bus obj `vtable+0x4c` (MMIO poke). Bus-object class implementing `+0x2c/+0x3c/+0x4c` is bound at runtime (labeled).
- **`Polled_MMRC_HwObj`** (concrete polled MMIO bus object) vtable @0xB1F6B2, **12 entries, name @0xB1F6CA**. Entry layout: 8 bytes = `[short delta @+0][code ptr @+4]` — matches firmware idiom `(**(code**)(vtable+off+4))(*(short*)(vtable+off)+obj, ...)`. Slots: `+00 0xB1F6F0 / +08 0x99DB52 / +10 0x99E010 / +18 0xB1F448 / +20 0x99DB8E / +28 0x99DC00 / +30 0xB1F468 / +38 0x99DDD4 / +40 0x99DF08 / +48 0x99DF50 / +50 0x99DF98 / +58 0x99DFD4`.
  - **WritePolledMmrcField @0x99DF3E** (slot +0x48) — **bottom of the ABUS write chain**: `AcquireBusSemaphore(o+0xc); FUN_00be2ffe(*(int*)(o+0x28)+off, val, size); ReleaseBusLockRestoreIpl(o+0xc);`
  - **ReadPolledMmrcField @0x99DBEE** (slot +0x28) — masked field read w/ IPL lock; merges live MMIO bits (`**(byte**)(o+0x28)` / `**(ushort**)(o+0x28)` by width selector `o+8`) with shadow `o+0x30` using per-bit mask from `*(o+0x2c)+6`.
  - **WriteMmioRegisterWindow @0xBE2FFE** → `jsr 0xBE3260` (Ghidra mis-renders this target as `func_0x013E3244`, an address outside the image; disassembly at 0xBE300E shows the true `jsr 0x00be3260.l`). **CopyBytesToDeviceWindow @0xBE3260** is an overlap-aware **byte copy** into `*(o+0x28)+off` — i.e. the ABUS write is a plain memory-mapped block copy into a device register window.
  - **Conclusion (code-backed, corrects earlier guess)**: there is **no DATA/CLK/LATCH bit-bang loop in firmware**. ABUS writes = masked field compose (`SetLatchMaskedValue @0x99F1B8`) → MMRC slot (`WritePolledMmrcField @0x99DF3E`) → IPL-7 lock (`ReleaseBusLockRestoreIpl @0x992344`) → byte copy into MMIO window (`WriteMmioRegisterWindow @0xBE2FFE` → `CopyBytesToDeviceWindow @0xBE3260`). Pin strobing is done by the **MC68332 QSPI peripheral**, now code-verified (this replaces my earlier PLA/GAL guess, which was inference): **ProcessQspiTransferDescriptor @0x99AE12** and **WriteQspiCommandRams @0x99B226** load the QSPI transfer/command RAMs (`*QSPI_TR` 0xFFFD20, `*QSPI_CR` 0xFFFD40) from a descriptor array at `obj+0x160`/`obj+0x180` (count `obj+0x21`) then write `SPCR0` 0xFFFC18; **WaitQspiTransferComplete @0x99B27C** spins on `SPSR` 0xFFFC1F bit7 and clears it; **InitializeQspiRegisters @0x99A804** sets up `SPSR`/`SPCR0`. So DATA/CLK/LATCH timing is QSPI hardware, not firmware looping. Any claim of a firmware bit-bang is retracted.
  - **ReleaseBusLockRestoreIpl @0x992344** — `if (DAT_003633d0=='\0') { save=FUN_009938b2(7); release_OS_lock(o); FUN_009938b2(save); } else FUN_00992312(o);` = **IPL-7 mask save/restore**, i.e. bus lock raises CPU interrupt priority, distinct from the OS semaphore `AcquireBusSemaphore @0x9B1AC2`→`EXT_FUN_00BC4D92` / `ReleaseBusSemaphore @0x9B1AD4`→`EXT_FUN_00BC4DF6`.
- **Hardware block naming (public IC datasheets, names only — not firmware evidence)**: CPU `MC68332` (MCU-MC68332ACFC16-20.pdf); co-download DSP `ADSP-2101` (adsp-2101.pdf) whose **Host Interface Port** uses multiplexed HA[7:0] with HMD0 selecting RD/WR vs RWS/HDS strobing and HWAIT handshake — matching the 3-phase address/data/strobe transfer + handshake compare observed in `FUN_0099CE54` (`return ~((byte)a ^ b) & 1`) and `DSP_Latch_HwObj` vtable @0x9DD8FE. Firmware behaviour claims come only from the decompiled code above.
- **RESOLVED**: the ABUS write leaf is `CopyBytesToDeviceWindow @0xBE3260` (MMIO byte copy), not a bit-bang — see `WriteMmioRegisterWindow @0xBE2FFE` above.


## YO_Driver vs Sampler_State classes — CORRECTED (earlier label was wrong)
**Correction**: the 0x9DD2xx–0x9DD3xx slots below were first labelled `YO_Driver_State_HwObj`. Wrong. Ctor `FUN_009DD1D6` sets `obj+4 = &DAT_009dd46c`, and that table's name string @0x9DD47A is **`Sampler_State_HwObj`**. So those slots are Sampler, and the earlier "pretune kick" naming is **withdrawn as unproven** (renamed to what the code shows).

### `Sampler_State_HwObj` (vtable `DAT_009dd46c`, name @0x9DD47A, ctor `FUN_009DD1D6`)
- **FUN_009DD1F6** — init: child field `+0x14 = 0x80e0`, `+0x18 = 0x888` via `SetLatchMaskedValue`.
- **FUN_009DD2D0** — `RefreshLatchFromBus(o); SetLatchMaskedValue(child+0x14, v);`
- **FUN_009DD300** — `RefreshLatchFromBus(o); SetLatchMaskedValue(child+0x14, EncodeSamplerTuneWord(o,a,b));` = sampler tune-word write path.
- **FUN_009DD33A** — `SetLatchMaskedValue(child+0x1c, v)`.
- **SetSamplerField2C @0x9DD3BA** — `SetLatchMaskedValue(child+0x2c, 1)` (was mis-named AssertPretuneKickLatch).
- Probes already run and exhausted in this region — do not repeat: `FUN_009dd99a` (ctor, `+4=&DAT_009ddb10`, base `FUN_00a9658c`, fields `+0x1bc/+0x1c0/+0x1c1`) is an `Lnf_*` source-object ctor, **not** a YO driver writer. All 8 zero-caller slots `FUN_009de01e`–`FUN_009de3ba` are likewise `Lnf_*`/ALC, verified earlier.
- **ClearSamplerField2C @0x9DD396** — `if (cRam00365904=='\0') SetLatchMaskedValue(child+0x2c, 0)` (was mis-named ReleasePretuneKickLatch).
- **RefreshLatchFromBus @0x9DD358** — `v=[bus vtable+0x2c](bus); SetLatchMaskedValue(*(o+0xc), v);` read-back of shadow latch.
- **EncodeYoDriverWord @0x9DD248** — `return v | 0x8000 | n << 6;` (bit15 set, field at bit 6).
- **EncodeSamplerTuneWord @0x9DD2AA** — `return (-n & 0xf) | 0x880 | v << 4;`

### `YO_Driver_State_HwObj` (name @0x9DD146, vtable `DAT_009dd138`)
- **CreateYoDriverStateObject @0x9DCF82** — `FUN_009a139e(o,name,0); o+4 = &DAT_009dd138; o+0xc = child1; o+0x10 = child2; o+0x14 = child3;` = the 5-arg factory that binds three child objects (the YO DAC/driver channel objects) to the YO driver state object. `SetYoDriverDacCodeFromCal @0x9DCFE8` then writes into `*(o+0x10)`.
- **ConstructYoDriverStateObject @0x9DCFC8** — 2-arg ctor variant, same vtable.
- **FUN_009DCFDA** — dtor: restores vtable then base `FUN_009a142c`.
- **SetYoDriverDacCodeFromCal @0x9DCFE8** — the YO driver DAC code from cal, real code:
  `FUN_009a144c(o); [LAB_009a733e_2](_DAT_00362c96, 0xbe, 3, &lc); SetLatchMaskedValue(*(o+0x10)+0x14, FUN_00be00fa(lc,l8)); [LAB_009a733e_2](_DAT_00362c96, 0xbe, 4, &lc); SetLatchMaskedValue(*(o+0x10)+0x18, FUN_00be00fa(lc,l8));`
  ⇒ reads **cal entry 0xBE**, sub-indices 3 and 4, float→int via `FUN_00be00fa`, writes two YO-driver latch fields.


## Descriptor table at 0xA8ADA8 - why the tuning cluster shows zero xrefs
Raw scan found 73 external pointers into 0xA86000-0xA8A000, clustered in a table starting `0xA8ADA8` (8-byte stride, pointers at +2/+3, e.g. `0xA8ADAA -> 0xA8AECE`, `0xA8ADB2 -> 0xA890D0`, `0xA8AE02 -> 0xA894CE`). Ghidra never defined this as data, so it produced no references. Consequence: **"zero xrefs" for the 0xA86-0xA89 tuning cluster is an artifact of undefined data, not proof of absence** - earlier absence arguments built on zero-xref counts are weakened and must be re-checked before reuse.
Table base itself has no absolute pointer; reached by base-relative addressing (A4/A5 displacement), which static scanning here cannot resolve. Labeled gap.
Verified `0xA894BC` prologue is genuine (`4e56 ffac` = `link.w A6,-0x54`; `48e7 3f3c` = `movem.l {A5 A4 A3 A2 D7-D2},-(SP)`), so the boundary is right and `0xA894CE` is mid-function, not an alternate entry.
Plan: reach the unreachable cluster by calling VAs directly in the WSL Musashi harness (task-5).


## MG_SMP node registration - CODE (2026-12-01, closes the PRESET_EN lead)
**InitializeAbusSamplerChannels @0x9DFA86** (1044 B; callers InitializeSynthDriverSet1 @0x96BF9E,
Set2 @0x96BFCA) registers ALL 12 MG_SMP channels into device _DAT_00362c3c via
CreateAbusMainGroupControl(group,name,_362c3c,fieldDesc,ctrlDat), slots puVar1[0..0xb]:
0 GP1 0x9DF9BA | 1 MULTR 0x9DF9C6 | 2 HIGH_LOW 0x9DF9D4 | **3 PRESET_EN 0x9DF9E5** |
4 YO_PREDAC 0x9DF9F7 | 5 GP2 0x9DFA09 | 6 FNDIV 0x9DFA15 | 7 FM_MODE 0x9DFA23 | 8 EXT750 0x9DFA33 |
**9 L_YOPLL_OPEN 0x9DFA42** | 10 YOLGAIN 0x9DFA57 | 11 YO_UNLOCK_CTRL 0x9DFA67 (via
CreateAbusUnlockControlRegister @0x99FF0E, group id 0x26 not 0x2c). Then FUN_009dd192(group,
"Sampler" 0x9DFA7E, table) builds the Sampler object.
Field-descriptor table = 0x990218 + slot*4 (inline 4-byte descriptors, NOT pointers; that is why
absolute-pointer scans found nothing). Raw BE words read this session:
GP1 0x0C1000C | MULTR 0x010004 | HIGH_LOW 0x010001 | **PRESET_EN 0x04010001** |
YO_PREDAC 0x05010001 | GP2 0x07010004 | FNDIV 0x08010001 | FM_MODE 0x10010004 |
EXT750 0x0C01000D | **L_YOPLL_OPEN 0x00100007** | YOLGAIN 0x00100006 | UNLOCK_CTRL 0x07010003.
Structure (observed, semantics UNVERIFIED): middle byte constant 0x10 in every 24-bit form; low byte
varies 01/03/04/06/07/0D; high byte looks like an ABUS sub-address (PRESET_EN=0x04, YO_PREDAC=0x05).
ctrl-dat at 0x990d7a read as 12-byte stride gave identical rows (06 or 07 at byte 5) - stride is
WRONG, re-derive before use.
CONSEQUENCE: PRESET_EN and L_YOPLL_OPEN are fully registered ABUS nodes, so "firmware never enables
it" cannot mean "node missing". Next step: decode one descriptor against a node with known hardware
behaviour (YO_PREDAC, which the notes confirm works) to learn the bit layout, then compare PRESET_EN.


## MG_SMP channel table: which channels firmware actually writes (2026-12-01, CODE)
`InitializeAbusSamplerChannels @0x9DFA86` builds 12 channel objects into a table object (mgr sub-id
0x30) at A3+0x00..0x2c, then hands it to `FUN_009DD192`, whose ctor sets vtable `DAT_009dd46c`
(`Sampler_State_HwObj`) and stores table at `o+0xc`. That Sampler object is `_DAT_00362bd8`.
Table index = offset/4: 0 GP1, 1 MULTR, 2 HIGH_LOW, 3 PRESET_EN, 4 YO_PREDAC, 5 GP2, 6 FNDIV,
7 FM_MODE, 8 EXT750, 9 L_YOPLL_OPEN, 10 YOLGAIN, 11 YO_UNLOCK_CTRL.
`get_xrefs_to 0x362bd8` returns 24 refs in exactly 6 functions (`FUN_0097b0d4`, `FUN_00a8b51e`,
`FUN_00a8c978`, `FUN_00a8c9d6`, `SetYOSynthSweepBands`, `BuildYOSynthSweepTables`); every one calls
only these Sampler_State methods, and the indices they touch are:
| fn | writes |
|---|---|
| `FUN_009DD1F6` (init) | table[0]=0x80e0, table[5]=0x888 (unmasked entry) |
| `FUN_009DD2D0` | refresh, table[5]=v |
| `FUN_009DD300` | refresh, table[5]=`EncodeSamplerTuneWord` |
| `FUN_009DD33A` | table[7] (FM_MODE) = v |
| `RefreshLatchFromBus @0x9DD358` | table[0] from bus read-back (bus vtable+0x28) |
| `SetSamplerField2C @0x9DD3BA` / `ClearSamplerField2C @0x9DD396` | table[11] (YO_UNLOCK_CTRL) = 1 / 0 |
| `FUN_009DD418` | table[0]=YO-driver word, table[5]=sampler word (via `lea $99f1ca` = mid-function entry of `SetLatchMaskedValue`, which skips the `and.l (0x20,A2),D2` mask step) |
So indices 1, 2, 3, 4, 6, 8, 9, 10 are never written by any code in this image.
**PRESET_EN (index 3) is never written.** YO_PREDAC (index 4) is likewise never written — so the
known-good reference the previous session asked for is not "written vs unwritten"; both are unwritten.
GP1/GP2 carry 16-bit words (0x80e0 / 0x888 / `v|0x8000|n<<6`) through the unmasked entry, which is
why their width-1 descriptor does not contradict the data.
Descriptor layout, proved by caller-side disassembly with no vtable assumption:
- `InitializeLatchHwObject @0x99F102`: mask `= ~(~0 << d[1])` → **d[1] = field width in bits**
  (correction: earlier note said `d[1]+1`; it is d[1]).
- Bus method `FUN_0099E1F6` (bus vtable+0x80): `lsb = d[2]`, `width = d[1]`, builds
  `(mask<<lsb)` into the `bus+0x1e` shadow, then commits via bus vtable+0x108. → **d[2] = lsb**.
- All 12 MG_SMP channels have d[1]=1, d[2]=0 → single bit at bit 0. **d[0] and d[3] are read by
  nothing in the write path**, so a "wrong sub-address in the descriptor" cannot be the fault: the
  byte is inert. Node/address selection lives in the bus object (`bus+0xc`, `bus+0x1a`), not the
  descriptor.
ctrl-dat record is 12 bytes/row. MG_YO block starts 0x990d6e (12 rows, ends 0x990dfe where the
MG_SMP block starts, all MG_SMP rows carry 0x19). Per row only byte +5 is nonzero (6 for rows
GP1..PRESET_EN, 7 for YO_PREDAC..YOLGAIN); bytes +0,+2,+8,+0xa,+0xb are all zero, so
`GetLatchFieldWidth` (byte at ctrl+8) returns 0 and `SetSerialLatchBits` (signed byte at ctrl+9/0xb)
sees 0. Meaning of +5 unresolved — no code found that reads it.
UNRESOLVED TOOLING QUESTION (do not trust slot-numbering claims until settled): every vtable in this
image stores code pointers at `obj+4 + 2 + 8k` (layout `[u16 delta][u32 code][u16 pad]`), verified
byte-for-byte on `DAT_00999ffc`, `0x99F64A`, `0x9A0F44`, `0x9A10DA`, `0xAA02C0`, `0x9DD46C`. But all
dispatch sites use `lea (off,A3)` with off ≡ 0 (mod 8) plus `movea.l (0x4,A0),A0`, i.e. they read the
code pointer at `obj+4 + off + 4`, which is 2 bytes above any code slot. For `SetLatchMaskedValue`
(0x99F1EA: `41EB 0060` / `2068 0004`) the computed target lands inside the class-name string. So the
"+0x64 write slot" attributions in earlier sections of this file are not verifiable and must be
re-derived, or the ABI has a rule not yet identified. Caller-side argument/register evidence above is
unaffected.


## Node-config decode + diagnosis pivot (2026-12-01)
MG_SMP bus object built by `FUN_00AA0112 @0xAA0112` → `FUN_0099E59E` → `FUN_0099E150` →
`FUN_0099B9F4`. Field assignment proved from those four ctors:
`obj+0x1a = 0x98FB2A`, `obj+0x22 = 0x15`, `obj+0x26 = 0`, `obj+0x28 = 0x98FB98`, `obj+0x2c = 0x98FB60`,
and `0x98FABC` passed into `FUN_0099B9F4` (byte 0 there = 0x15, same as param_7).
Table contents read this session:
- `0x98FB2A`: **seven 6-byte records**, `[u16 0][u16 1][u8 a][u8 b]`:
  `1f10, 1f11, 0f11, 0111, ff0c, 0712, 0712` (then zeros).
- `0x98FB98` / `0x98FB60`: 8-byte records, `02 00 00 00 00 01 00 00` / `00 01 00 00 00 00 00 00`
  repeating — periodic timing/hold parameters, not node addresses.
- The commit path `FUN_0099E1F6` (bus vtable+0x80) uses only `u16@obj+0x1a` (record 0 = `0000`) and
  `byte@obj+0xc` — so **all 12 MG_SMP channels share one bus object and one addressing record**.
  Per-channel differentiation in the descriptor is only (lsb=0, width=1). Consequence: the
  12 channels cannot be 12 distinct bits of one shadow word under this model; the remaining
  candidate discriminator is the ctrl-row byte +5 (6 or 7) as an index into the 7-record table at
  `0x98FB2A` — note PRESET_EN=6 is in range, YO_PREDAC=7 is **out of range** for 7 records.
  Not settled; do not report as fact. Scope: this is about the firmware-side shadow/commit model, not about
  which PD line a channel write moves — that part is measured (§2.1/§2.2 of the report) and is not affected.
Decisive point for the actual fault: on a working instrument the firmware also never writes
PRESET_EN or YO_PREDAC (proved earlier: only indices 0, 5, 7, 11 are ever written). Therefore a
missing firmware write **cannot** be the difference between working and broken. Hypothesis
"firmware never enables it" is void as a diagnosis.

Confirmed on the box 2026-12-05: forcing `MG_SMP: PRESET_EN = 1`, then `PRESET_EN` with `L_YOPLL_OPEN = 1`,
across seven 20 MHz steps did **not** clear the 521. `H_PRESET_EN` is bit 1 of the `_BAND` cal integer
packed into the tune byte, not a driven enable; the report's §12 is written that way.
*(Service-guide ABUS voltage table and block-diagram excerpt omitted; refer to the official Agilent ESG Service Guide for A23 Sampler ABUS reference voltages.)*
Next step is therefore a hardware measurement, not more RE: probe the A23 nodes above against the
table, and check the U106 DAC-transfer curves for the failing band.


## Vtable ABI RESOLVED — the "anomaly" was a wrong table base (2026-12-02, byte-verified)
An earlier note said the vtable/ABI mismatch was statically unresolvable. It is resolved, and it
was a parsing error, not a firmware property.

Entry layout is 8 bytes: `[u16 pad][u32 code][u16 pad]`, so code slots sit at `base+4+8k`.
Raw bytes, `Latch_HwObj` (Ghidra label `DAT_0099f64a`):

```
0099f640  00 00 00 99 f1 c2 00 00  00 00 00 99 f3 70 00 00
0099f650  00 00 00 00 00 99 f1 a2  00 00 00 00 00 99 f2 3e
```

Code longs are at `0x99F642 + 8k`, therefore the **table base is first-code-slot minus 4**
(`0x99F63E` here). Ghidra's `DAT_` labels point at the second code slot, not the base, which is why
`base+off+4` appeared to read 2 bytes above every code slot. With the base corrected, all 1260
dispatch sites (`movea.l (0x4,A0),A0` + `lea (off,A0)`, `off ≡ 0 mod 8`, then read `+4`) are
consistent, and the earlier `vtable+0x64`-style slot claims are structurally sound again — re-verify
any specific slot number against `base+4+8k` before quoting it.

No absolute 4-byte immediate for a table base exists anywhere in the image (`0x99F63E`,
`0x99F642`, `0xA9E61E`, `0xA9E622` all zero hits), so ctors install vtables through base-relative
addressing. That is the reason pointer scans for table bases fail.


## SCX6206 has no loadable config; ABUS wire-level frame still NOT reversed (2026-12-02)
Public SCX6206 gate-array datasheet: SCX6206 = HP masked gate array, 600
equivalent gates, 40 I/O, 59 signal pins, macro library is plain cells (NAND/NOR/NAND-NOR, D latches,
R/S latches, D/JK/T flip-flops, `C194` 4-bit shift register, `C151`/`C138` mux/demux, counters). Fixed
at fabrication. **There is no startup configuration to load into it and no firmware blob for it** - any
"does the CPU initialise the SCX" question is answered no: the CPU only supplies its inputs.
What IS fully reversed is the CPU-side write path:
`SetLatchMaskedValue 0x99F1B8` (mask field, write-if-changed cache) -> `Latch_HwObj` slot ->
`MemMap_Latch_HwObj.WriteMemMapField 0x99F9F4` or `Polled_MMRC.WritePolledMmrcField 0x99DF3E`
-> `ReleaseBusLockRestoreIpl 0x992344` (IPL-7) -> `WriteMmioRegisterWindow 0xBE2FFE` ->
`CopyBytesToDeviceWindow 0xBE3260` byte copy into a device window in the 0x700000 aperture.
Serial timing generation is MC68332 QSPI, not bit-banging: `InitializeQspiRegisters 0x99A804`,
`ProcessQspiTransferDescriptor 0x99AE12`, `WriteQspiCommandRams 0x99B226` (transfer RAM 0xFFFD20,
command RAM 0xFFFD40, SPCR0 0xFFFC18), `WaitQspiTransferComplete 0x99B27C` (SPSR 0xFFFC1F bit7).
Per-node data registered at startup: 4-byte field descriptors (`AbusFieldDescriptor`: +1 widthBits,
+2 lsbBit, +0/+3 unread by the write path) and per-bus-object records at `DAT_0098FB2A` (seven 6-byte
records `[u16 0][u16 1][a][b]`) plus hold/timing tables `DAT_0098FB98`/`DAT_0098FB60` (8-byte rows).
What is NOT reversed: the on-wire ABUS frame - which bits are node address vs data vs strobe, and how a
channel maps to a node address. Blocker is concrete: all 12 MG_SMP channels share ONE bus object and
ONE addressing record, and in the write path each differs only by (lsb=0, width=1). The remaining
per-channel discriminator found so far is ctrl-row byte +5 (6 for GP1..PRESET_EN, 7 for YO_PREDAC..
YOLGAIN), whose meaning is unknown. Byte +5 of the ctrl record is read by nothing in the write path
either, so the mapping is resolved inside the bus object at runtime.
Observability limit: live `DIAG:MEM:VAL?` of the ABUS windows (0x701200-0x702FFF) returns 0xFF -
outputs only. So the frame cannot be decoded from the instrument side; it needs a probe on the ABUS
while a known latch write is issued.
Also confirmed: no absolute reference to PTD/DDRD/DRDD exists in the image, so H_PRESET_EN is generated
from the ABUS cycle itself by the GLU, not by a GPIO write.

## Measured PD bit map (2026-12-04, instrument)

Method: `emul/probe/latchprobe.py <channel> <values> --time 14 --dwell 1.2` — reads the original value,
writes one `MG_SMP` field through `DIAG:LATCH:SEL` + `DIAG:LATCH:VAL`, captures `PD0..PD7` with the
SLogic16 at 10 MHz, restores the original in a `finally` block. One artifact per channel under
`emul/out/latchprobe/<channel>/pd.sr`. Every run below moved exactly one PD line per bit written.

| channel | PD line(s) | evidence |
|---|---|---|
| `MG_SMP: MULTR` | PD0..PD5 (bit n → PDn) | `multr/pd.sr` (PD0), `multr_bits/pd.sr` (PD1, PD2, PD3, PD5; PD4 lead dead) |
| `MG_SMP: HIGH_LOW` | PD6 | `high_low/pd.sr` |
| `MG_SMP: PRESET_EN` | PD7 | `preset_en/pd.sr` |
| `MG_SMP: FNDIV` | PD0..PD3 | `fndiv/pd.sr` (values 1,2,4,8) |
| `MG_SMP: EXT750` | PD5 | `ext750/pd.sr` |
| `MG_SMP: L_YOPLL_OPEN` | PD7 | `l_yopll_open/pd.sr` |
| `MG_SMP: FM_MODE` | **no PD line** | `fm_mode_1_pd16/pd.sr` — value 1 takes (readback +1) and the bus does not move |
| `MG_SMP: YO_UNLOCK_CTRL` | **no PD line**, 1-bit field | `unlock_ctrl_pd16/pd.sr` — 1 takes, 2/4/8/16 read back as 1, bus does not move |
| `MG_SMP: ABUS` | **PD12..PD15** | `abus_pd16/pd.sr` — 1→`0x1886` (PD12 `ABUS_ENABLE`), 2→PD13, 4→PD14, 8→PD15, 16 rejected |
| `MG_SMP: YOLGAIN` bits 0/1 | **PD8/PD9** | `yolgain_pd16_1_2`: 1→`0x0186`, 2→`0x0286` |
| `MG_SMP: YO_PREDAC` bits 0/1 | **PD8/PD9** | `yo_predac_pd16_1_2`: 1→`0x0163`, 2→`0x0263` |

Consequences for this note's earlier caution: `PD7` is shared between `U52` (`H_PRESET_EN`, clocked by
`GENERAL PLL STROBE`) and `U50` (`L_YOPLL_OPEN`, clocked on the other strobe), so the wire level alone
never identifies which latch took it. The per-channel→PD-bit part is now measured.

**PD4 correction (2026-12-05):** the earlier "PD4 never registers" reading was the analyser, not the board.
With the D0/D4 leads swapped, `GP1 = 16` drives bit 0 high on the channel that carries PD4, and PD0
disappears on the other one. The analyser's D4 input is dead; PD4 itself is healthy. Do not cite a missing
multiplier bit from those runs.

**IOCHIP unlock inputs measured (2026-12-05):** pins 19 (`I0`) and 20 (`I1`) wired to pod D14/D15.
`I0` (D14) is **constant high** (0 edges) in both captures. `I1` (D15) idles **low** and goes high for
**24-25 ms after every FREQ write**: six such pulses in `emul/out/iochip/iochip.sr` (5 steps) and nine in
`emul/out/iochip2/iochip.sr` (8 steps + restore). Script `emul/probe/iochip_capture.py`. These are gate
outputs after the hardware lock-detector buffer chain, not the raw `L_*_UNLK` nets, so the polarity is recorded, not mapped.

**ABUS node question closed (2026-12-05): there is no node/sub-address.** The analog tap is a DG408
(`U55`) selected by the four-bit `MG_SMP: ABUS` field: bit0 → PD12 `ABUS_ENABLE`, bit1 → PD13 `ABUS_0`,
bit2 → PD14 `ABUS_1`, bit3 → PD15 `ABUS_2`, all clocked into `U51` on `STROBE_2` rising. EN=0 opens no
switch; EN=1 selects switch 1..8 = `YO_PHSLK`, `ABUS_VLO_TUNE`, `ABUS_VCO_BIAS`, `ABUS_+525V`,
`ABUS_+8V`, `ABUS_+4.5V`, NC, GND (operator's truth table, reproduced by measurement). The earlier
"node/sub-address" framing was wrong; `notes/cal-data.md` and the report carry the corrected version.

**Strobe-aligned check (2026-12-05, GEN_PLL_STROBE on D14):** `emul/out/strobe_pd7/pd.sr`, 8 rising
edges, PD7 = 0 at **8/8**, bit 6 = 1 at all eight, bytes `0x60 5e 5c 5a 58 56 54 62`. So PD7 is 0 at the
latch instant itself, not merely between writes.

Measured on the U52 byte during a real sweep (`emul/out/pd_byte/pd.sr`, 16 general-strobe events):
`PD7` = 0 at 16/16 while `PD5..PD0` took 14 distinct values, i.e. the byte is written every step and the
`H_PRESET_EN` bit is always 0.
