# Manual measurement guide

This port runs on an E4425B, a GPIB adapter, and you. The original software
expected a rack of HP test equipment that is not here; every reading that rack
would have taken, you take and type in.

Nothing is assumed. If you skip a datapoint it is recorded as skipped: never as a pass, and never
as a zero.

## Before a run

1. **Instrument.** E4425B powered on, warm for **at least 45 minutes**. The
   original's own operator prompt says shorter warmup times may cause an improper
   adjustment, and that string is in every test DLL.
2. **Connection.** GPIB address 19 is what `devices.ini` lists for the E4425B
   (`E4425B`, Default HP-IB Add `19`, driver `DRV4400B.dll`). pyvisa must see the
   adapter; `python -c "import pyvisa; print(pyvisa.ResourceManager().list_resources())"`
   should show something like `GPIB0::19::INSTR`.
3. **Options.** Only options 1E5 and 1E6 (analog) are covered by this datapack set.
   Datapoints tagged with an option you do not have are skipped automatically.
4. **Have the limit table to hand.** `docs/procedure-reference.md` lists every
   datapoint with its limits and units. You do not need it while reading prompts —
   each prompt prints its own limits — but it is what you check a suspicious
   reading against.

## Running

Nothing is written to the instrument's calibration store until you run an
adjustment, and adjustments are one at a time.

```bash
# what would run, in the original order, without touching anything
python -m esg_svc.cli plan-tests
python -m esg_svc.cli plan-adjustments

# exactly which SCPI a procedure emits, and where each command came from
python -m esg_svc.cli trace PHAR

# a read-only test, prompt for each measurement
python -m esg_svc.cli run tests --only PHAR --resource GPIB0::19::INSTR

# the whole test list, logging to a file
python -m esg_svc.cli run tests --resource GPIB0::19::INSTR \
    --model-number E4425B --serial MY12345678 --log run-2026-11-02.txt

# one adjustment, with a hard stop on the first failing datapoint
python -m esg_svc.cli run adjustments --only AVCOBIAS \
    --resource GPIB0::19::INSTR --stop-on-error

# no instrument at all: prove the port's command sequence and skip every reading
python -m esg_svc.cli run tests --only PHAR --no-manual
```

`--no-manual` never opens a session and never prompts. It is the mode to use when
you want to see what the port *would* do.

The path options (`--esg-apdp`, `--datapacks`, `--model`) are accepted on either
side of the verb, so `run tests --datapacks X` and `--datapacks X run tests` both
work.

## Exit codes

Scripts can branch on the exit status:

| Code | Meaning |
| --- | --- |
| `0` | Every datapoint was measured and every one was within limits. |
| `1` | Something was **not verified** — a datapoint failed, a reading was skipped, the run was aborted, or the instrument could not be opened. |
| `2` | The command itself was wrong: unknown procedure, empty selection. |

A skip is deliberately reported as `1`, not `0`. A datapoint you skipped means the
instrument's behaviour at that point was never checked, so calling the run a
success would let a script record a passing calibration it did not perform. If you
need to distinguish "failed" from "incomplete", read ` FAILED: ` in the log — a
run with skips and no failures prints ` FAILED: 0 ` and ` ABORTED (INCOMPLETE).`

Running without `--resource` sends nothing to any instrument. Running with
`--resource` but also `--no-manual` warns on stderr that every measurement will be
skipped, because that combination can look like a pass and is not one.

## Reading a prompt

```

--- PSAMYO / +8VOLTS ---
  Measure this DC voltage with the voltmeter.
  ACTION: +8VOLTS
  NODE: SMP_P8V
  Expected limits: >= 7.9 and <= 8.2 Vdc
  Enter measurement Vdc [Enter=skip, q=abort]:
```

* The first line is the procedure and the datapoint name — the same name the
  original Test Executive printed.
* The `ACTION`, `NODE`, `FREQ` … lines are the datapack columns for that row. They
  are what you set up or where you probe.
* `Expected limits` is read from the datapack, in the datapack's units. Type the
  number in those units. Do not convert.
* `Enter` on an empty line **skips** the datapoint. Use it when you cannot take the
  reading — no suitable probe, no adapter, the instrument is not in that mode.
* `q` **aborts** the whole run. Everything up to that point stays in the log and
  the run is marked aborted, not passed.
* Anything that is not a number is rejected and asked again. Nothing is coerced.
* A number outside the limits **is accepted and recorded as a failure**. That is
  deliberate: a real failure must show up as a failure.

If the input stream closes (Ctrl-D, or a piped file that runs out), the run aborts.
It does not silently pass the remaining datapoints.

## Per-procedure manual procedure

