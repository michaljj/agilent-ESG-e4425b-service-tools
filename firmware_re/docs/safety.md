# Instrument safety — read before touching the box

E4425B (FW B.03.86), base config. These rules come from damage or near-damage observed on
this unit, not from documentation.

## Never send over RS-232 (serial console)

`DIAG:INFO:*`, `DIAG:SAMP:*`, `DIAG:FRACN:*`, `DIAG:YO:*`, `DIAG:BLOC:*`, `DIAG:BLOCK:*`,
`DIAG:FLEX:*`

Any of these wedges the console with no error queued. `*IDN?` then stops answering. Front-panel
"RS-232 reset" does not recover it; only a power cycle does. Use GPIB for every `DIAG:` verb.

Proven safe on serial: `*IDN?`, `FREQ?`, `POW?`, `OUTP?`, `*TST?`, `SYST:ERR?`,
`DIAG:LATCH:SEL`, `DIAG:LATCH:VAL?`, `DIAG:LATCH:SEL?`, `MMEM:CAT? ''`.

## Never run

| Item | Why |
|---|---|
| PRESET held at or after power-up | Enters the destructive fail-safe recovery below. No undo. |
| `PDCFM` (esg_svc procedure) | Contains `CAL_DCFM` = calibration writes. |
| `:SERV:CAL:BEGIN` / `:SERV:CAL:END` | Brackets calibration writes. |
| `:SYST:FWLD` | Enters firmware-load mode. Aborting mid-download leaves the unit non-operational. |
| Any `W_*` service register write | `W_CONTRAST`, `W_U401`, `W_U618`, `W_SWEEP_L/U`, `CLEAR_RPG` etc. drive hardware. |
| Unsolicited bytes, CR, LF or break during a boot | A bare Enter can be taken as acceptance of the fail-safe prompt. |

Any serial capture script run across a power cycle **must be strictly listen-only** (do not poke CR/LF or send break).

## DANGER: PRESET-hold enters a DESTRUCTIVE fail-safe recovery, not a dump menu (2026-12-02)
Holding PRESET through power-up enters "ESG fail-safe recovery sequence". Its own screen states it
will (1) reset persistent state to factory defaults, (2) initialize the entire user file system,
losing all state, sequence and user data files, and (3) force calibration data to reload from
EEPROM, losing all unsaved IQ and all DCFM/DCPM calibrations — explicitly not undoable.

**This is never a diagnostic route.** It gives no memory read, no dump, no monitor prompt.

Standing rule for this project: **never send unsolicited bytes, CR, LF or break into the instrument
during or immediately after a power-up.** While this prompt was on screen my own capture was writing
`CR` every 0.4 s; a bare Enter may have been taken as acceptance. Capture scripts must be
listen-only during any power-cycle experiment.

Recovery path from an accepted sequence: none known for user files; cal reloads from EEPROM, so the
U106/U107 dumps already taken are the only preserved copy of live cal state. Back them up off-box.

## Backups

Authoritative cal snapshot: `memory/U106_live_2026-12-02.bin` (U106 window) and
`memory/U107.bin` (U107 window), read live over GPIB on 2026-12-02.
The programmer dumps in `memory/U106.bin` (earlier programmer dump) predate a calibration and are stale in the transfer-curve
regions. Keep a copy of the live images off this machine.
