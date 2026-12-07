# Live instrument access

RS-232 and GPIB, the DIAG latch and memory services, verbs that wedge the console, and every measured live value.


## Live RS-232 access to the DIAG latch service — works (2026-12-02)
Rear RS-232 (MC68332 QSM SCI) answers SCPI at 38400 8N1, **LF terminator only** (`\r` gets no reply;
echo off). `../../esg_svc/esg_svc/transport/pyvisa_transport.py` now takes `baud_rate`/`data_bits`/`stop_bits`/
`parity` (required for `ASRL`), and `cli.py` adds `--baud`.
`*IDN?` = `Hewlett-Packard, E4425B, XXXXXXXXXX, B.03.86`. State: `FREQ? +3.0E9`, `POW? -1.35E2`,
`OUTP? 0`, `*TST? +0`.

Latch snapshot (`DIAG:LATCH:SEL "<name>"` then `DIAG:LATCH:VAL?`), RF off:

```
MG_SMP: GP1 +32867(0x8063)  MULTR 0  HIGH_LOW 0  PRESET_EN 0  YO_PREDAC 0
MG_SMP: GP2 +2182(0x886)    FNDIV 0  FM_MODE 0   EXT750 0   L_YOPLL_OPEN 0
MG_SMP: YOLGAIN 0  YO_UNLOCK_CTRL +1
MG_YO:  PRETUNE_DAC +2460  FM_GAIN_DAC 0  FM_ATTEN +247  FM_ATTEN_L 0  FM_ATTEN_H 0
MG_YO:  FM_FREQ_COMP 0  FM_FREQ_COMP_L +3  FM_FREQ_COMP_H +1
```

`GP1`/`GP2` decode exactly as `EncodeYoDriverWord @0x9DD248` (`v|0x8000|n<<6` ⇒ n=1, v=35) and
`EncodeSamplerTuneWord @0x9DD2AA` (`(-n&0xf)|0x880|v<<4` ⇒ n=10, v=0) — first live confirmation of
those encoders. `DIAG:LATCH:SEL?` returns `"None"`.


## Full 183-node latch snapshot over RS-232 — reads are non-destructive (2026-12-02)
`LATCH_NAMES` in `../../esg_svc/esg_svc/procedures/latch.py` holds 183 names; all read with
`DIAG:LATCH:SEL` + `DIAG:LATCH:VAL?`, zero failures, full table in `emul/out/latch_all.txt`
(name TAB value). 76 nonzero. State: 3.0 GHz, `OUTP 0`.

Reads do not disturb state: six consecutive reads of `MG_SMP: YO_UNLOCK_CTRL` all gave `+1`.
Values are the firmware's write-shadow, matching the static finding that ABUS status is
software-maintained rather than sampled from hardware.

Nodes relevant to the YO/sampler hunt that are nonzero at idle:

```
MG_YO: PRETUNE_DAC +2460     MG_YO: FM_ATTEN +247     MG_YO: FM_FREQ_COMP_L +3  _H +1
MG_SMP: YO_UNLOCK_CTRL +1    L OPEN LOOP +1          swp or abus out +1
ref fine DAC +127  ref coarse DAC +127  ref tune cntl +1  HET SELECT L +1
OUTPUT LP FILTER SELECT +62  MG_SYNTH: ATTEN_CONTROL +495  synth gain control +380
synth FM in-band offset DAC +2022   prescaler register +33128   run control register +11
config register +15   diag config register +16415   ext sig ctrl register +32771
DSP Strobe Latch +255   DSP Data 1 Latch +255
```

`MG_SMP: PRESET_EN` and `MG_SMP: YO_PREDAC` stay `+0`, consistent with the static result that no
tuning path writes them. `L OPEN LOOP` and `YO_UNLOCK_CTRL` asserted with RF off is the expected idle
condition, not a fault signature — re-check with RF on and at the failing frequency before reading
anything into it. One caveat: in the first bulk sweep `YO_UNLOCK_CTRL` read `0`, later `+1`; treat
single idle readings as unreliable and always re-read.