Every procedure below is listed with what you physically do and what you type.
The datapoint tables, with every frequency and limit, are in
`docs/procedure-reference.md`.

### Spectral tests — you have the instrument for these

**PHAR — Harmonics.** Connect the spectrum analyser to the RF output. For each
`HARM` datapoint set the RF frequency from the `FREQ(MHZ)` column, tune the
analyser to **twice** that frequency (`HARM_NO` is 2 throughout), and type the
harmonic level in **dBc**. The limit is `** … -30` dBc, so a more negative number
is better. The run first checks the frequency-questionable register and aborts the
`ERROR CHECK` datapoint if any loop is unlocked — if that fails, stop and fix the
instrument before reading anything.

**PNHAR — Spurs.** Same connection. Each datapoint gives an `RF FREQ (MHZ)` and a
`SPUR FREQ (MHZ)`; set the RF frequency, tune the analyser to the spur frequency,
type the spur level in dBc. Limits are -80 dBc for baseband spurs and -65 dBc for
reference spurs. `WCDMA`, `PHS`, `PDC` and `NADC` rows are for digital options and
are not in the E4425B datapack — if one appears, skip it.

**PPLS — Pulse on/off ratio.** Connect the analyser to the RF output, enable pulse
modulation, set the frequency from the datapoint, and type the on/off ratio in
**dB**. Limits are 80 dB for `STD` rows and 70 dB for `PERF` rows at 2500 MHz and
above.

**PRSEFALL — Rise/fall/overshoot/ringing.** Connect the oscilloscope to the RF
output, trigger on the pulse envelope, and type the transition time in **nanoseconds**
measured between 10% and 90%. The limit is 0.01 … 10.0 NSEC.
The original software's own warning is reproduced on every `RING` datapoint:
*"Measurement 'RING' has not been tested. Datapoint may fail."* Treat a `RING`
datapoint as informational; the original did not trust it either.

### Meter tests — a DVM you supply

**PSAMYO — Sampler/YO driver boards.** Probe the `NODE` named in the prompt and
type DC volts. The nodes are `FSMP_P8V`, `SMP_P4_5V`, `SMP_P525V`, `SMP_AGND`,
`SMP_VCO_BIAS`, `SMP_VCO_TUNE`, `YO_N5V`, `YO_PRETUNE`, `YO_PLL_DRVR`. Read the
rail and bias datapoints first: if `+8VOLTS` or `+25VOLTS` is wrong, the lock
datapoints downstream are meaningless.
The eight `FM_ATTEN` datapoints are **skipped by design**. The original computes
those limits from a constant that is either relocated at load time or
mis-addressed in the recovered decompilation, and the 10-versus-20 multiplier in
the logarithm is not recoverable. Skipping is correct; see `docs/provenance.md`.

**PFRACN — Frac N board.** Probe the `NODE` and type DC volts. Everything in this
datapack is marked `PRT=NON`, which means the original **measured but did not
print**; the port still measures and still checks the limits.

**UABUS — Utility driver.** No measurements at all. It drives the analog bus and
stores.

### Power tests — a power meter you supply

**PPLA_VSA — Power level accuracy.** Connect a power meter to the RF output, set
the level and frequency from the datapoint, type the reading in **dBm**. Twelve
rows are tagged `UNB`, which in the original may disable the limit check. This port
**keeps** the datapack limit on those rows and notes it, because a wrong level at
+17 dBm can damage the output stage.

### Modulation tests — power meter, audio analyser and counter you supply

`PFMACCY`, `PFMDIST`, `PAMACCY`, `PAMDIST`, `PPMACCY`, `PPMDIS`, `PFMFRSP`,
`PAMFRSP`, `PPMFRSP`, `PDCFM` set the DUT up themselves and then ask for one
number per datapoint: a deviation in kHz or rad, a depth in %, a distortion in %,
a flatness in dB, or a DC FM offset in %. Read them off whatever meter you have and
type the number in the units the prompt names.

`PAMACCY` and `PAMDIST` carry a guard the original also has: a `LO` vernier row is
refused with *"Low vernier datapoint is not supported by the test."* That is a
datapack error, not an instrument fault.

**PDCFM** enables DC-coupled external FM (`:FM:EXT:COUP DC` then `:FM:STATE ON`)
before measuring. If the instrument is in a mode where that is not permitted the
session stops with a SCPI error from `SYST:ERR?`.

## Adjustments

