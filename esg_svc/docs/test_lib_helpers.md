# test_lib.dll — shared helper library

`test_lib.dll` (116429 bytes, 6 NE segments) is the runtime every one of the 46
E4425B procedures links against. It is not a driver: it holds the measurement
plumbing, the datapack token parsers, the calibration-file reader and the
operator prompts.

Segment layout (Ghidra paragraphs, `0x1000 + (N-1)*8`):

| segment | kind | length | Ghidra paragraph |
|---------|------|--------|------------------|
| 1 | CODE | 0x1599 | 1000 |
| 2 | CODE | 0x34a7 | 1008 |
| 3 | CODE | 0x03c0 | 1010 |
| 4 | CODE | 0x7dae | 1018 |
| 5 | CODE | 0x005f | 1020 |
| 6 | DATA | 0x6344 | 1028 |

Every export address points three bytes before the Borland far prologue
(`45 55 8b ec` = `INC BP` / `PUSH BP` / `MOV BP,SP`). Create functions at
`export + 3`.

## Exports

| address | name |
|---------|------|
| 1000:0000 | entry |
| 1000:00b4 | WEP / Ordinal_1 |
| 1000:1354 | C_FNGetModelFmnDx |
| 1000:1380 | C_FnInterpolate |
| 1000:13c9 | C_FnPrompt_User |
| 1000:1494 | C_ProUnd |
| 1008:0000 | libParseParens |
| 1008:0094 | libParseList |
| 1008:0115 | libParseList2Str |
| 1008:017d | libParseMult |
| 1008:0221 | libParseUnit |
| 1008:0278 | libParseMultAndUnit |
| 1008:0365 | libParseCoup |
| 1008:03bc | libParseCoup2Str |
| 1008:03fd | libParsePath |
| 1008:0454 | libParseSrc |
| 1008:04ab | libParseTrig |
| 1008:0502 | libMain |
| 1008:05e4 | Version |
| 1008:062f | ErrorHandler |
| 1008:064b | libCalInfo |
| 1008:0a8d | libCalRead |
| 1008:0ee0 | libConfig_8901 |
| 1008:149f | libCounterInit |
| 1008:173d | libCounterRead |
| 1008:1878 | libDelayMSec |
| 1008:1937 | libDutSpec |
| 1008:1a4b | libDutVerifyOption |
| 1008:1b0f | libFileExist |
| 1008:1bda | libHpfSelect |
| 1008:1f11 | libLpfSelect |
| 1008:226c | libPromptError |
| 1008:22b7 | libPromptTest |
| 1008:23a0 | libPromptTestDialog |
| 1008:2538 | libRangeTest |
| 1008:25bc | libRegisterDut |
| 1008:2608 | libRegisterEte |

## libRangeTest — `1008:253b`, 129 bytes

`undefined2 __stdcall16far libRangeTest(uint *in_range, double measured,
double lower, double upper)`

* `in_range == NULL` → return `0xb0c`.
* `lower < upper` → `*in_range = (upper >= measured) && (lower <= upper)`.
* `lower >= upper` → `*in_range = (measured <= upper)`.
* returns 0.

The decompiler's parameter names are misleading: the second argument is the
measured value, the third the lower limit, the fourth the upper limit.
Disassembly confirms the order (`FLD [BP+0x1a]` = measured, `FCOMP [BP+0x12]` =
upper).

**Port consequence.** `Datapoint.in_limits()` in
`esg_svc/datapacks/parser.py` reproduces this exactly, including the degenerate
`lower >= upper` case where the lower bound is dropped. A `None` limit is the
port's stand-in for the original's `±DBL_MAX` sentinel.

## libDutVerifyOption — `1008:1a4e`, 151 bytes

`undefined2 __stdcall16far libDutVerifyOption(undefined4 dut)`

Returns 0 when the datapack's OPTION tag is satisfied, `0xaf1` when it is not.

The check is skipped (returns 0) when any of these hold:

* the DUT's option string at `dut+0x26` is empty;
* the required tag at `*(long*)0x28c` is empty;
* `_stricmp(dut_options, required) == 0`;
* `_strcmp(required, "**") == 0` (segment 6 offset `0x2b9a`);
* the first character of the DUT option string is NUL.