## `esg_svc` RS-232 patch — done, 1197 tests pass (2026-12-02)
`PyVisaTransport` accepts `baud_rate`/`data_bits`/`stop_bits`/`parity` and refuses an `ASRL`
resource without `baud_rate`; `cli.py` adds `--baud`; `tests/test_cli.py` fake updated.
`python -m pytest -q` = 1197 passed.


## No `esg_svc` procedure runs non-invasively (historical note, 2026-12-02)
> *Note: `PSAMYO`, `PFRACN`, and `APRETUNE` were subsequently rewritten 1-to-1 against the shipped DLLs (no dead `:POW:ATT`/`:COUP` preamble; `PSAMYO` and `PFRACN` use the internal ABUS with no DVM required). See `../../esg_svc/docs/porting_fidelity_report.md`.*

`PSAMYO`, `PFRACN`, `UABUS` all begin with `:POW:ATT 0dB` and `:COUP DC` writes, then require a DVM
measurement provider (`--body` trace aborts after those two lines). `PSAMYO` is the sampler/YO check
and its `lock` rows poll unlock status, so it is the right procedure for the 521 hunt, but it needs
either a meter or operator confirmation. Do not run it until the write set is acceptable.


## Full `DIAG:` verb set recovered from shipped DLLs (2026-12-02)
`strings` over every DLL under `HP_SVC/` yields these (beyond the LATCH pair):

```
DIAG:INFO:OPT?              DIAG:INFO:OPT:DET?          DIAG:SAMP:IF?           DIAG:SAMP:PRES?
DIAG:FRACN:FREQ?            DIAG:FRACN:FREQ %lf         DIAG:YO:FREQ %lf
DIAG:BLOC:ABUS "<node>"     DIAG:BLOC:ABUS <node>       DIAG:BLOC:ABUS:AVER? %ld,%ld
DIAG:BLOC:ABUS:CAL %d,%d    DIAG:BLOCK:IQCAL? <name>    DIAG:FLEX:MEM:VAL n,n,n
DIAG:BLOCK:DSP:RESET        DIAG:BLOCK:DSP:PATH %       DIAG:BLOCK:DSP:MOD:ABORT
```
Node names passed to `DIAG:BLOC:ABUS` include `SMP_YO_PHSLK`, `SYNTH_TUNE`, `ABUS_DISABLE`,
`ARB_I`, `ARB_Q`, `OP_I`, `OP_Q`, `OP_LOOP_INT`, `OP_POW_REF_1/2`, `CPU_ACOM`, `CPU: ACOM_ABUS` —
the ABUS node-name dictionary that showed zero xrefs is reachable at runtime by name, confirming the
correction already in this file.


## Wedge recovery confirmed (2026-12-02)
Power cycle restores the serial console fully: `*IDN?`, `FREQ?`, `POW?`, `OUTP?`, `SYST:ERR?` all
answer, queue empty, and a fresh 183-node latch snapshot differs from the pre-wedge file in **zero**
entries. Front-panel "RS-232 reset" does not help — the blocked firmware task needs a reboot.
State after recovery unchanged: 3.0 GHz, -135 dBm, `OUTP 0`.


## Live serial configuration (2026-12-02)
`SYST:COMM:SER:BAUD? +38400`, `CONT:RTS? OFF`, `ECHO? OFF`, `REC:PACE? NONE`, `TRAN:PACE? NONE`.
Enabling XON/XOFF locally changed nothing; `MMEM:DATA?` in every tried shape returns **no bytes and
queues no error**, so its grammar is unresolved, not flow-control-limited.


