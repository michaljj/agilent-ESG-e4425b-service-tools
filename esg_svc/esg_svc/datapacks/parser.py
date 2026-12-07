"""Parser for Agilent ESG_AP/DP datapack files.

Datapack files live in ``ESG_APDP/DP`` and are plain text.  A file holds one
or more test blocks; each block is::

    ==============================================================================
           TEST 2:   Harmonics (normal mode)             [ TEST10 ]

           MEASUREMENT$;VERNIER$;FREQ(MHZ);HARM_NO

    DPT #          DATAPOINT NAME             LL    UL   UNITS   PRT  RDC  OPTION
    -----  --------------------------------  ----- ----- ------  ---  ---  -------
       1.  HARM_HKUP;0;0;0                    **   **    **      **   **    **
       2.  HARM;HI;.25;2                      **   -30   dBc     NON  NO    ALL
      36.  STORE;0;0;0                        **   **    **      **   **
    ==============================================================================

Column-spec tokens ending in ``$`` are string columns; the rest are numeric.
``**`` means "no value" for a limit and "no restriction" for a flag.

The parser is deliberately strict: anything it cannot classify raises, because
a silently mis-parsed limit would be applied to a real instrument.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

#: A datapoint row.  The index may or may not be followed by a dot (the
#: original files contain both, e.g. "  10   AM_BW_1;...").
_ROW_RE = re.compile(r"^\s*(\d+)\.?\s+(.*)$")
#: Column spec line: indented, and contains a ';' separated token list.
#: The first token is a column kind; case varies between files ("Measurement$").
_COLSPEC_RE = re.compile(r"^\s{3,}([A-Za-z][A-Za-z0-9_$()/ .]*;.*?)\s*$")
#: Header row introducing the datapoint table.
_HEADER_RE = re.compile(r"^\s*DPT\s*#\s+DATAPOINT\s+NAME")
#: Any horizontal rule: '====', '----', '****'.
_RULE_RE = re.compile(r"^\s*([=*-])\1{3,}\s*$")
#: Dashed column separator under the datapoint header.
_DASH_RE = re.compile(r"^\s*-+(?:\s+-+)*\s*$")
#: Block title: "TEST 2:   Harmonics (normal mode)   [ TEST10 ]".
_TITLE_RE = re.compile(
    r"^\s*(?:TEST\s+(\d+)\s*:\s*)?(.*?)\s*(?:\[\s*(TEST\d+)\s*\])?\s*$"
)
#: Fields on a datapoint row are separated by runs of two or more spaces.
#: Single spaces survive inside a name ("ON/OFF RATIO"), a unit ("DAC #") and
#: between a squeezed LL/UL pair ("-10.1 -9.9"), which is why the tail is
#: re-assembled by type rather than by fixed column offsets.
_FIELD_SPLIT_RE = re.compile(r"\s{2,}")
#: A token that is a number or the "no limit" marker.
_NUMERIC_RE = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$")

#: Trailing fields on every datapoint row, in order.  The header row decides
#: which of the flag columns are present: most files use ``PRT RDC OPTION``
#: but some (e.g. ``psamyo.000``) use ``PRT SP OPTION``.
_ROW_TAIL_FIELDS = ("ll", "ul", "units", "prt", "rdc", "option")

#: Header tokens that introduce a flag column, mapped to the field they fill.
#: ``SP`` and ``RDC`` occupy the same slot: both are a per-row print/record
#: control flag, and no file uses both.
_FLAG_COLUMNS = {"PRT": "prt", "RDC": "rdc", "SP": "rdc", "OPTION": "option"}

#: Values that mean "absent" in a limit or flag position.
_NULL_TOKENS = frozenset({"**", ""})

#: Every value that can appear in the PRT, RDC or OPTION column.  Used to
#: strip those columns from the right, because the original files sometimes
#: squeeze UL and UNITS together with a single space.  Option tags are
#: arbitrary digit-prefixed "TO" codes (``2TO``, ``136TO``), so they are
#: matched by pattern rather than by enumeration.
_FLAG_RE = re.compile(r"^(?:\*\*|ALL|NON|NO|UNB|TS|TA|TO|\d*TO)$", re.IGNORECASE)


class DatapackError(ValueError):
    """Raised when a datapack cannot be parsed without guessing."""


@dataclass(frozen=True)
class Column:
    """One column of a datapoint's argument list."""

    name: str
    is_string: bool

    @property
    def key(self) -> str:
        """Normalised lookup key: upper-case, ``$`` and unit suffix removed."""
        base = self.name.rstrip("$")
        base = re.sub(r"\(.*?\)", "", base)
        return base.strip().upper()