Otherwise `_strstr(dut_options, required)` decides: found → 0, not found →
`0xaf1`.

**Port consequence.** `**` in the OPTION column means "no requirement". Any
other tag must appear as a case-insensitive substring of the instrument's
option string. The port's option gate must use substring matching, not equality.

## libParseList — `1008:0097`, 126 bytes

`undefined2 __stdcall16far libParseList(undefined2 *out, long token, long table)`

Walks a table of 6-byte entries (`{far char *name; uint16 value}`) terminated by
a null far pointer, comparing each name with `_stricmp`. On a match it stores
the entry's value through `out` and returns 0. A null token, null table or null
`out` returns `0x61`.

**Port consequence.** Datapack tokens (`HI`/`LO`/`MID`, `PUL`/`BUR`/`PERF`,
`STD`/`PERF`, `INT_MOD`/`EXT1`/`EXT2`, ...) are matched case-insensitively. The
port's enum lookups must upper-case before comparing, which they do.

## libParseMultAndUnit — `1008:0224`, 84 bytes

`undefined2 __stdcall16far libParseMultAndUnit(long token, long out)`

Null-check both arguments (→ `0x61`), copy a 44-byte scratch buffer from
segment 6 offset `0x2c2`, then tail-call `libParseList(token, out, scratch)`.

The scratch buffer at `0x2c2` is **not** a printable string: its bytes are
`ff ff 00 00 80 00 ff ff ...`, i.e. a table of far pointers into the DLL's own
segment plus 16-bit multipliers. The decompiler renders it as garbage because
the entries are relocations, not text. The multiplier values are therefore not
statically readable from the data segment alone.

**Port consequence.** The port does not attempt to reproduce the multiplier
table. Datapack values are already stored in their final units (`Vdc`, `dB`,
`DAC #`, `NSEC`, `%`), so no multiplier is applied. This is recorded as a
limitation rather than guessed.

## libDelayMSec — `1008:187b`, 188 bytes

`undefined2 __stdcall16far libDelayMSec(long milliseconds)`

A millisecond busy-wait that pumps the Windows message queue: it samples
`_ftime()`'s millisecond field, accumulates elapsed milliseconds, and calls
`PeekMessage` / `TranslateMessage` / `DispatchMessage` on every iteration until
the requested total is reached. `milliseconds <= 0` returns immediately.

It emits **no SCPI** and does not touch the instrument.

**Port consequence.** `transport.wait(ms / 1000)`. The trace records the delay
against the preceding command so a dry run reproduces the original's timing.

## libCounterInit — `1008:14a2`, 639 bytes

`int __stdcall16far libCounterInit(undefined2 ete)`

Looks up two ETE slots (`FUN_1008_2a0d(ete, 0x191, ...)` and
`FUN_1008_2a0d(ete, 500, ...)`), then branches on the counter model:

* `"Hp53131a"` (segment 6 offset `0x2b31`): `FUN_1018_035c`, `libDelayMSec(1000)`,
  `FUN_1018_04fd`.
* `"Hp5351b"` (segment 6 offset `0x2b59`): two `FUN_1018_04fd` calls.
* anything else → error `0xaf0`.

All of this goes through the ETE driver, never through the DUT transport.

**Port consequence.** Counter setup is model-specific and lives behind the
provider. The port asks the provider for a counter reading and does not
synthesise counter SCPI.

## libCounterRead — `1008:1740`, 312 bytes

`int __stdcall16far libCounterRead(long out)`

Null `out` → `0xb0c`. Otherwise two ETE lookups, `FUN_1018_6381`,
`FUN_1018_0259`, `FUN_1018_63d2`. No DUT SCPI.

## libPromptTest — `1008:22ba`, 230 bytes

`undefined2 __stdcall16far libPromptTest(long text)`

Null `text` → `0xb0c`. Splits the text on the separator byte at segment 6
offset `0x2c05` (a single `0x01` control character, not printable), copies each
segment into a 4096-byte buffer, and shows one message box per segment titled
`"Test Setup Change"` (segment 6 offset `0x2c28`). A message-box result of 2
(`IDCANCEL`) returns `0x805` and aborts the procedure.