## FW internal file system readable over serial (2026-12-02)
`MMEM:CAT? ''` (empty media string) returns:
```
1216,274692,"DWEL_FILE@SYSTEM,SYST,4","FREQ_FILE@SYSTEM,SYST,8","LAST@STATE,STAT,356",
"LICENSE.DAT@SYSTEM,SYST,576","POW_FILE@SYSTEM,SYST,8","SAV_RCL_CONFIG@STATE,STAT,16"
```
`MMEM:CAT?` with no arg → `-109`; with `'INT:'` → `-252,"Missing media"`. File *contents* not yet
readable — `MMEM:DATA?` grammar unknown. `+514,"Reference Oven cold"` appears in the queue for
several minutes after power-on; ignore it in per-point error attribution.


## `DIAG:INFO:*` always wedges the serial console; `DIAG:MEM:VAL?` is the poke/peek verb (2026-12-02)
Second wedge, reproducible: `DIAG:INFO:BOARDS?` (a documented prog-guide query) produced no answer and
killed the console for `*IDN?` as well. So the trigger is the whole `DIAG:INFO:*` family over RS-232,
not the ambiguous `OPT?` abbreviation. Recovery: power cycle; front-panel RS-232 reset does not help.

**Never send over serial:** `DIAG:INFO:*`, `DIAG:SAMP:*`, `DIAG:FRACN:*`, `DIAG:YO:*`,
`DIAG:BLOC:*`, `DIAG:BLOCK:*`, `DIAG:FLEX:*`.

Verb grammar learned by error codes, one command per probe with the queue drained after each — batching
makes error attribution impossible, which is what produced my earlier bogus 521 sweep result:

| probe | result |
|---|---|
| `DIAG:MEM?` | `-113` — verb does not exist |
| `DIAG:MEM:VAL? "362F54"` | `-158,"String data not allowed"` — args are numeric |
| `DIAG:MEM:VAL? 3551060` | `-109,"Missing parameter"` — needs two args |
| `DIAG:MEM:VAL? <a>,<b>` for a in 0..8, b in 0..3 | all `-222,"Data out of range"`, reply `+0` |
| `DIAG:MEM:VAL? 3145728,4` (0x300000) | `-222` |
| `DIAG:MEM:VAL? 8388608,4` (0x800000) | `-222` |

So `:DIAGnostic[:CPU]:MEMory:VALue` exists and is the PEEK named in `scpi_commands.txt:81`, but its
address/size encoding is unresolved: full-word CPU addresses in RAM and flash ranges are all rejected.
Candidates not yet tried: address in longwords or in a windowed/device-relative space, or a third
argument. This is the command that would give a memory dump over serial — worth solving in the parser,
not by guessing, because every wrong guess is cheap but the neighbouring `DIAG:` verbs can wedge the
port.

`:DIAGnostic:DEBug:STATe` / `:HISTory?` from `scpi_commands.txt` return `-113` on this build.
Prog guide documents only the `:DIAGnostic[:CPU]:INFOrmation:*` queries, and those wedge serial —
so the documented subset is unusable here while the undocumented one is ungrammared.


## Updater command set, extracted (2026-12-02)
```
:SYST:FWLD                    - trigger firmware-load mode (VA 0x4c96ec)
:DIAG:INFO:REV?  :DIAG:INFO:OPT?  :DIAG:INFO:OPT:DET?
:DIAG:FILE:UNLOCK MSUS_TRUE|MSUS_FALSE
:DIAG:BBG1|BBG3|BBG4:FMWR:DOWN / :REV?   :DIAG:ARB|FLEX|DEMOD:FMWR:REV?
:SERV:CAL:BEGIN  :SERV:CAL:END  :SERV:PUP  SERV:CARD:DATA?   (VA 0x4c97b4)
:DM:ARB:FIRM:BLOC  :DM:BERT:FIRM:BLOC  :DM:BERT:FIRM:FMEM:BLOC
:SENS:DEM:FIRM:CDLO:BLOC  :SOUR:RAD:FLEX:FIRM:BLOC  :MEM:DEL:ALL
:SYST:COMM:GPIB:ADDR   + SYST:COMM:SER:{BAUD,CONT:RTS,ECHO,REC:PACE,TRAN:PACE}
```
`SERV:CARD:DATA?` is an untested **query** — likely card/serial data, worth one try with a long
timeout after a reboot. `:SERV:CAL:BEGIN/END` bracket calibration writes: invasive, do not send.
`:SYST:FWLD` enters download mode; the updater warns *"FINAL WARNING: Aborting a RS-232 download will
leave the signal generator in a completely non-operational state"*, so do not trigger it without a
valid release file staged to complete the transfer.