| # | adjustment | purpose | points | equipment | commands not sent |
|---|---|---|---|---|---|
| 1 | `AABUSCAL` | ABUS CAL. | 3 | DIGITAL VOLT METER | - |
| 2 | `APRETUNE` | YD - Pretune Calibration | 5 | DIGITAL VOLT METER, UNIVERSAL COUNTER | - |
| 3 | `AVCOBIAS` | SD - VCO Bias Adjustment | 3 | DIGITAL VOLT METER | - |
| 4 | `AINTSRC` | MB Internal Source Cal. | 5 | DIGITAL VOLT METER | - |
| 5 | `AKVFRQ` | SD Kv vs Frequency Cal | 3 | DIGITAL VOLT METER, UNIVERSAL COUNTER | - |
| 6 | `ATBASE` | Time Base DAC Cal | 5 | DIGITAL VOLT METER, UNIVERSAL COUNTER | - |
| 7 | `AFMOFS` | RE FM Scale Dac Offset Cal | 4 | POWER METER, AUDIO ANALYZER | - |
| 8 | `AFMPATH` | RE - FM Path Offset Cal | 13 | POWER METER, AUDIO ANALYZER | - |
| 9 | `AFMBNDOF` | SD - FM In-band DAC Offset Cal | 3 | POWER METER, AUDIO ANALYZER | - |
| 10 | `AFMINV` | SD - FM Invert Amp Offset Cal | 3 | POWER METER, AUDIO ANALYZER | - |
| 11 | `AFMRTO` | RE - FM1/2 Path Ratio Gain Cal | 3 | POWER METER, AUDIO ANALYZER | - |
| 12 | `AMDSRCGN` | RE - Mod Source Rel Gain Cal | 6 | POWER METER, AUDIO ANALYZER | - |
| 13 | `AFMLORTE` | FN - FM/PM OB Cal & Delay Pot | 8 | POWER METER, AUDIO ANALYZER | - |
| 14 | `AYOFREQ` | YD - FM/PM YO Freq Comp Cal | 5 | POWER METER, UNIVERSAL COUNTER | - |
| 15 | `ADCFM` | SD - DC FM Calibration | 4 | POWER METER, UNIVERSAL COUNTER | - |
| 16 | `ALFOUT` | RE - LF Output Calibration | 3 | DIGITAL VOLT METER, AUDIO ANALYZER | 3 |
| 17 | `APKDET` | SD - Ext Input Peak Det Cal | 4 | DIGITAL VOLT METER | - |
| 18 | `AAUDPTH` | RE AM Offset Cal | 5 | DIGITAL VOLT METER | - |
| 19 | `ABRSTMD` | OB - Burst Modulator Cal | 3 | POWER METER, OSCILLOSCOPE | 4 |
| 20 | `AVBLOMX` | VBLO Mixer BIAS Calibration | 3 | DIGITAL VOLT METER | - |
| 21 | `AGAIN` | Gain Adjust Calibration | 3 | DIGITAL VOLT METER | 2 |
| 22 | `ALNFGAIN` | LNF Gain Adjust Calibration | 3 | POWER METER, AUDIO ANALYZER | 2 |
| 23 | `AALCBIAS` | ET-199 ALC Mod Driver Bias Calibration | 3 | DIGITAL VOLT METER | 3 |
| 24 | `AALCADJ` | ALC Adjustments | 3 | POWER METER, SPECTRUM ANALYZER | 2 |
| 25 | `APLA_VSA` | POWER LEVEL ACCURACCY (COMBINED) | 3 | POWER METER, VEC. SIG. ANALYZER | - |
| 26 | `ALVLMTR` | ET-199 Level Meter Calibration | 3 | DIGITAL VOLT METER | - |
| 27 | `AALCFLT` | ET-199 ALC Mod Flatness Calibration | 4 | POWER METER, SPECTRUM ANALYZER | 2 |
| 28 | `AAMGN` | ET-199 AM Gain Calibration | 4 | DIGITAL VOLT METER | - |

An adjustment writes calibration data. `points` is the datapoint count from the
datapack and `commands not sent` counts the commands the binary builds with
`sprintf` or `strcat`, whose final bytes are not statically readable. Those
datapoints are skipped and reported; see `docs/provenance.md` for the offsets.

The rules:

1. **One at a time.** Run a single adjustment, read the log, then decide.
2. **`--stop-on-error`.** Use it. The original has a `StopOnError` setting for
   exactly this reason.
3. **Never skip a datapoint to get past it.** A skipped datapoint in an adjustment
   means the values written afterwards were computed without it. Stop, understand
   why, then start the adjustment again.
4. **The DAC datapoints are the interesting ones.** Where a datapoint's units are
   `DAC #` (for example `ATBASE` 25 … 235, `ALFOUT` 2000 … 4095, `AAUDPTH`
   -50 … 50), you are typing the DAC code you found, not a voltmeter reading. The
   port writes it with the same two commands the original used —
   `DIAG:LATCH:SEL "<name>";` then `DIAG:LATCH:VAL <code>;`.
