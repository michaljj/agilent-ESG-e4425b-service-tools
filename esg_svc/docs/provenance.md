# Provenance

Every SCPI command, delay and limit in this port is traced to bytes in a shipped
binary. Nothing is inferred from the command name, from the instrument manual, or
from what "looks right".

## How a command is traced

A command passes through up to four layers, and each layer is checked by a tool
that fails loudly rather than silently passing.

### 1. The binary holds the literal

`tools/locate.py` and `tools/sends.py` scan the DLL's data segments for the
command text and search the code segments for the `PUSH DS` / `PUSH imm16` that
sends it:

```
1e 68 <offset>    PUSH DS ; PUSH <offset>     address of the literal
1e 68 <buffer>    PUSH DS ; PUSH <buffer>     destination buffer in the caller's DS
9a <off> <seg>    CALL FAR <send helper>
```

A command counts as *complete* only when the literal is pushed whole. When the
DLL builds the text with `sprintf` or `strcat`, the final bytes are not statically
readable, and the command is recorded as **unresolved** instead of guessed.

### 2. The citation in the source names a real address

Each `transport.write(...)` carries `source="<dll> <paragraph>:<offset>"`. A
paragraph is Ghidra's NE placement, `0x1000 + (n - 1) * 8`; a value below `0x1000`
is read as a bare NE segment number, because the tree grew both conventions.
`tools/audit_source.py` parses the package's AST, and for every send call:

* requires a `source=` argument;
* resolves the citation to the literal or the push site it names;
* compares the emitted text against it, after collapsing `%lf`/`%d`/`%s` to one
  placeholder, since the DLL builds `%lf` where the port has already formatted
  the number.

Two shapes need more than a straight comparison, and both are proved rather than
excused:

* **Substituted field.** `APRETUNE.DLL` stores `DIAG:BLOC:ABUS SMP_YO_PHSLK`
  because it only ever sends that one node; the port takes the node as an
  argument. The literal's fixed head and tail must match the port's template.
* **Two commands in one write.** The latch write sends
  `DIAG:LATCH:SEL "...";` and `DIAG:LATCH:VAL n;` in a single message, and each
  half is pushed from its own address. The citation names both
  (`test_lib.dll 1028:41d9+41ef`) and both literals must appear in order.

### 3. The trace matches

`python -m esg_svc.cli trace-all` writes `re/expected_traces.json` from a dry run
of all 46 procedures, and `tools/audit.py` re-resolves every citation in it. This
catches the case where a command is right but filed under the wrong offset.

### 4. Limits come only from the datapack

`esg_svc/datapacks/parser.py` parses the shipped `*.000`/`*.014`/`*.003` files.
A procedure may not hard-code a limit, and a datapoint whose lower limit is not
below its upper limit is evaluated the way `libRangeTest` does it
(`test_lib.dll 1008:253b`, 129 bytes): when `lower >= upper` only the upper bound
is checked. That is reproduced in `Datapoint.in_limits()` and covered by
`TestInLimitsMatchesLibRangeTest`.

## What the audit reports today

```
$ python tools/audit.py
146 citations, 0 failing        push 100, prefix 46

$ python tools/audit_source.py
98 citation(s), 0 failing       push 66, string 27, dynamic 5
```

The 5 `dynamic` citations are the `:POW:ATT 0dB` and `:COUP ` preamble pair. Those
literals are *not* in `drv4400B.dll`: each procedure DLL carries its own copy and
pushes it from a shared routine inside itself, because the segment immediate
passed to the driver must point at the caller's own data segment. The 92 sites are
proved independently by `tools/preamble.py`, and `POW_ATT_SITES` / `COUP_SITES`
in `esg_svc/driver.py` are generated from it.

## What is deliberately not emitted

Seven adjustments build commands the binary does not let us read. They are listed
in a class-level `UNRESOLVED` tuple with the code offset and the format string, and
the datapoints that depend on them are **skipped**, never passed and never
approximated. A plausible-looking guess would be worse than a skip on an
instrument where a wrong level can damage the output stage.

