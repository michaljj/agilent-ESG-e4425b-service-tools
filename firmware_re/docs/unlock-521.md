# Unlock / 521 firmware path

Status word accessors, poll closure, unlock-control channels, PIT tick, and the unlock-timer negative result.


## ABUS unlock status word — complete accessor set (RAM 0x362F54)
`get_xrefs_to 0x362f54` returns exactly 4 references, all inside three tiny accessors. There is **no other writer** anywhere in the image:
- **GetAbusStatusWord @0x982C82** — `link.w / move.l _362f54,D0 / unlk / rts` (read).
- **SetAbusStatusBit @0x982C94** — `moveq #1,D0 / move.l (0x8,A6),D1 / lsl.l D1,D0 / or.l D0,_362f54` (set bit D1).
- **ClearAbusStatusBit @0x982CA6** — `moveq #-2,D0 / move.l (0x8,A6),D1 / rol.l D1,D0 / and.l D0,_362f54` (clear bit D1).
All three are called by **CheckSynthUnlockStatus @0x96C04A** (10 xrefs to the setter, plus the getter). Consequence: the unlock word is a **software-maintained latch, not a hardware-mapped status register** — nothing else in firmware writes it, so a bit is raised by firmware itself (recorded during a poll) rather than by ABUS hardware. This bounds what the 521 path proves: it shows which device bit is posted as an error, not that the hardware line was sampled there. Hardware-level lock detection (SMP_YO_PHSLK / L_YOL_UNLK) is not represented by any distinct accessor in this image.


## MC68332 tick + interrupt source — CODE (found via new register labels)
Located by xref to the labels added in `MC68332_INTERNAL_MODULES`. All are **supervisor services entered via `trap #11`** (`__m68k_trap(0xb)`), i.e. part of the RTOS/BSP layer, not synth code:
- **SetPeriodicInterruptTimer @0x991A94** — `trap #11; PITR(0xFFFA24)=period; PICR(0xFFFA22)=0x650;`. PICR 0x650 = enable + divider. Callers: **FUN_00800494**, **FUN_0080052e** (exec/timer services).
- **SetQsmInterruptLevelVector @0x991AAC** — `trap #11; QILR(0xFFFC04) = level<<8 | vector;`. Caller: FUN_0099a1c2.
- **FUN_00991F1C** — writes `TRAMBAR` 0xFFFB04 (TPURAM base).
- `TPUMCR` 0xFFFE00 has **zero** xrefs ⇒ TPU module never configured; timing comes from PIT only.
**Bearing on the unlock-timer criterion:** synth code contains no local timeout — `CheckSynthUnlockStatus @0x96C04A` is purely status-bit driven. Any retune/unlock timeout must be an RTOS task delay driven by this PIT tick, i.e. above the synth layer. Confirming that requires a dynamic trace, not more static reading.


## Raw-pointer recheck: no 32-bit absolute reference exists to any unlock-path function
Scan of the whole image for the 4-byte BE encodings of 0x96C04A, 0x96C2A0, 0x96C358, 0x982C82,
0x982CA6, 0x991A94, 0x999F4C, 0x9C2F72, 0x9DCFE8, 0xA894BC, 0xA8B7AC: **zero hits for all**,
except 0x982C94 (`SetAbusStatusBit`) referenced twice from inside `CheckSynthUnlockStatus`
(0x96C074, 0x96C100). So the poll entry point is reached only by base-relative or computed
addressing, which static scanning cannot resolve. This is a search limit, not proof of absence.


## Lock detect / unlock-control channel registration � CODE (saved)
| VA | name | evidence |
|---|---|---|
| 0x99FF0E | **CreateAbusUnlockControlRegister** | factory called from 5 sites: `FUN_0097129e` @0x9716CC, `InitializeSynthDriver` @0x9728B4, `InitializeAbusSamplerChannels` @0x9DFE48, `InitializeVcoControlUnlockRegisters` @0xB350E6 and @0xB3512E |
| 0x9DFA86 | **InitializeAbusSamplerChannels** | 1044 B; registers `MG_SMP: FM_MODE` (0x9DFA23, ref @0x9DFD14) and `MG_SMP: YO_UNLOCK_CTRL` (0x9DFA67, ref @0x9DFE42); callees `CreateAbusMainGroupControl`, `CreateAbusUnlockControlRegister`, `FUN_009DD192` |
| 0xB34F22 | **InitializeVcoControlUnlockRegisters** | registers `dc: VCO ON OFF` (0xB34E8C @0xB34F7C), `dc: VCO OOL Intr Enable` (0xB34EDB @0xB350E0), `dc: VCO PSU Intr Enable` (0xB34EF3 @0xB35128) plus two `CreateAbusUnlockControlRegister` calls. Reachable: `FUN_0096F33C` @0x96F7EA -> `FUN_00B351B2` -> this |

