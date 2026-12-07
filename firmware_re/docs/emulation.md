# Musashi emulation

Build recipe, API quirks of this tree, and executed boot results for both routes.


## Dynamic-trace route (WSL) — build unblocked
Earlier Musashi build failed on MSYS2 gcc 14.2 (unconditional `floatx80_*` softfloat refs, ld exit 5). On **WSL Ubuntu 24.04, gcc 13.3.0** the tree at `/d/Repos/downloaded/Musashi` compiles cleanly (`make` exit 0, `m68kcpu.o`/`m68kops.o`/`m68kdasm.o` produced). Harness must live outside the user's tree; build in `/tmp/mus`.


## Musashi API corrections for THIS tree (compile errors, verified)
- enum names are `M68K_CPU_TYPE_68020` (NOT `M68K_CPU_68020`)
- there is no `m68k_reg` type - drop it; use `m68k_set_reg()`/`m68k_get_reg()` only
- `m68k_execute()` here takes an argument ("too few arguments") - check its real prototype in `m68k.h` before calling; likely `m68k_execute(int cycles)` or a cycle-limited variant
Per-accessor `m68k_read/write_memory_8/16/32` (SEPARATE_READS OFF) compiled clean - that part is correct.
Harness goal is unchanged: exact rounding of `FUN_00b78844` only. The DAC-code formula does not depend on it.
Confirmed in `m68k.h`: enum `M68K_CPU_TYPE_68020` (line 100), `void m68k_set_cpu_type(unsigned int)` (line 314). `m68k_execute` prototype still NOT captured (grep window cut off) - read `m68k.h` around lines 320-345 next session before calling it.
FINAL harness fact: `int m68k_execute(int num_cycles);` - pass a cycle budget (e.g. 200000), it returns; that was the 'too few arguments' error. Recipe complete: per-accessor read/write_memory_8/16/32, M68K_CPU_TYPE_68020, m68k_init/pulse_reset/set_illegal_handler, execute(n). Only gap left anywhere: exact rounding of FUN_00b78844.


## Emulator boot: FW entry runs (2026-12-01)
`emu/h20.c` (Musashi 68020, flat 64 MB array, ROM at 0, flash at 0x7FFFE4, MMIO reads: 0xFF0000+
returns 0xFF, 0x700000-0x7FFFE3 returns 0; SCI/DRAM/SIM writes captured).
- Boot ROM alone: reaches reset handler 0x14660, programs SIM (SIMCR 0xFFFA00=0xCA → MM=1 mapping
  confirmed by executed code, plus CS base registers 0xFFFA44-0xFFFA76), then spins forever in its
  SCI routine at 0x17B98-0x17BEE. Polls bit3 of 0xFFFC0D and 0xFFFC0F; making those reads return
  0xFF does NOT break the loop, so it is not a blocked status poll — the loop cycles through
  0x17b98/0x17bb6/0x17bee evenly. Not worth reversing.
- **Skip the ROM**: `./h20 rom flash <cycles> 80004c` sets A7/SR/PC to the main-FW entry taken from
  the `WL` header (`jmp $0080004c.l`) and runs firmware directly. With a 4M budget it entered the FW
  immediately and reached 0xBE328A with A0=0x00362F0E (ABUS global area), no faults.
- So the earlier verdict "function-level emulation impossible, full boot impossible" is superseded:
  the firmware executes from its own entry under emulation. Open question is how far init gets
  without real ABUS/QSPI/DSP peripherals, i.e. whether `InitAbusDeviceObjects` and the
  `InitializeSynthSubsystem` chain complete.


## Emulator result: both routes stall, with exact causes (2026-12-01, executed evidence)
`./h20 rom flash 60000000` (ROM route): ROM programs SIM then never leaves its SCI loop; 30M+ cycles
spent in 0x17B98-0x17BEE. Reading every 0xFF0000+ register as 0xFF does not break it, so it is not a
blocked status poll — it is the loop's own timeout/retry structure.
`./h20 rom flash 60000000 80004c` (skip-ROM route): FW starts, and within 20k cycles lands at
0xBE328A and stays there for 60M cycles. 0xBE3260-0xBE329A is a byte-copy routine (overlapping-copy
branch structure: compares `A0`/`D2`/`A2`, then `move.b (A0)+,(A1)+ / subq #1,D1 / bne`), and the
registers at the stall are `A0=0x0063F1E6`, `SP=0x3FBFCC`, `SR=0x2004` — a source pointer outside
every real window plus a copy count that never exhausts. Cause: bypassing the ROM leaves the boot
vars at RAM 0x3FA8A0.. and the SIM chip-select map unset, so the first device-window copy gets
garbage geometry. Zero MMIO reads were recorded on this route, i.e. it died before any ABUS access.
Verdict: dynamic trace is still blocked, but the blocker moved from "no vectors" (fixed by U121) to
"ROM must complete first". Concrete next step, in order:
1. Instrument ROM 0x17BEE-0x17C20 to find the SCI loop's exit condition (it is entered with `D1 != 0`
   and `D0 = -2`; the rol/ror pairs at 0x17BA6-0x17BB4 are a byte swap, not a delay).
2. Alternatively model SCDR as accepting writes plus a service-request line, since the ROM's
   `FUN_00014026` polls HPIB for byte 0x06 up to 2000 times before continuing.
3. Only after the ROM reaches `(*_DAT_003f9c08)()` should the FW be traced; then check whether
   `InitAbusDeviceObjects @0x96D184` completes and dump a real object to settle the vtable ABI
   question from running code instead of bytes.

