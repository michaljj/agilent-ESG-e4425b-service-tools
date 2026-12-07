# esg_svc — E4425B service software, ported

A standalone Python port of the E4425B portion of **Agilent ESG_AP/DP Service
Support Software 7.00** (formerly HP, Test Executive B.07.00, March 2002).

The original runs only with a genuine HP 82341C/D HP-IB card and SICL, so it does
not work with a modern GPIB adapter. This package replaces it: it speaks SCPI to
the instrument over plain pyvisa, and stands in for the test equipment you do not
own by asking you for each measurement.

It ported the **18 performance tests** and **28 adjustments** that `Test.ini` and
`Adjust.ini` list for the E4425B — all 46 procedures — from the original 16-bit
NE binaries.

## What "ported" means here

Every SCPI command, delay and limit is traced to bytes in a shipped DLL. Nothing
is inferred from a command name, from the instrument manual, or from what looks
right. The dialogs, the instrument driver layer and the report writer were all
read out of the original executables.

* Commands are recovered from `1e 68 <literal>` push sites and from literal
  addresses, with the owning address recorded on every call.
* Four audit tools re-resolve every citation against `HP_SVC` and fail on a
  defect. The current state is **146 trace citations and 98 source citations,
  0 failing**.
* A log line is only called `PASSED.` when nothing was skipped and nothing failed.
  Any skip makes the block `ABORTED (INCOMPLETE).`, because a run that measured
  nothing has not verified anything.
* Where the binary builds a command with `sprintf` and the final bytes are not
  statically readable, the command is **not sent**. The datapoints depending on it
  are skipped and reported. Seven adjustments are affected; see
  `docs/provenance.md`.

## Status

| | |
|---|---|
| Procedures ported | 46 of 46 (18 tests, 28 adjustments) |
| Tests | 1,197+ passing |
| Provenance audit | 0 failing citations |
| Instrument | needed only for `run` with a real resource; everything else is offline |
| Live validation | `PSAMYO`, `PFRACN`, and `tools/apretune_sa.py` verified on a real E4425B; remaining 43 procedures are offline-only |

`PSAMYO`, `PFRACN`, and `APRETUNE` have been audited 1-to-1 against the shipped
DLLs (`docs/porting_fidelity_report.md`) and verified on a real HP E4425B
(`PSAMYO` 34/34 passed, `PFRACN` 13/13 passed, `tools/apretune_sa.py` stored
record `190` and cleared error `+521`). **The other 43 procedures have not been
run against a real instrument yet** — audit each adjustment before writing
calibration data.

## Requirements

* Python 3.11+
* `pytest` for the suite
* `pyvisa` plus your adapter's backend, only when driving hardware
* The original software tree, unmodified, at `../HP_SVC` (included beside this
  directory in the repository) — the port reads `Test.ini`, `Adjust.ini`,
  `Dut.ini`, `devices.ini` and `ESG_APDP/DP/*` from it. It never writes there.

Nothing needs installing: the package is imported from this directory.

```bash
cd esg_svc
python -m esg_svc.cli --help
```

## Try it without an instrument

```bash
# the 18 tests and 28 adjustments, in the original order, with the datapacks
python -m esg_svc.cli tests
python -m esg_svc.cli adjustments
python -m esg_svc.cli plan-tests
python -m esg_svc.cli plan-adjustments

# one procedure's datapack
python -m esg_svc.cli datapoints PSAMYO

# exactly the SCPI a procedure emits, with the address each command came from
python -m esg_svc.cli trace PRSEFALL

# every procedure's trace, as JSON, for diffing against a future recovery
python -m esg_svc.cli trace-all --out re/expected_traces.json

# a full run with no instrument and no prompts: every measurement is skipped
python -m esg_svc.cli run tests --only PHAR --no-manual
```

## Run it on the instrument

```bash
# read-only tests, prompting for each measurement
python -m esg_svc.cli run tests --resource GPIB0::19::INSTR \
    --model-number E4425B --serial MY12345678 --log run-2026-11-02.txt

# one adjustment, stopping at the first failing datapoint
python -m esg_svc.cli run adjustments --only AVCOBIAS \
    --resource GPIB0::19::INSTR --stop-on-error
```

GPIB address 19 is what `devices.ini` lists for the E4425B, with driver
`DRV4400B.dll`. Adjustments write calibration data: run one at a time, read the
log, then decide. `docs/manual-measurement-guide.md` has the full procedure,
including what to do by hand for each of the 46 procedures.

## Layout

```
esg_svc/
  cli.py            command line: list, plan, trace, run
  runner.py         reads Test.ini/Adjust.ini, orders procedures, builds the report
  driver.py         DRV4400B SCPI vocabulary, DAC latch writes, per-DLL preamble sites
  report.py         log writer reproducing the Test Executive layout
  transport/        SCPI transport: pyvisa, dry run, recording, trace records
  providers/        measurement providers: manual prompt, fixed values
  datapacks/        parser for ESG_APDP/DP/*.000 / *.014 / *.003
  procedures/       the 46 procedures + shared bases
docs/               procedure reference, manual guide, provenance, harness, helpers
tools/              NE readers, dispatch/string/push recovery, four audit tools
re/               recovered traces and string tables
tests/              1,100+ tests
```

## Documentation

| File | Contents |
|---|---|
| `docs/procedure-reference.md` | every datapoint of all 46 procedures with limits and units, **generated** from the code and datapacks |
| `docs/manual-measurement-guide.md` | how to run without test equipment, per procedure, plus how to read a prompt and a log |
| `docs/provenance.md` | how a command is traced to bytes, and every command deliberately not sent, with its offset |
| `docs/harness.md` | Test Executive internals: ini keys, entry points, run order, log format |
| `docs/test_lib_helpers.md` | `test_lib.dll` helper semantics, including the limit comparison and the option check |
| `docs/ete_requirements.md` | what instrument each procedure needed, and the manual substitute |
| `docs/procedure_surface.md` | per-DLL recovered SCPI strings and action names, with the digital-only ones flagged |
| `docs/porting_fidelity_report.md` | what Pretune Calibration calibrates and writes, and the 1-to-1 fidelity verdicts for `APRETUNE`, `PSAMYO` and `PFRACN` |

## Verifying

```bash
python -m pytest tests/ -q          # 1,100+ tests
python tools/audit.py               # trace citations against the DLLs
python tools/audit_source.py        # source citations against the DLLs
python tools/gen_docs.py --check    # reference matches code and datapacks
```

`tests/test_docs.py` additionally proves the documents' own claims: that the
generated reference is current, that every declared unresolved command is listed,
and that the manual provider really does skip on empty input and abort on `q`.

## Known limits

* **Analog options only.** The datapack set covers options 1E5 and 1E6. Digital
  modulation paths (WCDMA, PHS, PDC, NADC) exist in the binaries as dead code for
  this model and are not ported.
* **Seven adjustments build commands that cannot be read statically.** Their
  dependent datapoints are skipped, never guessed. Listed in `docs/provenance.md`.
* **Thermal and safety behaviour of the original is not reproduced.** The original
  waits for warmup and prompts; this port prompts, but it cannot know whether you
  actually waited 45 minutes.
* **The original's UI is not reproduced.** Runs are command-line, with the same
  datapack-driven ordering.
* **Partial live validation.** `PSAMYO`, `PFRACN`, and `tools/apretune_sa.py`
  (`APRETUNE` with manual spectrum-analyzer readouts) have been validated on a
  real E4425B. The remaining 43 procedures are verified offline only.
