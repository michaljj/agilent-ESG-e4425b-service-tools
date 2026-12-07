"""Verification tests for the datapack parser.

These tests read the original datapack files shipped with ESG_AP/DP 7.00 and
assert that every datapoint, limit, unit and flag is recovered exactly.  They
are the ground truth for the port: if a limit is wrong here, a real instrument
gets a wrong pass/fail verdict.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from esg_svc.datapacks import parser

DP_DIR = Path(
    os.environ.get(
        "ESG_DP_DIR",
        str(Path(__file__).resolve().parents[2] / "HP_SVC" / "ESG_APDP" / "DP"),
    )
)

pytestmark = pytest.mark.skipif(
    not DP_DIR.is_dir(), reason=f"datapack directory not found: {DP_DIR}"
)

#: The 18 E4425B performance tests and the datapack each one uses.
E4425B_TESTS = {
    "PFMACCY": "pfmaccy.000",
    "PFMDIST": "pfmdist.017",
    "PAMACCY": "pamaccy.014",
    "PAMDIST": "pamdist.014",
    "PPMACCY": "ppmaccy.000",
    "PPMDIS": "ppmdis.017",
    "PFMFRSP": "pfmfrsp.000",
    "PAMFRSP": "pamfrsp.014",
    "PPMFRSP": "ppmfrsp.000",
    "PDCFM": "pdcfm.014",
    "PHAR": "phar.014",
    "PNHAR": "pnhar.014",
    "PPLA_VSA": "ppla_vsa.014",
    "PPLS": "ppls.003",
    "PRSEFALL": "prsefall.003",
    "PSAMYO": "psamyo.000",
    "PFRACN": "pfracn.000",
    "UABUS": "uabus.000",
}

#: The 28 E4425B adjustments, all of which use the shared ``.000`` datapack.
E4425B_ADJUSTMENTS = [
    "AABUSCAL", "APRETUNE", "AVCOBIAS", "AINTSRC", "AKVFRQ", "ATBASE",
    "AFMOFS", "AFMPATH", "AFMBNDOF", "AFMINV", "AFMRTO", "AMDSRCGN",
    "AFMLORTE", "AYOFREQ", "ADCFM", "ALFOUT", "APKDET", "AAUDPTH",
    "ABRSTMD", "AVBLOMX", "AGAIN", "ALNFGAIN", "AALCBIAS", "AALCADJ",
    "APLA_VSA", "ALVLMTR", "AALCFLT", "AAMGN",
]


def _all_datapacks() -> list[Path]:
    return sorted(p for p in DP_DIR.iterdir() if p.is_file())


def test_every_datapack_parses() -> None:
    """Every shipped datapack must parse without guessing."""
    failures = []
    for path in _all_datapacks():
        try:
            parser.load(path)
        except parser.DatapackError as exc:
            failures.append(f"{path.name}: {exc}")
    assert not failures, "unparsed datapacks:\n" + "\n".join(failures)


def test_every_datapack_has_datapoints() -> None:
    for path in _all_datapacks():
        datapack = parser.load(path)
        for block in datapack.blocks:
            assert block.datapoints, f"{path.name}: block {block.title!r} is empty"


def test_every_row_is_accounted_for() -> None:
    """No numbered row in the source may be silently dropped."""
    for path in _all_datapacks():
        text = path.read_text(encoding="latin-1")
        datapack = parser.load(path)
        parsed = sum(len(b.datapoints) for b in datapack.blocks)
        # Count rows the same way the parser does: numbered lines inside a
        # datapoint table.  A mismatch means a row was skipped.
        expected = 0
        in_table = False
        for line in text.splitlines():
            if parser._HEADER_RE.match(line):
                in_table = True
                continue
            if in_table and parser._RULE_RE.match(line):
                in_table = False
                continue
            if in_table and parser._ROW_RE.match(line):
                expected += 1
        assert parsed == expected, (
            f"{path.name}: parsed {parsed} rows, source has {expected}"
        )


def test_raw_line_preserved() -> None:
    """Each datapoint keeps its original source line for provenance."""
    for path in _all_datapacks():
        datapack = parser.load(path)
        for block in datapack.blocks:
            for point in block.datapoints:
                assert point.raw.strip(), f"{path.name}: empty raw line"
                assert point.name in point.raw


@pytest.mark.parametrize("test_name,filename", sorted(E4425B_TESTS.items()))
def test_e4425b_test_datapack(test_name: str, filename: str) -> None:
    path = DP_DIR / filename
    assert path.is_file(), f"{test_name}: missing datapack {filename}"
    datapack = parser.load(path)
    block = datapack.block
    assert block.datapoints
    assert block.columns
    # Every datapoint must have a name and at most one arg per column.
    for point in block.datapoints:
        assert point.name
        assert len(point.args) <= len(block.columns)


@pytest.mark.parametrize("adjustment", E4425B_ADJUSTMENTS)
def test_e4425b_adjustment_datapack(adjustment: str) -> None:
    path = DP_DIR / f"{adjustment.lower()}.000"
    assert path.is_file(), f"{adjustment}: missing datapack {path.name}"
    datapack = parser.load(path)
    assert datapack.block.datapoints


# --- specific regression cases ------------------------------------------------

def test_merged_limits_single_space() -> None:
    """``-10.1 -9.9`` is LL and UL, not one token."""
    block = parser.load(DP_DIR / "aamgn.000").block
    point = block.first("AM_DAC_1_GAIN")
    assert point.ll == -10.1
    assert point.ul == -9.9
    assert point.units == "DBM"


def test_merged_ul_and_units() -> None:
    """``0.15 dB`` is UL and UNITS, not one token."""
    block = parser.load(DP_DIR / "pdmpla.005").block
    point = block.first("DELT")
    assert point.ll == -0.15
    assert point.ul == 0.15
    assert point.units == "dB"


def test_unit_with_space() -> None:
    """``DAC #`` is a single unit containing a space."""
    block = parser.load(DP_DIR / "aaudpth.000").block
    point = block.first("LIN_AM_OFST")
    assert point.units == "DAC #"
    assert point.ll == -50.0
    assert point.ul == 50.0


