# Boot ROM, firmware images, monitor access

U121 boot ROM, firmware package inventory, boot modes and straps, monitor entry attempts, and the upgrade-assistant load protocol.


## Boot ROM U121 added (2026-12-01) — dynamic-trace blocker removed
`memory/OTP_BOOT_U121.bin`, 131072 bytes, imported to Ghidra project `E4425B` as program
`memory/OTP_BOOT_U121.bin` at base 0x000000, language `68000:BE:32:CPU32`, 240 functions.
It is a Wind River VME/LDS boot monitor: `@(#)LDS Rev: 3.02 - Module Incremental (Jun  4 1999)`,
board version string `A.02.91` @0xC29.
- **A real 68k exception vector table is at file offset 0.** SSP = 0x00000000, RESET = 0x00014660,
  NMI..TRAP15 = 0x404,0x40c,0x414,...0x4ec (8-byte-spaced stub block). 256 distinct values in
  vectors 0..0x3ff, one zero. This is the ROM that supplies the vectors firmware/main_b0386.bin lacks, so the
  earlier verdict "cold boot impossible, no vectors at address 0" is now obsolete for this image.
- Monitor commands/strings present: gdb stub (`gbreak - force a gdb breakpoint`,
  `- enable gdb trapping of exceptions`), `bootvars`, long/word/byte memory examine and deposit,
  `version`, `[<hex start addr>] - go to start address`, `- download into memory`,
  `starting automatic HPIB download.`, `Flash firmware checksum error:`, `Self-tests complete.`,
  `RAM selftest results:`.
- Boot path, `FUN_000014D6` (callee of reset handler `FUN_00014660`; reset handler itself is a
  table dispatch that Ghidra mis-recovers because 0xC36 falls inside the version string):
  `_DAT_003fa8d4 = 0x600000; _DAT_003fa8e0 = 0x680000;` then `FUN_00001806()` (flash init/verify),
  `s_Intel_28F008` device name → **the firmware flash is Intel 28F008, programmed through windows at
  0x600000 and 0x680000**, while it executes at 0x800000 (consistent with firmware/main_b0386.bin's
  `WL` header entry `jmp $0080004c.l`). Boot vars live at RAM 0x3FA8A0..; RAM-size guard compares
  `DAT_00000c2e` against 0x400000 (4 MB).
- **Main firmware is entered through a RAM function pointer at 0x3F9C08**: `(*_DAT_003f9c08)();`
  and the boot decision reads CPU-board word `DAT_00700800`: bit0 set = hang in
  `FUN_00015c3c()` loop (stay in monitor), bit1 set = jump to FW early. `FUN_00014026` is NOT a
  checksum: it polls HPIB for byte 0x06 up to 2000 times.
- Register mapping confirmed from ROM's own references: QSM at 0xFFFC08/0xFFFC0C/0xFFFC0D/0xFFFC0F
  (SCCR0/SCSR/SCDR/SPSR, console), CPU-board aperture 0x700000/0x700200/0x700800 — same 0xFFxxxx
  internal-module mapping used for the 92 labels in `MC68332_INTERNAL_MODULES`.
- Caveat: the raw 2-byte-aligned pointer histogram over this file is mostly false positives
  (0x00ff4878, 0x00860086, 0x007c4242 = RAM-test patterns), same trap as the 472 vector-table scan
  hits. Only 0xFFFC0x, 0x7000xx, 0x600000/0x680000 were checked as real.
- Consequence: full-system emulation is now reachable in principle (ROM at 0 + flash at 0x800000 +
  4 MB RAM + MC68332 QSM/SCI). Not yet attempted. Second, cheaper option the ROM itself offers: on
  the real instrument, drop to the monitor and use its memory examine/deposit and gdb stub.


