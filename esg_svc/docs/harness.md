# The Test Executive harness

`testexec.exe` (702992 bytes, 29 NE segments) is the original front end. It
loads a driver DLL, loads per-procedure test/adjustment DLLs, runs them in the
order the ini files specify, and writes a log. Every claim below cites the
function it came from.

Segment layout: 28 CODE segments plus one DATA segment at Ghidra paragraph
`10e0` (segment 29). Segment N maps to paragraph `0x1000 + (N-1)*8`.

## Configuration keys

`testexec.ini` is read with `GetPrivateProfileString`. Keys recovered from
segment 29 (each followed by the section name `DUTS`):

| key | offset | meaning |
|-----|--------|---------|
| `PerfTestPath` | 0x3177 | directory holding the performance-test DLLs |
| `AdjTestPath` | 0x318a | directory holding the adjustment DLLs |
| `DataPackPath` | 0x319c | directory holding the datapack files |
| `PerfTest` | 0x31af | selected performance test name |
| `AdjTest` | 0x31be | selected adjustment name |
| `LogFilePath` | 0x31cc | where the log is written |
| `Family Name` | 0x31e4, 0x322c, 0x3239, 0x3246 | model family |
| `ModelIndex` | 0x3252, 0x3299, 0x32a7 | index into the family's model list |
| `ModelName=` | 0x32ba | written when a `DUTS` entry is created |
| `DeviceIndex=` | 0x32c7 | written alongside `ModelName=` |
| `DefaultHPIBAddress=` | 0x32d6 | fallback HP-IB address |
| `DriverName=` | 0x32ec, 0x32fa | driver DLL for the DUT |
| `CalSpecs=` | 0x330a | calibration-spec list |
| `StopOnError` | 0x4c55, 0x4c75 | stop after the first failing test |

Column headers written into `testexec.ini`'s `DUTS`/`MODELS` tables:
`Model` (0x332e), `Family Name` (0x3335), `Default HP-IB Add` (0x3342),
`Driver` (0x3355), `CalSpec` (0x335d), `Tests` (0x33a8-0x3411),
` description` (0x3421/0x342a), `DriverName` (0x33ee), `DataPackName` (0x33f9).

Per-DUT record keys (read and written): `ModelNumber` (0x343f, 0x352f, 0x361d),
`SerialNumber` (0x344b, 0x3541, 0x362a), `TraceNumber` (0x3458, 0x354f, 0x3604),
`CalDueDate` (0x3464, 0x355c, 0x3611), `HPIBAddress` (0x346f, 0x3568, 0x3638),
`CalData` (0x347b, 0x3575). `NONE` (0x343a, 0x353c) is the sentinel for an
unset value, and `NONE REQUIRED` (0x3789) for an empty requirement list.

The datapack is resolved from the family table, not from the model name:
the strings `" datapack"` (0x3210, 0x33a8), `".DLL"` (0x31de, 0x31fc, 0x3202,
0x3220, 0x33a3) and `"Model"` (0x3225, 0x3398) show the loader concatenating
a model number with `" datapack"` to build the ini key, and with `".DLL"` to
build the module name.

Guard rails the original enforces, with the literal message it shows:

* `"Bad family depend. path in testexec.ini"` (0x4ea1)
* `"Invalid state for \"Stop on Error\" "` (0x4c8e)
* `"Save model() not modified to fit new dir. format."` (0x325e)
* `"Save DUT() not modified to fit new dir. format."` (0x33b3)
* `"Could not load driver DLL"` (0x3047)
* `"Could not find function in DLL"` (0x306f)
* `"Could not retrieve model from driver"` (0x3098)
* `"Ill formed model name returned from driver"` (0x30c7, 0x30fc)

## Entry points the harness resolves at load time

Driver (ETE) entry points, in the order they are looked up
(segment 29 offsets 0x463e-0x46ed): `eteOpen`, `eteClose`, `eteEteInfo`,
`eteIfaceSet`, `eteCalData`, `eteDoUserCal`, `eteSetUserCalFactor`,
`eteEteRequired`, `eteEteToUse`, `eteCalRequired`, `eteCalToUse`,
`eteDllInstrumentType`, `eteDllModelList`, `eteChannel`.

Test-DLL entry points (0x4518-0x4577): `tsEteRequired`, `tsEteToUse`,
`tsDutToUse`, `tsInitDataKey`, `tsMeasure`, `tsDllModelList`,
`tsDllInstrumentType`, `tsDllTestNames`.

The eight `ts*` names are exactly what every test DLL exports. `tsMeasure` is
the generic dispatcher analysed earlier as `TSMEASURE`.

## Sequencing

`Tests=<comma-separated names>` in the model's `Test.ini` section is the run
order. The original does **not** re-sort: the list is authoritative. For
E4425B that list is

```
PFMACCY,PFMDIST,PAMACCY,PAMDIST,PPMACCY,PPMDIS,PFMFRSP,PAMFRSP,PPMFRSP,
PDCFM,PHAR,PNHAR,PPLA_VSA,PPLS,PRSEFALL,PSAMYO,PFRACN,UABUS
```