@dataclass(frozen=True)
class Datapoint:
    """One row of a datapoint table."""

    index: int
    name: str
    args: tuple[str, ...]
    ll: float | None
    ul: float | None
    units: str | None
    prt: str | None
    rdc: str | None
    option: str | None
    raw: str

    def arg(self, columns: "list[Column]", key: str) -> str | None:
        """Return the value of the column whose normalised key matches.

        The datapoint name occupies the first column (``ACTION``, ``MEASUREMENT$``,
        ``TEST$``, ...), so ``args[0]`` belongs to ``columns[1]``.
        """
        for i, col in enumerate(columns):
            if col.key != key.upper():
                continue
            if i == 0:
                return self.name
            return self.args[i - 1] if i - 1 < len(self.args) else None
        return None

    def arg_float(self, columns: "list[Column]", key: str) -> float | None:
        value = self.arg(columns, key)
        if value is None or value in _NULL_TOKENS:
            return None
        return float(value)

    def in_limits(self, value: float) -> bool:
        """Apply the datapack limits exactly as ``libRangeTest`` does.

        Recovered from ``test_lib.dll`` ``1008:253b`` (129 bytes).  The original
        takes ``(measured, lower, upper)`` and returns 1 for in-range:

        * when ``lower < upper`` (the normal case) the value must satisfy
          ``lower <= measured <= upper``;
        * when ``lower >= upper`` (a degenerate or inverted pair) only
          ``measured <= upper`` is checked -- the lower bound is ignored.

        A ``None`` limit is treated as unbounded, which the original expresses
        by storing ``+DBL_MAX`` / ``-DBL_MAX`` in the limit slot.
        """
        if self.ll is not None and self.ul is not None and self.ll >= self.ul:
            return value <= self.ul
        if self.ll is not None and value < self.ll:
            return False
        if self.ul is not None and value > self.ul:
            return False
        return True


@dataclass
class TestBlock:
    """One ``TEST n:`` block inside a datapack file."""

    number: int | None
    title: str
    tag: str | None
    columns: list[Column]
    datapoints: list[Datapoint] = field(default_factory=list)

    def by_name(self, name: str) -> list[Datapoint]:
        return [d for d in self.datapoints if d.name == name]

    def first(self, name: str) -> Datapoint:
        matches = self.by_name(name)
        if not matches:
            raise KeyError(f"{name!r} not present in block {self.title!r}")
        return matches[0]


@dataclass
class Datapack:
    """A parsed datapack file."""

    path: Path
    blocks: list[TestBlock]

    @property
    def block(self) -> TestBlock:
        """The single block, for the common one-block-per-file case."""
        if len(self.blocks) != 1:
            raise DatapackError(
                f"{self.path.name}: expected exactly one block, found {len(self.blocks)}"
            )
        return self.blocks[0]


def _parse_number(token: str) -> float | None:
    if token in _NULL_TOKENS:
        return None
    try:
        return float(token)
    except ValueError as exc:
        raise DatapackError(f"not a number: {token!r}") from exc


def _parse_columns(spec: str) -> list[Column]:
    columns = []
    for token in spec.split(";"):
        token = token.strip()
        if not token:
            continue
        columns.append(Column(name=token, is_string=token.endswith("$")))
    if not columns:
        raise DatapackError(f"empty column spec: {spec!r}")
    return columns


def _is_numeric(token: str) -> bool:
    return token in _NULL_TOKENS or bool(_NUMERIC_RE.match(token))


