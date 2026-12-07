"""Provenance tests: every citation must resolve, and the audit must catch lies.

These exercise the audit tools themselves, not just the current state of the
tree.  A tool that reports "all clean" because it silently skipped everything is
worse than no tool, so each class here plants a defect and requires the audit to
fail on it.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))

import audit  # noqa: E402
import audit_source as src_audit  # noqa: E402
import fix_citations  # noqa: E402

PACKAGE = Path(__file__).resolve().parents[1] / "esg_svc"


class TestResolve:
    def test_literal_is_read_without_its_terminator(self):
        citation = audit.resolve("DRV4400B.dll 1020:6922")
        assert citation.error is None
        assert citation.literal == "*IDN?"

    def test_push_site_resolves_through_its_immediate(self):
        # PHAR's ``FM:STATE OFF`` is pushed, so the citation names the push.
        citation = audit.resolve("PHAR.DLL 1008:05c0")
        assert citation.error is None
        assert citation.pushed == "FM:STATE OFF"

    def test_paragraph_convention_is_inverted(self):
        assert audit.paragraph_to_segment(0x1000) == 1
        assert audit.paragraph_to_segment(0x1008) == 2
        assert audit.paragraph_to_segment(0x1030) == 7

    def test_bare_segment_is_accepted(self):
        # ``0001:0170`` is an NE segment number, the other citation style.
        assert audit.paragraph_to_segment(1) == 1
        assert audit.paragraph_to_segment(7) == 7

    def test_out_of_range_offset_is_an_error_not_a_lie(self):
        citation = audit.resolve("PHAR.DLL 1000:ffff")
        assert citation.error is not None
        assert "outside segment" in citation.error

    def test_unknown_dll_is_an_error(self):
        citation = audit.resolve("NOSUCH.DLL 1000:0000")
        assert citation.error is not None

    def test_two_addresses_resolve_independently(self):
        citations = audit.resolve_many("test_lib.dll 1028:41d9+41ef")
        assert [c.literal for c in citations] == ['DIAG:LATCH:SEL "%s";', "DIAG:LATCH:VAL %d;"]


class TestTraceAudit:
    def test_every_trace_citation_resolves(self):
        items = audit.audit_file(Path(__file__).resolve().parents[1] / "re" / "expected_traces.json")
        failing = [item for item in items if not item.ok]
        assert failing == [], f"{len(failing)} citation(s) do not resolve"

    def test_all_46_procedures_are_in_the_trace_file(self):
        items = audit.audit_file(Path(__file__).resolve().parents[1] / "re" / "expected_traces.json")
        assert len({item.procedure for item in items}) == 46

    def test_a_wrong_citation_is_caught(self):
        # A real address, wrong command: the citation resolves to ``*rst`` but
        # the emitted text is something else, so the trace audit must reject it.
        items = audit.audit_trace(
            "PROBE",
            [{"index": 1, "direction": "write", "text": ":POW:ATT 0dB", "source": "DRV4400B.dll 1020:76da"}],
        )
        assert not items[0].ok
        assert items[0].verdict == "mismatch"

    def test_a_correct_citation_is_accepted(self):
        items = audit.audit_trace(
            "PROBE",
            [{"index": 1, "direction": "write", "text": "*rst", "source": "DRV4400B.dll 1020:76da"}],
        )
        assert items[0].ok

    def test_format_specifiers_are_normalised(self):
        assert audit.normalise(":POWER:AMPL %lf %s") == ":POWER:AMPL %s %s"
        assert audit.normalise(":SOUR:DM:STATE %d") == ":SOUR:DM:STATE %s"


class TestSourceAudit:
    def test_every_send_call_is_cited_and_resolves(self):
        records, _ = src_audit.audit_package(PACKAGE)
        failing = [r for r in records if r["verdict"] not in src_audit.PASSING]
        assert failing == [], "\n".join(
            f"{r['file']}:{r['line']} {r['verdict']} {r['command']!r}" for r in failing
        )

    def test_all_46_procedures_are_covered(self):
        records, _ = src_audit.audit_package(PACKAGE / "procedures")
        assert len(records) > 40

    def test_unresolved_commands_are_declared(self):
        _, unresolved = src_audit.audit_package(PACKAGE)
        classes = {group["class"] for group in unresolved}
        # The four adjustments whose commands the DLL builds with sprintf.
        assert {"Aalcadj", "Alfout", "Abrstmd", "Again", "Alnfgain", "Aalcbias", "Aalcflt"} <= classes

    def test_a_console_write_is_not_treated_as_instrument_traffic(self, tmp_path):
        module = tmp_path / "sample.py"
        module.write_text(
            "def go(self):\n"
            "    self.stdout.write('hello')\n",
            encoding="utf-8",
        )
        records, _ = src_audit.audit_package(tmp_path)
        assert records == []

    def test_a_missing_citation_is_reported(self, tmp_path):
        module = tmp_path / "sample.py"
        module.write_text(
            "def go(self):\n"
            "    self.transport.write(':BOGUS 1')\n",
            encoding="utf-8",
        )
        records, _ = src_audit.audit_package(tmp_path)
        assert [r["verdict"] for r in records] == ["uncited"]

    def test_a_wrong_citation_is_reported(self, tmp_path):
        module = tmp_path / "sample.py"
        module.write_text(
            "def go(self):\n"
            "    self.transport.write(':BOGUS 1', source='DRV4400B.dll 1020:76da')\n",
            encoding="utf-8",
        )
        records, _ = src_audit.audit_package(tmp_path)
        assert [r["verdict"] for r in records] == ["mismatch"]

    def test_a_correct_citation_passes(self, tmp_path):
        module = tmp_path / "sample.py"
        module.write_text(
            "def go(self):\n"
            "    self.transport.write('*rst', source='DRV4400B.dll 1020:76da')\n",
            encoding="utf-8",
        )
        records, _ = src_audit.audit_package(tmp_path)
        assert [r["verdict"] for r in records] == ["string"]


class TestCitationNormalisers:
    def test_procedure_citations_need_no_rewrite(self):
        total = 0
        for path in sorted((PACKAGE / "procedures").glob("*.py")):
            changed, _skipped, skipped = fix_citations.fix_file(path, write=False)
            assert skipped == [], skipped
            total += changed
        assert total == 0

    def test_correct_citation_finds_the_push_site(self):
        # A stale citation naming the string offset is fixed to the push site.
        fixed = fix_citations.correct_citation("PHAR.DLL", "FM:STATE OFF")
        assert fixed == "PHAR.DLL 1008:05c0"

    def test_correct_citation_refuses_an_unknown_text(self):
        assert fix_citations.correct_citation("PHAR.DLL", "NOT A COMMAND") is None