def test_digit_prefixed_option_tag() -> None:
    """Option tags are arbitrary digit-prefixed TO codes."""
    block = parser.load(DP_DIR / "pcdma.018").block
    point = block.first("ACPR1L")
    assert point.option == "136TO"
    assert point.ul == -61.0
    assert point.units == "dB"


def test_missing_option_column() -> None:
    """The STORE row of phar.014 has no OPTION column."""
    block = parser.load(DP_DIR / "phar.014").block
    store = block.first("STORE")
    assert store.option is None
    assert store.ll is None and store.ul is None


def test_row_index_without_dot() -> None:
    """``  10   AM_BW_1;...`` has no trailing dot on the index."""
    block = parser.load(DP_DIR / "pamfrsp.014").block
    point = block.first("AM_BW_1")
    assert point.index == 10


def test_name_with_space() -> None:
    """``ON/OFF RATIO`` is one datapoint name containing a space."""
    block = parser.load(DP_DIR / "ppls.003").block
    point = block.first("ON/OFF RATIO")
    assert point.args == ("STD", "HI", ".25")
    assert point.ll == 80.0
    assert point.ul is None


def test_limits_are_applied() -> None:
    block = parser.load(DP_DIR / "psamyo.000").block
    point = block.first("+8VOLTS")
    assert point.in_limits(8.0)
    assert not point.in_limits(7.8)
    assert not point.in_limits(8.3)


def test_unbounded_limit() -> None:
    block = parser.load(DP_DIR / "phar.014").block
    point = block.first("HARM")
    assert point.ll is None
    assert point.in_limits(-1000.0)
    assert not point.in_limits(-29.0)


def test_column_lookup() -> None:
    """The datapoint name is the value of the first column."""
    block = parser.load(DP_DIR / "psamyo.000").block
    point = block.first("+8VOLTS")
    assert point.arg(block.columns, "ACTION") == "+8VOLTS"
    assert point.arg(block.columns, "NODE") == "SMP_P8V"
    assert point.arg_float(block.columns, "FREQ") == 0.0
    assert point.arg(block.columns, "MISSING") is None


class TestInLimitsMatchesLibRangeTest:
    """``libRangeTest`` (test_lib.dll 1008:253b) is the original's limit test.

    Recovered semantics: with ``lower < upper`` the value must lie inside the
    closed interval; with ``lower >= upper`` only ``value <= upper`` is checked.
    """

    @staticmethod
    def point(ll, ul):
        from esg_svc.datapacks.parser import Datapoint

        return Datapoint(
            index=1,
            name="X",
            args=(),
            ll=ll,
            ul=ul,
            units="V",
            prt="ALL",
            rdc=None,
            option=None,
            raw="",
        )

    def test_closed_interval_lower_bound_inclusive(self):
        p = self.point(-1.0, 1.0)
        assert p.in_limits(-1.0) is True

    def test_closed_interval_upper_bound_inclusive(self):
        p = self.point(-1.0, 1.0)
        assert p.in_limits(1.0) is True

    def test_below_lower_fails(self):
        p = self.point(-1.0, 1.0)
        assert p.in_limits(-1.0001) is False

    def test_above_upper_fails(self):
        p = self.point(-1.0, 1.0)
        assert p.in_limits(1.0001) is False

    def test_inverted_limits_check_upper_only(self):
        # LL >= UL: the original drops the lower bound entirely.
        p = self.point(5.0, 1.0)
        assert p.in_limits(0.5) is True
        assert p.in_limits(1.0) is True
        assert p.in_limits(1.0001) is False

    def test_equal_limits_check_upper_only(self):
        p = self.point(2.0, 2.0)
        assert p.in_limits(1.0) is True
        assert p.in_limits(2.0) is True
        assert p.in_limits(2.5) is False

    def test_missing_lower_is_unbounded(self):
        p = self.point(None, 1.0)
        assert p.in_limits(-1e9) is True
        assert p.in_limits(1.5) is False

    def test_missing_upper_is_unbounded(self):
        p = self.point(1.0, None)
        assert p.in_limits(1e9) is True
        assert p.in_limits(0.5) is False

    def test_both_missing_accepts_anything(self):
        p = self.point(None, None)
        assert p.in_limits(-1e9) is True
        assert p.in_limits(1e9) is True