def _starts_numeric(token: str) -> bool:
    first = token.split(None, 1)[0] if token else ""
    return _is_numeric(first)


def _resolve_limits(
    index: int, tokens: list[str], line: str
) -> tuple[str, str, str | None]:
    """Split the remaining tokens into (LL, UL, UNITS).

    The original files squeeze adjacent columns together with a single space
    when the values are wide, so the token count alone is not decisive:

    * ``-10.1 -9.9`` + ``DBM``  -> LL and UL merged
    * ``-0.15`` + ``0.15 dB``   -> UL and UNITS merged
    * ``-50`` + ``50`` + ``DAC #`` -> all three separate
    """
    if not tokens:
        raise DatapackError(f"row {index}: no limit columns: {line!r}")

    if len(tokens) == 1:
        parts = tokens[0].split()
        if len(parts) < 2:
            raise DatapackError(f"row {index}: cannot split limits: {line!r}")
        return parts[0], parts[1], (" ".join(parts[2:]) or None)

    if len(tokens) == 2:
        first, second = tokens
        if _is_numeric(first) and _starts_numeric(second):
            ul, *unit = second.split(None, 1)
            return first, ul, (unit[0] if unit else None)
        parts = first.split()
        if len(parts) != 2:
            raise DatapackError(
                f"row {index}: cannot split merged limits {first!r}: {line!r}"
            )
        return parts[0], parts[1], second

    ll, ul, *unit = tokens
    return ll, ul, (" ".join(unit) or None)


def _split_tail(
    index: int, tail: list[str], line: str, flag_fields: tuple[str, ...]
) -> dict[str, str]:
    """Map the trailing tokens of a row onto the LL/UL/UNITS/PRT/RDC/OPTION fields.

    ``flag_fields`` names the flag columns declared by the block header, in
    left-to-right order (e.g. ``("prt", "rdc", "option")``).  Exactly that
    many tokens are stripped from the right, so a unit that happens to look
    like a flag (``NONE``) is never eaten.
    """
    stripped: list[str] = []
    while len(stripped) < len(flag_fields) and tail:
        last = tail[-1]
        if _FLAG_RE.match(last):
            stripped.append(tail.pop())
            continue
        # Two flags squeezed into one field with a single space, e.g.
        # ``ALL **`` in psamyo.000.  Only split when every part is a flag.
        parts = last.split()
        if len(parts) > 1 and all(_FLAG_RE.match(p) for p in parts):
            tail.pop()
            stripped.extend(reversed(parts))
            continue
        break

    ll, ul, units = _resolve_limits(index, tail, line)
    # stripped is right-to-left; pad on the left so it lines up with flag_fields.
    stripped += [""] * (len(flag_fields) - len(stripped))
    values = dict(zip(reversed(flag_fields), stripped))
    return {
        "ll": ll,
        "ul": ul,
        "units": units or "",
        "prt": values.get("prt", ""),
        "rdc": values.get("rdc", ""),
        "option": values.get("option", ""),
    }


def _parse_row(
    line: str, columns: list[Column], flag_fields: tuple[str, ...]
) -> Datapoint:
    match = _ROW_RE.match(line)
    if not match:
        raise DatapackError(f"not a datapoint row: {line!r}")
    index = int(match.group(1))

    fields = _FIELD_SPLIT_RE.split(match.group(2).strip())
    if len(fields) < 2:
        raise DatapackError(f"row {index}: no limits column: {line!r}")
    head, *tail = fields
    values = _split_tail(index, tail, line, flag_fields)

    name, *args = head.split(";")
    name = name.strip()
    args = tuple(a.strip() for a in args)

    if len(args) > len(columns):
        raise DatapackError(
            f"row {index} ({name}): {len(args)} args but only {len(columns)} columns"
        )

    def clean(key: str) -> str | None:
        value = values[key]
        return None if value in _NULL_TOKENS else value

    return Datapoint(
        index=index,
        name=name,
        args=args,
        ll=_parse_number(values["ll"]),
        ul=_parse_number(values["ul"]),
        units=clean("units"),
        prt=clean("prt"),
        rdc=clean("rdc"),
        option=clean("option"),
        raw=line.rstrip(),
    )