and every name also has two ini keys next to it:

```
<NAME> datapack=<FILE>
<NAME> description=<TEXT>
```

`Adjust.ini` has the same shape with 28 entries and no `Tests=` line (the
adjustment dialog presents them individually).

## Log format

Recovered from three functions; the literals are verbatim.

### `LOG_REPORT_HEADER` — `1010:3b39`, 914 bytes

Called with a `DUTS` record. Writes, in order:

1. `"Date and Time:  "` (0x56d) followed by `ctime()` of the current time.
2. `"\n\n\n"` (0x57e).
3. `"MODEL NUMBER:  "` (0x582) followed by the DUT's model-number field.
4. `"\n"` (0x592).
5. `"SERIAL NUMBER: "` (0x594) followed by the DUT's serial-number field.
6. `"\n\n\n"` (0x5a4).

The output stream is opened in mode `2` (truncate/create). The function also
stores the model string into the DUT record at `+0x5c` and clears the
datapoint counter at `+100`.

### `LOG_WRITE_SUMMARY` — `1010:4256`, 2747 bytes

Writes `"SUMMARY"` (0x5a9) to the same stream and keeps a second copy in
`summary.txt`. Per-test tally lines:

| literal | offset | meaning |
|---------|--------|---------|
| `" PASSED: "` | 0x5e0 | count of passing datapoints |
| `" FAILED: "` | 0x5ea | count of failing datapoints |
| `" TIME: "` | 0x5f4 | elapsed test time |
| `" FAILED."` | 0x5fc | test-level verdict, failed |
| `" PASSED."` | 0x606 | test-level verdict, passed |
| `" WAS ABORTED. "` | 0x610 | verdict, aborted with a result |
| `" PASSED: "` | 0x61f | summary-block pass count |
| `" FAILED: "` | 0x628 | summary-block fail count |
| `"TIME: "` | 0x631 | summary-block elapsed |
| `" ABORTED (INCOMPLETE)."` | 0x638 | verdict, aborted without a result |

Note the leading spaces: `" PASSED: "` has one, `"TIME: "` has none.

### `LOG_TEST_REPORT` — `1010:4eb3`, 6650 bytes

Writes one test's block. Column header:

| literal | offset |
|---------|--------|
| `"**** TEST: "` | 0x6b2 |
| `" START TIME: "` | 0x6be |
| `"\n"` | 0x6e6 |
| `"TEST INPUT PARAMETERS:"` | 0x6cf |
| `"\n\n"` | 0x6ea |
| `"\n"` | 0x6ed |
| `"-"` | 0x6ef |
| `"\n"` | 0x6f1 |

The column header line is built from `"DATAPOINT"` (0x658), `"DATNUM"` (0x662),
`"UNITS"` (0x669), `"LOWER"` (0x66f), `"UPPER"` (0x675), separated by the
column-padding literals `"                              "` (0x683, 30 spaces),
`"    "` (0x6a2, 4 spaces) and `"      "` (0x6a7, 6 spaces).

Per datapoint row the function writes the value with precision 3 and, when a
limit is absent, the literal `"**"` (0x6fd for the measured value, 0x704 and
0x707 for the lower and upper limit, 0x70a for the upper limit of a
closed-interval row). The verdict column is `"  \n"` (0x70d) for a pass and
`" *\n"` (0x711) for a fail — an asterisk marks the failing row.

The reporter also re-seeks in the log file: for a repeat run of a datapoint it
finds the earlier line by searching for the datapoint's index text, reads to the
end of that line, and rewrites from there. That is why the original can show
retried datapoints in place rather than appending.

### Summary file

`summary.txt` (0x5b4, 0x5c0, 0x5d4, 0x4478) is written beside the main log and
holds only the `SUMMARY` block.

## What the port reproduces and what it does not

Reproduced:

* the run order from `Test.ini`,
* the datapack and description lookup per procedure,
* the limit evaluation (`libRangeTest` semantics),
* the header, test block, per-datapoint row and summary block, with the same
  literals and the same `*` failure marker,
* `StopOnError`.

Not reproduced:

* the `testexec.ini` `DUTS`/`MODELS` editor (a UI for editing the ini files).
  The port reads the ini files and never rewrites them.
* retry-in-place by seeking back into the log. The port appends a second row and
  labels it, because rewriting a text file mid-run is not reproducible.
* the MFC document/view scaffolding (`m_pMainControl`, `TSTDRDLG.CPP`,
  `ETEDRDLG.CPP`, `DTPKSDLG.CPP`, `SLTSTDLG.CPP`, `TSTXCUI.CPP`,
  `SLCTDUTD.CPP`, `TSTEXCCL.CPP`).

## Language note

The original is Borland C++ with Rogue Wave `TString`/`TIDoubleList` containers.
The decompiler renders those container calls as `_string_0_*`,
`__blsh_qm7ostreammx6string` and similar mangled helper names; the string
literals and the call order are still readable, which is what the log format
above is rebuilt from. No claim about the container internals is made.
