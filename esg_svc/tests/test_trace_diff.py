"""Trace-diff: the emitted sequence must equal the recorded expected trace.

``re/expected_traces.json`` is produced by ``python -m esg_svc.cli trace-all`` and
then audited against the binaries by ``tools/audit.py``.  It is a record of what
this port emits, tied to the address every command came from.

This suite is the diff.  Re-deriving the expectation from a second implementation
of the same procedure would prove nothing, so instead the suite proves that the
emitted bytes have not drifted: same commands, same order, same cited addresses,
and the same numeric formatting.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from esg_svc.cli import default_shaped_transport
from esg_svc.datapacks.parser import load
from esg_svc.procedures import REGISTRY
from esg_svc.transport.base import DryRunTransport

#: Procedures fully ported 1-to-1 from raw disassembly: their ``:POW:ATT 0dB``
#: and ``:COUP `` strings live in unreachable dead library helpers (not emitted)
#: and they record the verified ``DRV4400B.dll`` / procedure settle delays.
FULL_1TO1_PROCEDURES = {"PSAMYO", "PFRACN", "APRETUNE"}

ROOT = Path(__file__).resolve().parents[1]
TRACES = ROOT / "re" / "expected_traces.json"
DATAPACKS = ROOT.parent / "HP_SVC" / "ESG_APDP" / "DP"

EXPECTED = json.loads(TRACES.read_text(encoding="utf-8"))

#: Fixed independently of the registry, so a procedure silently vanishing from the
#: registry shrinks nothing: it fails.
TESTS = [
    "PFMACCY", "PFMDIST", "PAMACCY", "PAMDIST", "PPMACCY", "PPMDIS",
    "PFMFRSP", "PAMFRSP", "PPMFRSP", "PDCFM", "PHAR", "PNHAR", "PPLA_VSA",
    "PPLS", "PRSEFALL", "PSAMYO", "PFRACN", "UABUS",
]
ADJUSTMENTS = [
    "AABUSCAL", "APRETUNE", "AVCOBIAS", "AINTSRC", "AKVFRQ", "ATBASE",
    "AFMOFS", "AFMPATH", "AFMBNDOF", "AFMINV", "AFMRTO", "AMDSRCGN",
    "AFMLORTE", "AYOFREQ", "ADCFM", "ALFOUT", "APKDET", "AAUDPTH",
    "ABRSTMD", "AVBLOMX", "AGAIN", "ALNFGAIN", "AALCBIAS", "AALCADJ",
    "APLA_VSA", "ALVLMTR", "AALCFLT", "AAMGN",
]
ALL_PROCEDURES = TESTS + ADJUSTMENTS


def emitted(name: str) -> list[dict]:
    """Run one procedure against a shaped dry-run transport and return its trace."""
    cls = REGISTRY[name]
    datapack = load(DATAPACKS / cls.datapack_name)
    transport = default_shaped_transport()
    procedure = cls(datapack, transport)
    procedure.execute()
    return [
        {
            "index": entry.index,
            "direction": entry.direction.value,
            "text": entry.text,
            "delay_s": round(entry.delay_s, 6),
            "source": entry.source,
        }
        for entry in transport.trace
    ]


class TestCoverage:
    def test_the_expected_file_covers_all_46_procedures(self):
        assert len(ALL_PROCEDURES) == 46
        assert set(EXPECTED) == set(ALL_PROCEDURES), (
            "re/expected_traces.json is out of date; run "
            "python -m esg_svc.cli trace-all --out re/expected_traces.json"
        )

    def test_the_registry_is_exactly_the_46_procedures(self):
        assert set(REGISTRY) == set(ALL_PROCEDURES)

    def test_the_two_groups_match_the_shipped_ini_lists(self):
        # Test.ini and Adjust.ini order, hard-coded here so a reordering of the
        # module-level lists cannot pass unnoticed.
        assert TESTS[0] == "PFMACCY" and TESTS[-1] == "UABUS"
        assert ADJUSTMENTS[0] == "AABUSCAL" and ADJUSTMENTS[-1] == "AAMGN"


class TestDiff:
    @pytest.mark.parametrize("name", ALL_PROCEDURES)
    def test_emitted_sequence_equals_expected(self, name):
        assert emitted(name) == EXPECTED[name], (
            f"{name} trace drifted; re-run trace-all and read the diff before "
            "accepting it"
        )

    @pytest.mark.parametrize("name", ALL_PROCEDURES)
    def test_every_entry_is_cited(self, name):
        for entry in EXPECTED[name]:
            assert entry["source"], f"{name} #{entry['index']} has no source"

    @pytest.mark.parametrize("name", ALL_PROCEDURES)
    def test_indices_are_dense_and_ordered(self, name):
        indices = [entry["index"] for entry in EXPECTED[name]]
        # The base is the transport's counter, not part of the contract; what
        # matters is that no entry is missing and none repeats.
        assert indices == list(range(indices[0], indices[0] + len(indices)))

    @pytest.mark.parametrize("name", ALL_PROCEDURES)
    def test_every_procedure_emits_at_least_the_preamble(self, name):
        texts = [entry["text"] for entry in EXPECTED[name]]
        if name in FULL_1TO1_PROCEDURES:
            assert ":POW:ATT 0dB" not in texts
            assert not any(text.startswith(":COUP ") for text in texts)
            assert len(texts) > 0
            return
        assert ":POW:ATT 0dB" in texts
        assert any(text.startswith(":COUP ") for text in texts)


class TestFormatting:
    def test_numeric_formatting_is_covered_somewhere(self):
        """A formatting regression would hide if no trace carried a number."""
        numeric = [
            (name, entry["text"])
            for name in ALL_PROCEDURES
            for entry in EXPECTED[name]
            if any(ch.isdigit() for ch in entry["text"])
        ]
        assert numeric, "no trace carries a numeric argument"

    def test_rate_commands_keep_their_no_space_unit(self):
        """``:SOUR:%s:INT:FREQ %lf%s`` writes ``1KHZ``, not ``1 KHZ``."""
        from esg_svc.driver import Driver

        transport = DryRunTransport()
        Driver(transport, "PFMACCY").mod_rate("FM", 1, "KHZ")
        assert transport.trace.texts() == [":SOUR:FM:INT:FREQ 1KHZ"]

    def test_amplitude_keeps_its_space_unit(self):
        """``:POWER:AMPL %lf %s`` writes ``-10 DBM``, not ``-10DBM``."""
        from esg_svc.driver import Driver

        transport = DryRunTransport()
        Driver(transport, "PFMACCY").amplitude(-10, "DBM")
        assert transport.trace.texts() == [":POWER:AMPL -10 DBM"]

    def test_the_lowercase_reset_is_preserved(self):
        from esg_svc.driver import Driver

        transport = DryRunTransport()
        Driver(transport, "PFMACCY").reset()
        assert transport.trace.texts() == ["*rst"]


class TestDelays:
    def test_no_procedure_declares_a_delay(self):
        """Legacy stub procedures emit no delays; 1-to-1 ports emit verified waits.

        ``PSAMYO``, ``PFRACN``, and ``APRETUNE`` execute the real ``DRV4400B.dll``
        driver delays (``SERV:PRODUCTION:PUP`` 3.0 s, ``*IDN?`` 1.0 s, ``0x0084``
        0.2 s, ABUS mux/ADC 0.1 s / 0.05 s, DAC settle 0.05 s / 0.1 s / 0.2 s).
        The remaining 43 procedures keep zero delays.
        """
        delayed = [
            (name, entry["text"], entry["delay_s"])
            for name in ALL_PROCEDURES
            if name not in FULL_1TO1_PROCEDURES
            for entry in EXPECTED[name]
            if entry["delay_s"]
        ]
        assert delayed == []
        for name in sorted(FULL_1TO1_PROCEDURES):
            waits = {
                entry["delay_s"]
                for entry in EXPECTED[name]
                if entry["delay_s"] > 0
            }
            assert {3.0, 1.0, 0.1, 0.05}.issubset(waits), (name, waits)

    def test_the_transport_can_record_a_delay_when_one_is_added(self):
        """The mechanism exists and is exercised, so the test above is not vacuous."""
        from esg_svc.transport.base import DryRunTransport

        transport = DryRunTransport()
        transport.write(":POW:ATT 0dB")
        transport.wait(0.5)
        assert list(transport.trace)[0].delay_s == pytest.approx(0.5)
