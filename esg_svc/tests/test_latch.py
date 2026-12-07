"""Latch/DAC access tests.

The name table is checked against the shipped binary so a transcription error
cannot silently reach a real instrument.
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from esg_svc.procedures.latch import (
    LATCH_NAMES,
    Latch,
    UnknownLatch,
    check_latch,
)
from esg_svc.transport.base import DryRunTransport

HP_SVC = Path(__file__).resolve().parents[2] / "HP_SVC"
STRINGS_CSV = Path(__file__).resolve().parent.parent / "re" / "test_lib_strings.csv"

#: test_lib.dll segment 6, the shared DAC/latch name table.
TABLE_SEGMENT = "6"
TABLE_START = 0x42EF
TABLE_END = 0x50B2


def _binary_table() -> list[str]:
    rows = list(csv.reader(STRINGS_CSV.open(encoding="utf-8")))[1:]
    return [
        r[3]
        for r in rows
        if r[1] == TABLE_SEGMENT and TABLE_START <= int(r[2]) <= TABLE_END
    ]


def test_name_table_matches_binary():
    """Every name in the binary table is accepted, in the same order."""
    binary = [n for n in _binary_table() if n != "NONE"]
    deduped: list[str] = []
    for name in binary:
        if name not in deduped:
            deduped.append(name)
    assert list(LATCH_NAMES) == deduped


def test_no_invented_names():
    """Nothing in LATCH_NAMES is absent from the binary table."""
    binary = set(_binary_table())
    invented = [n for n in LATCH_NAMES if n not in binary]
    assert invented == []


def test_table_size():
    assert len(LATCH_NAMES) == 183
    assert len(set(LATCH_NAMES)) == 183


def test_check_latch_accepts_known():
    assert check_latch("MG_YO: PRETUNE_DAC") == "MG_YO: PRETUNE_DAC"
    assert check_latch("ALC REF DAC") == "ALC REF DAC"


def test_check_latch_rejects_unknown():
    with pytest.raises(UnknownLatch):
        check_latch("BBG Enable")
    with pytest.raises(UnknownLatch):
        check_latch("")


def test_write_emits_single_message():
    transport = DryRunTransport()
    Latch(transport).write("MG_YO: PRETUNE_DAC", 1234)
    assert transport.trace.texts() == [
        'DIAG:LATCH:SEL "MG_YO: PRETUNE_DAC";DIAG:LATCH:VAL 1234;'
    ]


def test_write_records_source():
    transport = DryRunTransport()
    Latch(transport).write("ALC REF DAC", 0)
    entry = list(transport.trace)[0]
    assert entry.source == Latch.WRITE_SOURCE
    assert entry.direction.value == "write"


def test_write_rejects_unknown_before_sending():
    transport = DryRunTransport()
    with pytest.raises(UnknownLatch):
        Latch(transport).write("Not A Latch", 1)
    assert len(transport.trace) == 0


def test_read_emits_select_then_query():
    transport = DryRunTransport({"DIAG:LATCH:VAL?": "2047"})
    value = Latch(transport).read("MG_YO: FM_ATTEN")
    assert value == 2047
    assert transport.trace.texts() == [
        'DIAG:LATCH:SEL "MG_YO: FM_ATTEN"',
        "DIAG:LATCH:VAL?",
    ]


def test_read_parses_float_formatted_integer():
    transport = DryRunTransport({"DIAG:LATCH:VAL?": "2047.0"})
    assert Latch(transport).read("ALC REF DAC") == 2047


def test_read_rejects_non_numeric():
    transport = DryRunTransport({"DIAG:LATCH:VAL?": "ERROR"})
    with pytest.raises(ValueError, match="non-numeric"):
        Latch(transport).read("ALC REF DAC")


def test_read_rejects_unknown_before_sending():
    transport = DryRunTransport()
    with pytest.raises(UnknownLatch):
        Latch(transport).read("Not A Latch")
    assert len(transport.trace) == 0


def test_write_negative_value():
    transport = DryRunTransport()
    Latch(transport).write("MG_YO: FM_ATTEN", -5)
    assert transport.trace.texts() == [
        'DIAG:LATCH:SEL "MG_YO: FM_ATTEN";DIAG:LATCH:VAL -5;'
    ]