Disassembly of the `MG_SMP: YO_UNLOCK_CTRL` creation, `InitializeAbusSamplerChannels` @0x9DFE26-0x9DFE56:

```
movea.l (0x4,A2),A0
jsr     (A0)                 ; mgr create-sub
addq.w  #0x8,SP
tst.l   D0
beq.b   0x009dfe54
move.l  _362c3c.D0,-(SP)     ; MG_SMP device
pea     (0x990244).l         ; field descriptor
pea     (0x1).w
pea     (-0x3dd,PC)          ; "MG_SMP: YO_UNLOCK_CTRL" @0x9DFA67
bsr.l   0x0099ff0e           ; CreateAbusUnlockControlRegister
adda.w  #0x14,SP
bra.b   0x009dfe56
clr.l   D0
move.l  D0,(0x2c,A3)         ; stored at MG_SMP dev offset 0x2c
```

So the YO unlock input is a hardware ABUS register channel: field descriptor `DAT_00990244`,
registered at MG_SMP device offset `0x2c`, created through the same factory that builds
`synth unlock ctrl` (string 0x9711AE, referenced by `InitializeSynthDriver` @0x9728AE /
`FUN_0097129e` @0x9716C6). This closes the "hardware lock detection is not represented by any
distinct accessor" claim.


## Unlock timer � CLOSED as a complete-call-graph negative, plus 3 renames (2026-12-01, saved)
Renamed: `FUN_0096EA60` -> **InitializeFmGainTrimCalFile** (registers `yo fm gain trim cal file`
0x96EA36 @0x96EB7C and `YO_FM_GAIN_TRIM` 0x96EA4F @0x96EBDA; callees `CreateCalFileObject`,
`CreateAbusCalEntry`; called only by `InitializeSynthSubsystem`).
`FUN_0097129E` -> **RegisterSynthDriverDevices** (2548 B; builds FM out-band level / in-band offset
DAC field descs 0x98FC78/0x98FC7C/0x990A02/0x990A0E, calls `CreateAbusUnlockControlRegister`,
`InitializeAbusSynthRegisters`, `FUN_00a8689e` Paren_Frac_N_control; called only by `FUN_0096BED8`).
`FUN_0096F33C` -> **InitializeSynthSubsystem** (dispatcher; calls `InitializeFmGainTrimCalFile`,
`InitializeRefCoarseDac`, and reaches `InitializeVcoControlUnlockRegisters` via `FUN_00B351B2`).

Full decompile of `PollAbusUnlockStatus @0x96C358` (408 B, previously only partially read) shows no
delay, no counter, no loop. It calls `CheckSynthUnlockStatus`, reads `GetAbusStatusWord`, and writes
ABUS record arrays at 0x3652A6-0x365366 / 0x365486 indexed by `DAT_0098FA80/FA94/FABC/FAE4`:

```c
CheckSynthUnlockStatus();
_DAT_003652f4 = DAT_008bfb54;
...
uVar4 = GetAbusStatusWord();
if ((uVar4 & 0x2000) == 0) {            /* reference locked */
  DAT_00362c81 |= 1 << (bVar2 & 7);
  *(uVar4*2 + 0x365366) = 0; *(uVar4*2 + 0x365356) = 0; *(uVar4*2 + 0x365346) = 0;
  WriteUnlockHoldoffRecords(2,0); WriteUnlockHoldoffRecords(1,0);
  *(uVar4*4 + 0x365486) = 5;
  ...
}
```

Complete callee closure of the poll path, from `get_functions fields=callees`:
`PollAbusUnlockStatus` -> {`CheckSynthUnlockStatus`, `GetAbusStatusWord`, `WriteUnlockHoldoffRecords`}
`CheckSynthUnlockStatus` -> {`FUN_009c368a`, `GetAbusStatusWord`, `GetAbusUnlockMessage`,
`PostStatusMessage`, `SetAbusStatusBit`}

No timer, delay, or sleep primitive appears anywhere in that closure. Combined with the earlier
finding that `0x362F54` is written only by `SetAbusStatusBit`/`ClearAbusStatusBit`, this is a bounded
negative over the whole call closure, not an absence-of-search.

The three `* Unlock Timer` strings (0x803A33 / 0x803A4F / 0x9C39C1) belong to the **reference** and
**digital-mod** subsystems, not the synth/YO path, and are reached only as UI descriptor-table
entries. They are not a synth unlock timeout.