**Port consequence.** The original's multi-page setup prompts are one prompt per
`\x01`-separated segment. The port's `ManualProvider` prompts once per
datapoint instead, which is the same interaction granularity the operator sees.

## libCalInfo — `1008:064e`, 1082 bytes

`undefined2 __stdcall16far libCalInfo(undefined2 model, undefined2 serial,
int *data_points)`

Reads the calibration file through `GetPrivateProfileString` /
`GetPrivateProfileInt`. Keys, with their segment 6 offsets:

| key | offset |
|-----|--------|
| `Model_` | 0x28ef |
| `SerNum_` | 0x28f8 |
| `UseDefaultIfNoCal` | 0x2902 |
| `WarnIfDefaultUsed` | 0x2914 |
| `CalDueDate` | 0x29c8 |
| `AllowCalOutOfDate` | 0x29d5 |
| `DataPoints` | 0x2a75, 0x2a8b |
| `DataFormat` | 0x2aaa |

Error codes:

| code | meaning |
|------|---------|
| `0xb0a` | no calibration data for this model/serial |
| `0xb07` | calibration is out of date and `AllowCalOutOfDate` is 0 |
| `0xb0b` | `DataPoints` missing or zero |
| `0xb10` | calibration file missing |
| `0xb0c` | null argument |
| `0x805` | operator cancelled a prompt |
| `0xaf4` | calibration record failed to parse |

`*data_points` receives the `DataPoints` value on success.

**Port consequence.** The calibration file is a Windows INI keyed
`Model_<n>` / `SerNum_<n>`. The port's calibration model must use the same key
names and reproduce the same four failure conditions, in the same order:
missing file → missing record → out-of-date → missing datapoint count.

## libCalRead — `1008:0a90`, 1066 bytes

`undefined2 __stdcall16far libCalRead(...)`

Reads the calibration records themselves. The Ghidra decompiler fails on this
function (`Low-level Error: Forced merge caused intersection`), so the
behaviour below is read from the disassembly.

Flow:

1. `libFileExist("hp_esg.cal")` (segment 6 offset `0x2a80`); missing → `0xb10`.
2. `GetPrivateProfileInt("DataPoints", 0, ...)`; zero → `0xb0b`.
3. Copy two 24-byte and 20-byte scratch blocks from segment 6 offsets `0x672`
   and `0x68a`. The `0x672` block is a table of `{int16, int16, int16}` triples
   `(-1,0,1) (-1,0,2) (-1,0,3)` — the three supported `DataFormat` values.
4. `GetPrivateProfileString("DataFormat", "*", ...)`; a result of 1 means the
   key was absent → `0xb09`.
5. `_strtok` the format string on `";"` (offset `0x2ab7`), then `_strstr` for
   `"STRING["` (offset `0x2ab9`). A match means the record is a string field:
   `_atoi` the bracketed length, `GetPrivateProfileString` the value, and if the
   returned length is 0 or -1 → `0x61`.
6. Otherwise the field is numeric: `_strtok` on `"#"` (offset `0x2ac3`),
   `GetPrivateProfileString` the value, `_atof` it, and compare against
   `+DBL_MAX` (the double at segment 6 offset `0x61cc` is exactly
   `1.7976931348623157e+308`). A value equal to `+DBL_MAX` → `0x61`.
7. Loop over `DataPoints` records, each with a `;`-separated field list, storing
   doubles into the caller's array.
8. A record count that does not equal the `DataPoints` argument → `0xb0b`.

**Port consequence.** The calibration file stores one record per datapoint, with
`;`-separated fields, `#`-separated sub-fields, and `STRING[n]` marking a text
field. `+DBL_MAX` is the "no value" sentinel. The port's calibration reader must
honour all three separators and the sentinel.

## What the port does *not* reproduce

* The multiplier table behind `libParseMultAndUnit` (relocated far pointers, not
  statically readable). Datapack values are already in final units.
* The ETE driver calls inside `libCounterInit` / `libCounterRead` /
  `libConfig_8901`. These are instrument-driver traffic, not DUT SCPI, and the
  port reaches them through the measurement provider instead.
* The Windows message pump inside `libDelayMSec`. The port only reproduces the
  elapsed time.