5. **Some adjustments ask for a physical trim.** `AFMLORTE` prompts *"The pot
   adjustment did not reduce the voltage. Readjust it?"* — that is a real
   screwdriver step, and the datapoint is pass/fail on whether the trim worked.
6. **Some adjustments refuse to run.** `AVBLOMX` refuses on an H10 option and on
   an H99 rev B unit, with the original's wording (including its misspelling of
   "adjusment"). Those refusals are reproduced verbatim.

Seven adjustments build commands this port cannot read out of the binary
(`AALCBIAS`, `AALCADJ`, `AALCFLT`, `ALFOUT`, `ABRSTMD`, `AGAIN`, `ALNFGAIN`). The
datapoints that depend on those commands are **skipped**, and the run tells you so.
Do not substitute a value from the service manual: the port has no way to know the
number is the one the original would have written.

## Reading the log

The log reproduces the original Test Executive layout, column widths included.
The sample below is illustrative — the numbers were typed to show every verdict,
not captured from an instrument:

```
Date and Time:  Mon Nov  2 14:48:41 2026



MODEL NUMBER:  E4425B

SERIAL NUMBER: MY12345678



**** TEST: PFMACCY  INTERNAL FM ACCURACY

 START TIME: 14:48:41

TEST INPUT PARAMETERS:




--------------------------------------------------------------------------------
DATAPOINT                        DATNUM   VALUE   UNITS      LOWER    UPPER
--------------------------------------------------------------------------------
ACC                                   2   100.400 kHz        96.48   103.52  
ACC                                   3   110.000 kHz        96.48   103.52 *
ACC                                   4                                     -
ACC                                   5                                     -
ACC                                   6                                     -
ACC                                   7                                     -
ACC                                   8                                     -
ACC                                   9                                     -
ACC                                  10                                     -
ACC                                  11                                     -
ACC                                  12                                     -
ACC                                  13                                     -
--------------------------------------------------------------------------------
 PASSED: 1 FAILED: 1 TIME: 0.0s FAILED.
```

The header labels are exactly the original's five (`DATAPOINT`, `DATNUM`,
`UNITS`, `LOWER`, `UPPER`) and sit at the original's columns (0, 33, 50, 61, 70).
`VALUE` is a label this port adds, centred over the measured column the original
left unlabelled.

* `**` in a limit column means the datapack had no limit there.
* A measured value prints with three decimals and no space before the units, so
  the columns line up with the original.
* The last column is the row verdict, at offset 78: blank for pass, `*` for fail,
  `-` for skipped. Skips are a port addition — the original always had a reading,
  so it had no way to express one. A skipped row leaves the value, units and limit
  cells blank rather than printing `**`, because `**` in the original means
  "reading absent from a run that had one".
* **A block with any skipped measurement is not called PASSED.** It prints
  `ABORTED (INCOMPLETE).` instead. That is deliberate and it is the single most
  important line in the log: `PASSED: 0 FAILED: 0` next to thirty-four skipped
  datapoints would read as proof the instrument was verified, when nothing was
  measured at all. Only a block with no failures and no skips prints `PASSED.`
  A driver-only procedure such as `UABUS`, which has nothing to measure, does
  print `PASSED.`
* `summary.txt` is written beside the log, with the pass/fail/time totals and a
  total row.

## When something goes wrong

| Symptom | Meaning |
|---|---|
| `instrument error <code>: <message>` | The DUT rejected a command or reported a fault through `SYST:ERR?`. The session stops; read the code before continuing. |
| `PHAR: frequency loop unlocked (code N)` | The frequency-questionable register had bits set. The message spells out the bits: 1 synthesizer, 2 10 MHz reference, 4 1 GHz LO, 8 baseband synthesizer. Fix the instrument first. |
| datapoint recorded as skipped with "needs a measurement provider" | You ran with `--no-manual`. |
| `no ported procedure registered for 'X'` | The name is not one of the 46. Check `python -m esg_svc.cli tests`. |
| `ValueError: ... ACTION ... not in the recovered dispatch table` | The datapack contains an action the disassembly does not have. Do not run it; report it. |

## Verifying the port without the instrument

```bash
python -m pytest tests/ -q                    # 859 tests
python -m esg_svc.cli trace-all               # every procedure's command sequence
python tools/audit.py                         # 146 trace citations, 0 failing
python tools/audit_source.py                  # 98 source citations, 0 failing
python tools/gen_docs.py --check              # reference matches the code
```

The audit tools read the shipped DLLs in `HP_SVC` and prove that every citation in
the code points at a real literal or a real `PUSH`. Nothing in this port is a
transcription of a command name that "looked right".