| Procedure | Offsets | Why unreadable |
|---|---|---|
| `Aalcbias` | `AALCBIAS.DLL 1000:16e2`, `AALCBIAS.DLL 1000:1724` | `DIAG:BLOC:I:ATTEN` / `Q:ATTEN` value taken from a jump table at `0x1be0` indexed by `[BP-0x56]`, which is initialised to 0 at `1000:1316` and never reassigned, so the table is unreachable from this datapack |
| `Aalcbias` | `AALCBIAS.DLL 1000:12b4` | 25-iteration bias search; the decompiler fails on the switch at `0x16af` |
| `Aalcadj` | `AALCADJ.DLL 0008:34dc`, `AALCADJ.DLL 0008:34ff` | `sprintf("ALC_DET,%10.10lf", <computed>)` |
| `Aalcflt` | `AALCFLT.DLL 0002:0872`, `AALCFLT.DLL 0002:08b4` | `strcat("DIAG:BLOC:I:ATTEN ", itoa(<computed>))` |
| `Alfout` | `ALFOUT.DLL 1000:180c`, `ALFOUT.DLL 1000:182a`, `ALFOUT.DLL 1000:1845` | `sprintf(<relocated fmt>, ...)` — the format string lives at a relocated address, so the final bytes are not readable |
| `Abrstmd` | `ABRSTMD.DLL 0006:6a9b`, `ABRSTMD.DLL 0006:6b01`, `ABRSTMD.DLL 0006:6b13`, `ABRSTMD.DLL 0006:6b29` | `sprintf("CALE,%lf,DBM", <computed level>)` |
| `Again` | `AGAIN.DLL 1000:096e`, `AGAIN.DLL 1000:09c5` | `sprintf("DIAG:BLOC:I:ATTEN %d", <computed>)` |
| `Alnfgain` | `ALNFGAIN.DLL 1000:079e`, `ALNFGAIN.DLL 1000:07f5` | `sprintf("DIAG:BLOC:I:ATT %d", <computed>)` |

Each offset above appears verbatim in the owning class's `UNRESOLVED` tuple, and
`tests/test_docs.py` fails if a declared offset is missing from this table.

Also not emitted, with the reason recorded in the module:

* **`PPLA_VSA` analyser commands** (16 of them). They go to the spectrum analyser,
  not to the DUT, and the port asks a provider for the reading instead.
* **`PRSEFALL` oscilloscope commands** (5 groups). Same reason.
* **`PNHAR` diagnostic commands** (`DIAG:YO:FREQ`, `DIAG:FRACN:FREQ`,
  `DIAG:SAMP:IF?`, three `DIAG:FLEX:MEM:VAL` writes). The literals are known but
  which datapoint triggers which one is not recovered, so sending them would be a
  guess about ordering.
* **`PSAMYO` `FM_ATTEN`** (8 datapoints). Case `0x16` computes a base-10
  logarithm of a ratio against `DAT_1030_0540`. That constant *is* statically
  readable after all: `1030:0540` holds the single precision `9999.0` (bytes
  `00 3c 1c 46`), the "never measured" sentinel the case compares against. This
  paragraph previously claimed the address held the string `"<MSPS"`; that was
  wrong and is corrected here. The remaining unknown is the 10-vs-20 multiplier
  applied to the logarithm, which is hidden in the x87 sequence around
  `_log10` (`FUN_1008_1adf`, `func_0x1000026c`, `_log10`, `FUN_1020_4dca`).

## Corrections this audit forced

The audit found real errors, not just formatting drift. Each is worth recording
because the same mistake could recur:

1. `:POW:ATT 0dB` and `:COUP ` were cited to `drv4400B.dll`, which contains
   neither string. Every procedure carries its own copy.
2. `PPLS` and `PRSEFALL` emitted `FM:STATE OFF` and `PM:STATE OFF`, copied from
   `PHAR`. Neither DLL contains those literals in any segment. Both writes were
   removed.
3. Function addresses had been cited instead of literal addresses throughout
   `driver.py`, so the audit compared a command against instruction bytes.
4. `PFCALC`-style NE segment numbers and Ghidra paragraphs had been mixed, so
   some citations were off by the 8-paragraph stride.
5. `PHAR`'s `FM:STATE OFF` cited `1008:05c4`, which holds the instruction bytes;
   the `PUSH DS` is at `1008:05c0`.
6. `PPLS`' `check_unlock` cited `PPLS.DLL 1008:09cce`, a typo rather than an
   address.