def _parse_flag_fields(header: str, title: str) -> tuple[str, ...]:
    """Read the flag columns declared by a ``DPT #`` header row.

    Returns the field names in left-to-right order, e.g.
    ``("prt", "rdc", "option")`` for ``PRT RDC OPTION`` and
    ``("prt", "rdc", "option")`` for ``PRT SP OPTION``.
    """
    tokens = header.split()
    try:
        start = tokens.index("UNITS") + 1
    except ValueError:
        raise DatapackError(
            f"block {title!r}: datapoint header has no UNITS column: {header!r}"
        ) from None
    fields: list[str] = []
    for token in tokens[start:]:
        field = _FLAG_COLUMNS.get(token.upper())
        if field is None:
            raise DatapackError(
                f"block {title!r}: unknown flag column {token!r} in {header!r}"
            )
        fields.append(field)
    if not fields:
        raise DatapackError(
            f"block {title!r}: datapoint header declares no flag columns: {header!r}"
        )
    return tuple(fields)


def _split_title(line: str) -> tuple[int | None, str, str | None]:
    """Split a block title line into (number, title, tag)."""
    m = _TITLE_RE.match(line)
    assert m is not None
    number = int(m.group(1)) if m.group(1) else None
    return number, m.group(2).strip(), m.group(3)


def parse_text(text: str, path: Path | None = None) -> Datapack:
    """Parse datapack text into blocks.

    Structure is located by the column-spec line, which is the only line that
    is indented, contains ``;`` and starts with an upper-case token.  The
    title is the nearest preceding non-blank, non-rule line.  Datapoints are
    the numbered rows between the ``DPT #`` header and the next rule line.
    """
    lines = text.splitlines()
    blocks: list[TestBlock] = []

    for i, line in enumerate(lines):
        if not _COLSPEC_RE.match(line):
            continue
        spec = _COLSPEC_RE.match(line).group(1)

        # Walk back to the title line.
        title_line = None
        for j in range(i - 1, -1, -1):
            candidate = lines[j]
            if not candidate.strip() or _RULE_RE.match(candidate):
                continue
            title_line = candidate
            break
        if title_line is None:
            raise DatapackError(f"column spec at line {i + 1} has no title")

        number, title, tag = _split_title(title_line)
        block = TestBlock(
            number=number, title=title, tag=tag, columns=_parse_columns(spec)
        )

        # Find the datapoint header, then the dashed separator that defines
        # the column spans.
        k = i + 1
        while k < len(lines) and not _HEADER_RE.match(lines[k]):
            if _RULE_RE.match(lines[k]):
                break
            k += 1
        if k >= len(lines) or not _HEADER_RE.match(lines[k]):
            raise DatapackError(
                f"block {title!r} at line {i + 1} has no datapoint header"
            )
        flag_fields = _parse_flag_fields(lines[k], title)
        k += 1
        while k < len(lines) and not lines[k].strip():
            k += 1
        if k >= len(lines) or not _DASH_RE.match(lines[k]):
            raise DatapackError(
                f"block {title!r} at line {i + 1} has no column separator"
            )
        k += 1

        while k < len(lines):
            row = lines[k]
            if _RULE_RE.match(row):
                break
            if not row.strip():
                k += 1
                continue
            if not _ROW_RE.match(row):
                break
            block.datapoints.append(_parse_row(row, block.columns, flag_fields))
            k += 1

        if not block.datapoints:
            raise DatapackError(
                f"block {title!r} at line {i + 1} has no datapoints"
            )
        blocks.append(block)

    if not blocks:
        raise DatapackError("no test blocks found")

    return Datapack(path=path or Path("<memory>"), blocks=blocks)


def load(path: str | Path) -> Datapack:
    """Load and parse a datapack file."""
    path = Path(path)
    return parse_text(path.read_text(encoding="latin-1"), path)
