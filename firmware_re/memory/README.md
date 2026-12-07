# E4425B Memory Dumps

Reference dumps taken from a working **HP/Agilent E4425B** (3 GHz analog ESG-AP, firmware `B.03.86`, electronic step attenuator).

> **Warning — do not flash another unit's calibration EEPROM blindly.**
> Every E4425B motherboard (`U106`) and attenuator (`U107`) carries per-unit factory calibration data matched to its specific YIG oscillator, synthesizer, and attenuator hardware. Always back up your own chips before writing anything.

| File | Chip / Location | Board ID header | Size | CPU address | SHA-256 | Notes |
|---|---|---|---:|---|---|---|
| `U106.bin` | `AT28C256E` (PLCC-32) | `E4423-60035 1002521489 B0100` (`MOTHER BOARD`) | 32 KB | `0x080000` | `2a1b11c9b78beb7016b6c2d571b7974419877b662ccdae3756af50fe9f3102ce` | Offline programmer read (factory baseline) |
| `U106_live_2026-12-02.bin` | `AT28C256E` (live GPIB read) | `E4423-60035 1002521489 B0100` (`MOTHER BOARD`) | 32 KB | `0x080000` | `c318a0e481612125f590af766e65e0129d93030c3ccb5bc6ed6f1247cd3ab501` | Read via `DIAG:MEM:VAL?` — differs from `U106.bin` by 344 bytes in DAC transfer-curve regions (see [`../docs/cal-data.md`](../docs/cal-data.md)) |
| `U107.bin` | `AT28C256E` (PLCC-32) | `E4400-60205 1003100315 A0102` (`PARALLEL ATTEN`) | 32 KB | `0x088000` | `dd1ce9b911c8778cc9c66ad63a1a208dc237e8ec71f293a2464a6224fde8fc9f` | Electronic step attenuator cal + unkeyed `HOSTID=0` feature templates (matches live `0x088000` read 100%) |
| `FM93C66@TSOP8.BIN` | `FM93C66` (TSOP-8) | `E4423-60020 1002413598 A0100` (`MG SAMPLER BD`) | 512 B | Serial | `5e228367ffff840047a12df918c19d504e9331b96ecf04cbf79a94bfd46aa712` | Sampler board ID only (`448/512` bytes `0xFF`, no cal curves) |
| `OTP_BOOT_U121.bin` | OTP Boot ROM (`U121`) | *(MC68332 boot ROM)* | 128 KB | `0x000000` | `dcc1537a36428e67f38d2ee174dd113c0a3fd8d1523461047c9c12141b9df643` | Boot loader + LDS ROM monitor |

## Calibration record 190 (YO Pretune) note

Both `U106.bin` and `U106_live_2026-12-02.bin` hold the pre-adjustment factory **record 190** (`0xBE`, 10 big-endian IEEE-754 `float64` doubles) at offset **`0x5F36..0x5F85`** (16-bit header/checksum at `0x5F34..0x5F35`):

```
YO_OFFSET = -32.0, YO_GAIN = 1.013860, cal[2..4] = (0.579668, 3.0, 1.0), cal[5..9] = 0.0
```

Running Pretune Calibration (`esg_svc/tools/apretune_sa.py --store`) updates `cal[0..1]` in-place while preserving `cal[2..9]` verbatim.