## GPIB unlocks the DIAG service; serial wedges on it (2026-12-02)
On `GPIB0::19::INSTR`: `DIAG:SAMP:PRES?` +10 (RF off) / +8 (RF on); `DIAG:SAMP:IF?` answers with RF on
(30–52 MHz) and gives `-410 Query INTERRUPTED` with RF off; `DIAG:FRACN:FREQ?` answers always;
`DIAG:INFO:LIDN?` +3565644641; `DIAG:INFO:OPT?` returns empty (base config); `DIAG:INFO:REV?` and
`DIAG:INFO:BOARDS?` do not answer; `DIAG:MEM:VAL? a,b` still `-222,"Data out of range"` on GPIB too,
so its encoding is genuinely unresolved, not serial-specific.
`DIAG:BLOC:ABUS:AVER? a,b` returns `+100` with `+607,"DSP returns error."` for a in 0..20 — wrong
argument form, since `DIAG:SAMP:IF?` proves the ADSP-2101 answers. Node index encoding unknown.


## ROUTE A SOLVED: `DIAG:MEM:VAL?` is a working peek - grammar and allowed range (2026-12-02)
`DIAG:MEM:VAL? <cpu_address>,<nbytes>` over GPIB. nbytes 1..4 accepted, 8 rejected. Arg1 is a raw CPU
address, but the handler range-checks it to the CPU-board aperture: **only 0x700000-0x703FFF works**.
RAM (0x0, 0x200000, 0x300000, 0x362EC0, 0x3F9C08), flash (0x800000, 0xB00000), the EEPROM window
(0x80000) and MC68332 internal modules (0xFFF000, 0xFFFC0C) all return `+0` with
`-222,"Data out of range"`. Three args give `-108,"Parameter not allowed"`.
Discovery probe: `DIAG:MEM:VAL? 7340032,1` -> `+255`, `+0,"No error"` (7340032 = 0x700000).
Aperture map (long reads, byte-mirrored over 512-byte device windows), file `emul/out/aperture_base.csv`,
4096 probes in 36 s:
```
0x700000-0x7007FF  FF FF FF FF   unused / floating
0x700800-0x7009FF  18 18 18 18   g_bStrapSwitchByte = 0x18 -> bits 3,4 set (matches operator DIP: poles 3,4 factory, pole 0 cleared)
0x700A00-0x700BFF  FF FF FF FF
0x700C00-0x700DFF  A0 A0 A0 A0   g_bPsuSelfTestStatus = 0xA0
0x700E00-0x700FFF  FF FF FF FF
0x701000-0x7011FF  00 00 00 00   g_bU616CPort = 0
0x701200-0x702FFF  FF FF FF FF   LCD latches, sweep DACs 0x701600/0x701C00, abus ctrl 0x702000,
                                 swp ctrl 0x702200 - all outputs, read back as FF
0x703000           0x00000400    g_bHpibPort, bit10 set
```
Consequence: raw RAM/flash dump is NOT available this way, so a memory backup still has no software
route. What we gained: live readback of the strap byte, PSU status word, U616C port and HPIB port.
Useful for the fault: poll 0x700C00 / 0x701000 while crossing pretune boundaries - if a bit moves only
in the unlock region, the fault shows up in a *hardware* input rather than only in the firmware shadow.
Note the earlier claim that PEEK/POKE are absent from the SCPI parser was wrong in detail: the verb is
`DIAG:MEM:VAL?`, not `DIAG:PEEK`; the `POKE`/`PEEK` strings at 0x98DF20/0x98DF2A belong to the
diagnostic-command table that this build does not expose as SCPI.

