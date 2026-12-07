# E4425B Firmware Reverse Engineering (`B.03.86`)

Reverse-engineering archive for the **HP/Agilent E4425B** internal MC68332 (`CPU32`, big-endian) firmware, boot ROM, and memory dumps. All CLIP/schematic crops, raw oscilloscope/logic-analyzer captures, and superseded session logs have been pruned.

> **Read [`docs/safety.md`](docs/safety.md) before sending `DIAG:` commands over RS-232 or holding keys at power-up.**

## Contents

| Path | Description |
|---|---|
| `firmware/` | Original Agilent E44xxB firmware `B.03.86` package (`main_b0386.bin` flash image, FPGA/DSP/ARB images, release notes `b0386.htm`) |
| `memory/` | Reference EEPROM and OTP boot ROM dumps from an HP E4425B (`U106`, `U107`, `FM93C66`, `OTP_BOOT_U121`) — see [`memory/README.md`](memory/README.md) |
| `ghidra/` | Ghidra project `E4425B.gpr` + `E4425B.rep/` containing analyzed `main_b0386.bin` (loaded at **`0x7FFFE4`**, `VA = file_offset + 0x7FFFE4`), `OTP_BOOT_U121.bin` (`0x000000`), and `PSG_ESG_UpgradeAssistant.exe` |
| `emu/` | [Musashi](https://github.com/kstenerud/Musashi) MC68k C harnesses (`h20.c` boot harness, `calread.c` cal-table test harness) |
| `docs/` | Curated firmware-only reference notes (indexed below) |

## Reference docs (`docs/`)

| File | Topic |
|---|---|
| [`docs/safety.md`](docs/safety.md) | **Read first:** RS-232 console wedge verbs, destructive `PRESET`-hold recovery warning |
| [`docs/boot-and-firmware.md`](docs/boot-and-firmware.md) | Boot ROM `U121`, LDS monitor, Upgrade Assistant protocol, boot modes |
| [`docs/function-ledger.md`](docs/function-ledger.md) | Index of renamed functions & virtual addresses in `main_b0386.bin` |
| [`docs/abus-layer.md`](docs/abus-layer.md) | ABUS C++ `HwObj` class hierarchy, vtable ABI, QSPI write chain, `MG_SMP` channels |
| [`docs/cal-data.md`](docs/cal-data.md) | EEPROM `U106`/`U107` layout, calibration file registration, tuning lookup tables |
| [`docs/synth-tuning.md`](docs/synth-tuning.md) | Frac-N divider arithmetic, per-frequency tuning solver, FM & band-select paths |
| [`docs/pretune.md`](docs/pretune.md) | DAC pretune subsystem overview and Ghidra decompiled excerpts |
| [`docs/unlock-521.md`](docs/unlock-521.md) | Error `+521,"YO Loop unlocked"` status word (`0x362F54`) and interrupt/polling chain |
| [`docs/instrument-access.md`](docs/instrument-access.md) | GPIB & RS-232 `DIAG:` verbs, 183-node latch reads, internal `MMEM:` filesystem |
| [`docs/emulation.md`](docs/emulation.md) | Building and running the Musashi 68k harnesses in `emu/` |
| [`docs/ghidra-notes.md`](docs/ghidra-notes.md) | Ghidra memory blocks, MC68332 register labels (`0xFFF000`), analyzer caveats |

## Opening in Ghidra

1. Open Ghidra (`File -> Open Project...`).
2. Select `firmware_re/ghidra/E4425B.gpr`.
3. `main_b0386.bin` uses `68000:BE:32:CPU32` loaded at `0x7FFFE4` with `RAM_GLOBALS` (`0x000000..0x3FFFFF`), `CPU_BOARD_APERTURE` (`0x700000..0x7FFFE3`), and `MC68332_INTERNAL_MODULES` (`0xFFF000..0xFFFFFF`).