## What the U121 LDS monitor offers, and how to reach it (2026-12-01)
ROM identifies itself: `***** HP ESG Series Bootrom *****`, `HP ESG Series Bootrom Rev: A.02.03`,
`@(#)HEWLETT-PACKARD, HP4400 Bootrom, A.02.03`, `@(#)LDS Rev: 3.02 - Module Incremental (Jun 4 1999)
; Bootrom Rev A.02.91`.
Interactive commands in its help text: `[<hex start addr>] - go to start address`; `bootvars
- display bootrom variables`; `gbreak - force a gdb breakpoint` / `- enable gdb trapping of
exceptions`; `display memory using longs|words|bytes` (`[<addr> [num bytes]]`); `set memory using
longs|words|bytes` (`<addr> <hexchars>`); `download into memory [device]`; `version`.
`bootvars` fields printed: `bootromRevision`, `bootConfig`, `bootromBdataBegin`, `bootromBssEnd`,
`bootromMainStack`, plus `current boot config is at 0x%x`, `> bootConfig = 0x%x`,
`ERROR - couldn't zapp boot config!`.
It also contains a flash *programmer*: `Improper device command sequence.`, `Program to zero failed
at address 0x%p`, `Device program failure at 0x%p, write(0x%x), read(0x%x)`, `Unrecognized EPROM
identifier at address 0x%p`, `ROM Checksum skipped: monitor override`, `Downloading via %s`,
`N^NuDOWNLOAD`, `bad checksum. My count = 0x%x, sent=0x%x. buf=%s`, `hpibPort = 0x%x, bus Address
= %d`.
Console transport is the MC68332 QSM SCI (ROM polls SCI status at 0xFFFC0C/0xFFFC0D — confirmed both
by static reading and by the emulated ROM's poll addresses). Service guide A14 CPU/motherboard block
diagram shows SERIAL INTERFACE with `J8-2 RTS`/`RXD` and a rear `RS232 RP`; optional cable kit
E4400-60032 / E4400-60166. So a serial path to the CPU exists both on-board (J8) and rear-panel.
Entry paths, both inferred, neither proven: `DAT_00700800 & 1` makes the ROM loop in the monitor
instead of jumping to firmware; and `FUN_00014026` polls HPIB for byte 0x06 up to 2000 times at boot
with `starting automatic HPIB download.` on that path.
Value vs the firmware `PEEK`/`POKE` verbs: monitor works even if firmware is corrupt or hangs early,
and it can re-program flash. Firmware verbs are much faster for bulk images. Memory-display commands
produce ASCII, so a 4 MB SRAM dump over serial is tens of MB of text — use the gdb stub for binary
reads if the stub attaches.
Caveat: in emulation the ROM never left its SCI status loop even with all internal-module reads forced
to 0xFF, so an interactive prompt is expected on real hardware but is NOT yet demonstrated here.


## Firmware package inventory — only `firmware/main_b0386.bin` is on the analog fault path (2026-12-02)
`B_03_86.esg` lists 8 payloads. Per `b0386.htm`: `flexdg_b0386.bin` = DG3 DSP (UN8/UN9),
`arb_b0386.bin` = ARB DSP (UND/Dual Arb), `un7_b0386.bin` = BERT DSP (UN7), `demod_dsp.ux` = DEMOD
BOARD II (option 300), `if_dsp_fpga0/1.rbf` = Altera IF-DSP bitstreams (header `62 ff 11 02`, files
differ at byte 375), `griffin_main.block` / `retriever_main.block` = unlabelled, no ASCII strings.
`demod_dsp.ux` is real ADSP-2100 HEX-UX: 2929 `%4` records of 24-bit words, addresses `0x800`-`0xF800`.
Release notes state "Improvements and Defects Fixed: None in B.03.86", so this revision carries no
YO/521 fix. For a base-config E4425B none of the digital-option images apply.


## Boot ROM console IS on the rear RS-232, at 19200 (2026-12-02, corrected)
Earlier conclusion below is **wrong**: 19200 was never tested in a capture that covered the reset
window. It is the bootrom console rate; firmware reuses the same SCI at the front-panel rate (38400).
Full transcript `emul/out/boot_text.txt`:

```
***** HP ESG Series Bootrom *****
HP ESG Series Bootrom Rev: A.02.03
@(#)LDS Rev: 3.02 - Module Incremental (Jun  4 1999) ; LDS Bootrom Rev A.02.91
for use with flash memory
Bootrom Checksum ...
Bootrom SRAM:     Testing 26624 bytes at 0x003f9800
Ram Content Test ...
Main FW Checksum ...
Self-tests complete.   RAM selftest results:
        Start  = 0x300000
        End    = 0x3f9800
        Errors = 0x0
hpibPort = 0x703000, bus Address = 19
```

`Start 0x300000 / End 0x3f9800` matches the RAM globals region this project mapped as `RAM_GLOBALS`,
which is where `_DAT_00362xxx` and the boot vars live. Banner printed twice per boot.
Continuous CR during the whole window produced no prompt, so there is **no key-based monitor entry on
serial** — entry still needs `DAT_00700800` bit 0 or the HPIB poll, i.e. a GPIB adapter.


## Upgrade Assistant reveals the load protocol and confirms serial DIAG (2026-12-02)
`strings PSG_ESG_UpgradeAssistant.exe`:

```
:DIAG:INFO:REV?  :DIAG:INFO:OPT?  :DIAG:INFO:OPT:DET?
:DIAG:ARB:FMWR:REV?  :DIAG:FLEX:FMWR:REV?  :DIAG:DEMOD:FMWR:REV?
:DIAG:BBG1|BBG3|BBG4:FMWR:REV?   :DIAG:BBG1|BBG3|BBG4:FMWR:DOWN
:DIAG:FILE:UNLOCK MSUS_TRUE  /  MSUS_FALSE
SYST:COMM:SER:CONT:RTS ON   SYST:COMM:SER:ECHO OFF
SYST:COMM:SER:REC:PACE Xon  SYST:COMM:SER:TRAN:PACE None
"You must use Baud Rate of %d when upgrading the main firmware via RS-232."
"19200 for ESG-B series and 57600 for PSG and ESG-C series."
```
Consequences: the `DIAG:` service **is** reachable over RS-232 — the updater does exactly that at
19200 — so the earlier `DIAG:INFO:OPT?` wedge was not a transport impossibility, and the `FMWR:DOWN`
verbs are how the package payloads are written. `ReleaseDSPMap2.rdm` and `ReleaseDSPMap.rdm` are
encrypted/compressed, no readable map.


## Boot modes: RECALL = download mode (safe), PRESET = destructive fail-safe (2026-12-02)
From `PSG_ESG_UpgradeAssistant.exe` help text: *"Release 'Recall' key only when the last line of text
on the instrument screen reads 'Ready for TFTP, GPIB or RS232 upload'"*. So the non-destructive boot
mode is **hold RECALL through power-up**, which puts the ROM in download/upload-wait mode at 19200.
PRESET-hold is a different thing entirely: the fail-safe recovery that wipes user files and reloads
cal — never use it as a diagnostic route.

Updater also parses `HP ESG Series Bootrom Rev: ` from the 19200 boot output (hence "Checking the boot
ROM version number", "Error: Old Boot ROM Found!") and reports "No handshake was seen from the signal
generator during its boot-up", so the ROM emits a serial handshake in that mode.


## RECALL/PRESET keys on E4425B (2026-12-02)
Holding RECALL through power-up does nothing on this box (instrument boots normally; capture at 19200
shows only the standard banner). The updater's "Release 'Recall' key" text and "Ready for TFTP, GPIB or
RS232 upload" string exist in neither `firmware/main_b0386.bin` nor `memory/OTP_BOOT_U121.bin` — that help text is for
PSG/ESG-C with ethernet. On ESG-B the ROM download mode is entered by `DAT_00700800` bit 0 (a hardware
input: firmware only ever READs 0x700800, 11 refs, zero writes) or by the HPIB ENQ poll in
`FUN_00014026`. PRESET-hold = destructive fail-safe. `:SYST:FWLD` exists in FW at 0x9D76B0.


## ENQ boot-poll entry is unreachable from a host (2026-12-02, tested)
`FUN_00014026` sets up a device via `FUN_00015630` then loops `FUN_00016178(0,buf,1)` up to 2000 times
comparing to `0x06`. ROM device-name table at `0x1708` holds `RS232BINARY`, `HPIB`, `RS232`. Tested
both transports during cold boots: tight-loop `write_raw(b"\x06")` on GPIB 19, and continuous `0x06`
at 19200 on serial. Both produced only the normal banner, then firmware boot. The loop is non-blocking,
so the window is microseconds — not hittable. **ROM monitor entry on this box is therefore not
practical**, and the RAM/flash dump via U121 is parked unless a board signal is identified from a
better scan of the DIAGNOSTIC JUMPER block.


## ROM monitor is reachable via any exception; J28 strap is NOT the menu trigger (2026-12-02)
Monitor = `FUN_00015c3c`: prints `Enter ? for help` (string 0x15bf0), then readline `FUN_00015b1a` /
execute `FUN_00017100` forever. Two callers: `FUN_000014d6` (boot path) and `FUN_00016b10`.

`FUN_00016b10` is the ROM's common exception handler: prints `Unexpected exception at VBR offset %x`,
name, `format %d frame is at 0x%x`, `PC = 0x%x`, `SR = 0x%x`, and for vector 8 also
`Access Address = 0x%x`; then calls the monitor. All ROM exception vectors are stubs
`30 3c <n>` (`move.w #n,D2`) + `4e fa ff f6` (`jmp (A5)`), e.g. NMI stub at 0x0404 with n=2, vector
table slots 0x08..0xfc point at `0x404+8k`. **So any exception taken while ROM runs enters the
monitor.** ROM runs for seconds during self-test — that is the window. Needs a real exception:
`LHALT`, `LPBERR`, or a missing `/DSACK1` acknowledge, all nets present on the DIAGNOSTIC JUMPER block.

*(Schematic-derived J28/RS-232 jumper crop notes omitted from the public repository. Summary: `J28` carries MC68332 reset-config straps rather than a ROM monitor entry trigger; do not pull it as a diagnostic.)*


## ROM monitor: entry works, console input is unreachable - route EXHAUSTED (2026-12-02)
Achieved: with `S202` pole 0 (`LA8/PRCD`) set, `BootMain` loops in `MonitorLoop`; the front panel shows
`Enter ? for help` and a `>` prompt. So the strap entry is confirmed working on real hardware.
But nobody can type to it. Evidence, all on the live instrument:
- Serial RX at 9600 / 19200 / 38400 / 115200: no reply to `\r`, `?\r`, `?\n`, `help\r`, `bootvars\r`,
  `\r?\r`, ENQ(0x06), SOH(0x01), STX(0x02), DC1(0x11), NUL, `01 02 00 fd`, and **valid checksummed
  gdb packets** `?$#3f`, `$g#67`, `$m300000,10#ad`, `$qSupported`, `+`. Total bytes received: 0.
  Note an earlier bare `$` test was invalid - gdb needs `$data#hh`; the checksummed form was retried.
- Front-panel keys: no reaction whatsoever, so the monitor is not keypad-driven.
- HPIB: `viOpen` gives `VI_SUCCESS_DEV_NPRESENT`, writes give `VI_ERROR_BERR`. GPIB works normally in
  firmware, so this is ROM-side, not the adapter.
- 30 s blast of line commands while watching the panel: no panel change.
Why, from ROM code: `MonitorReadLine 0x15B1A` takes its device index from RAM boot var `0x3F9DCC`.
`IoReadDispatch 0x16178` maps logical->physical via RAM `0x3FA900`, indexing the device table at ROM
`0x16D8` (16-byte entries `[name, +4, +8, +12]`):
  `0 = RS232` (fns 0x17C30, 0x19B2) | `1 = HPIB` (0x162E0, 0x162AC, 0x16258) | `2 = RS232BINARY` (0x17CA2, 0x17B98)
Both `0x3F9DCC` and `0x3FA900` are zero in the ROM image and are never initialised in emulation (ROM
stalls in its SCI loop), so the runtime value cannot be read statically. Decisive argument that it is
HPIB: `WaitForEnqByteOnBootDevice` is the only code that calls `IoWriteDispatch(1, &5, 1)` - i.e. the
HPIB device is opened only on that path, and the `bit0` monitor strap skips it entirely. So the monitor
prints to panel/SCI but has no reachable input device.
Baud strap independently confirmed: bits2-3 = 10 -> index 2 -> divisor `0x1b` -> 19200, matching the
captured banner; ROM table `{0x6d,0x37,0x1b,0x0d}` = 4800/9600/19200/38400 at MODCLK 8 MHz, identical to
FW `GetSerialBaudFromStrap` `{0x12c0,0x2580,0x4b00,0x9600}`. Operator switch state: poles 3 and 4 set
from factory, pole 0 added for the monitor.
SCI init `0x17B70`: `SCCR0=0x6D`, `SCCR1=0x0C` -> datasheet bit layout gives **TE=1, RE=1**, so the
receiver is enabled and the silence is a device-binding matter, not a disabled UART.
Boot modes summary: `bit0` = MonitorLoop (input dead), `bit1` = immediate jump to firmware (no monitor),
neither = ENQ poll over HPIB-open + RS232 read for `0x06`, a few ms, and success leads to the same dead
MonitorLoop. **All three are dead ends for interactive access. Do not retry: front-panel keys, gdb
packets, ENQ spam, HPIB writes to 19 in monitor state, PRESET as a fault stimulus.**
Consequence: raw RAM/flash dump via U121 monitor is CLOSED. Cal source EEPROMs are already dumped and
compared to a reference unit, so nothing essential is lost.

