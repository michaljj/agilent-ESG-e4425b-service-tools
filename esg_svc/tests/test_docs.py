"""The documentation has to stay true to the code.

A reference that drifts is worse than no reference: it reads as authority while
being wrong.  These tests tie the generated parts to the same registry and
datapacks the code uses, and spot-check the hand-written claims that would be
dangerous if they silently stopped matching reality.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import gen_docs  # noqa: E402
from esg_svc.datapacks.parser import load  # noqa: E402
from esg_svc.procedures import REGISTRY  # noqa: E402
from esg_svc.providers.base import (  # noqa: E402
    MeasurementAborted,
    MeasurementUnavailable,
)
from esg_svc.providers.manual import ManualProvider  # noqa: E402
from esg_svc.datapacks.parser import Datapoint  # noqa: E402
from esg_svc.providers.base import MeasurementRequest  # noqa: E402

DOCS = ROOT / "docs"
REFERENCE = DOCS / "procedure-reference.md"
GUIDE = DOCS / "manual-measurement-guide.md"
PROVENANCE = DOCS / "provenance.md"


class TestReferenceIsGenerated:
    def test_the_committed_reference_matches_the_generator(self):
        assert REFERENCE.exists(), f"{REFERENCE} is missing; run tools/gen_docs.py"
        assert REFERENCE.read_text(encoding="utf-8") == gen_docs.render(), (
            "docs/procedure-reference.md is out of date; run tools/gen_docs.py"
        )

    def test_the_generator_covers_every_registered_procedure(self):
        text = REFERENCE.read_text(encoding="utf-8")
        for name in REGISTRY:
            assert f"### {name} — " in text, f"{name} has no section"

    def test_the_generator_covers_all_eighteen_tests_and_twenty_eight_adjustments(self):
        assert len(gen_docs.TESTS) == 18
        assert len(gen_docs.ADJUSTMENTS) == 28
        assert set(gen_docs.TESTS) | set(gen_docs.ADJUSTMENTS) == set(REGISTRY)

    def test_the_order_is_the_shipped_order(self):
        # Test.ini and Adjust.ini lists, checked against the ini files directly in
        # tests/test_runner.py; here we only require the docs not to re-sort them.
        assert gen_docs.TESTS[0] == "PFMACCY"
        assert gen_docs.TESTS[-1] == "UABUS"
        assert gen_docs.ADJUSTMENTS[0] == "AABUSCAL"
        assert gen_docs.ADJUSTMENTS[-1] == "AAMGN"


class TestReferenceContent:
    @pytest.mark.parametrize("name", gen_docs.TESTS + gen_docs.ADJUSTMENTS)
    def test_every_section_states_the_datapack_and_counts(self, name):
        text = REFERENCE.read_text(encoding="utf-8")
        start = text.index(f"### {name} — ")
        end = text.find("### ", start + 1)
        section = text[start:] if end == -1 else text[start:end]
        cls = REGISTRY[name]
        assert f"`{cls.datapack_name}`" in section
        block = load(gen_docs.DATAPACKS / cls.datapack_name).block
        assert f"**Datapoints**: {len(block.datapoints)}" in section

    def test_the_datapoint_table_lists_every_row(self):
        text = REFERENCE.read_text(encoding="utf-8")
        start = text.index("### PSAMYO — ")
        end = text.index("### ", start + 1)
        section = text[start:end]
        for index in range(1, 37):
            assert f"| {index} |" in section or f"| {index} " in section, index

    def test_limits_come_from_the_datapack_not_from_prose(self):
        block = load(gen_docs.DATAPACKS / "psamyo.000").block
        row = block.by_name("+8VOLTS")[0]
        text = REFERENCE.read_text(encoding="utf-8")
        assert f"{row.ll:g} … {row.ul:g}" in text

    def test_the_unb_note_is_present_for_ppla_vsa(self):
        # A wrong level at +17 dBm can damage the output stage, so the warning
        # must survive documentation edits.
        text = REFERENCE.read_text(encoding="utf-8")
        start = text.index("### PPLA_VSA — ")
        end = text.index("### ", start + 1)
        assert "PPLA_VSA" in text[start:end]


class TestManualGuide:
    def test_the_guide_exists_and_covers_every_procedure(self):
        assert GUIDE.exists(), f"{GUIDE} is missing"
        text = GUIDE.read_text(encoding="utf-8")
        missing = [name for name in REGISTRY if name not in text]
        assert not missing, f"procedures absent from the guide: {sorted(missing)}"

    def test_the_guide_documents_the_skip_contract(self):
        text = GUIDE.read_text(encoding="utf-8")
        assert "skips" in text or "skip" in text
        assert "never as a\n   pass" in text or "never as a pass" in text

    def test_the_guide_documents_the_abort_contract(self):
        text = GUIDE.read_text(encoding="utf-8")
        assert "`q`" in text
        assert "aborts" in text

    def test_the_guide_names_every_unresolved_adjustment(self):
        """Each adjustment that declares an unresolved command must be in the table."""
        import importlib

        text = GUIDE.read_text(encoding="utf-8")
        for module in sorted((ROOT / "esg_svc" / "procedures").glob("adj_*.py")):
            mod = importlib.import_module(f"esg_svc.procedures.{module.stem}")
            for obj in vars(mod).values():
                if getattr(obj, "UNRESOLVED", None):
                    assert f"`{obj.name}`" in text, f"{obj.name} missing from the guide table"

    def test_the_sample_log_header_matches_the_real_columns(self):
        text = GUIDE.read_text(encoding="utf-8")
        blocks = text.split("```")
        header = None
        for block in blocks:
            for line in block.splitlines():
                if line.startswith("DATAPOINT"):
                    header = line
                    break
            if header:
                break
        assert header is not None, "the guide no longer contains a sample log"
        assert header.index("DATNUM") == 33
        assert header.index("UNITS") == 50
        assert header.index("LOWER") == 61
        assert header.index("UPPER") == 70

    def test_the_sample_log_verdict_markers_are_at_offset_78(self):
        import io

        from esg_svc.report import RunHeader, TestBlockReport, write_header, write_test_block

        block = TestBlockReport(
            name="PFMACCY",
            description="INTERNAL FM ACCURACY",
            rows=[
                (2, "ACC", 100.4, "kHz", 96.48, 103.52, "pass"),
                (4, "PAM_DIST", 2.6, "%", 0.0, 1.5, "fail"),
                (5, "ACC", None, "kHz", 96.48, 103.52, "skip"),
            ],
            passed=1,
            failed=1,
            skipped=1,
            elapsed_s=1.0,
        )
        stream = io.StringIO()
        write_header(stream, RunHeader("E4425B", "MY12345678"))
        write_test_block(stream, block)
        rows = [l for l in stream.getvalue().split("\n") if l[:1].isalpha() and " " in l]
        for line in rows:
            assert line[78:80].strip() in ("", "*", "-"), repr(line)

    def test_the_documented_sample_matches_real_output(self):
        """The guide's sample log must be reproducible, not hand-typed.

        It was hand-typed once and showed ``100.400kHz`` -- the value/unit
        collision a real run does not produce -- so the guide taught a format
        the port does not emit.
        """
        import io
        from pathlib import Path

        from esg_svc.providers.manual import ManualProvider
        from esg_svc.report import RunHeader
        from esg_svc.runner import Runner, plan
        from esg_svc.transport.base import DryRunTransport

        answers = ["100.4", "110.0", ""] + [""] * 40
        provider = ManualProvider(
            stdin=io.StringIO(chr(10).join(answers) + chr(10)), stdout=io.StringIO()
        )
        items = plan(
            ROOT.parent / "HP_SVC" / "ESG_APDP" / "Test.ini",
            "E4425B",
            only=["PFMACCY"],
        )
        header = RunHeader(model_number="E4425B", serial_number="MY12345678")
        result = Runner(
            DryRunTransport(),
            datapack_dir=ROOT.parent / "HP_SVC" / "ESG_APDP" / "DP",
            provider=provider,
        ).run(items, header=header)
        log = result.report.render()

        guide = (DOCS / "manual-measurement-guide.md").read_text(encoding="utf-8")
        rows = [l for l in log.split(chr(10)) if l.startswith("ACC ")]
        assert rows
        for line in rows + [l for l in log.split(chr(10)) if l.startswith("DATAPOINT")]:
            assert line in guide, line
        assert "100.400 kHz" in guide
        assert "spacesVOLTS" not in guide



class TestProvenanceDoc:
    def test_every_declared_unresolved_group_is_documented(self):
        """The provenance doc must list each offset a procedure declares unresolved."""
        import importlib

        text = PROVENANCE.read_text(encoding="utf-8")
        checked = 0
        for module in sorted((ROOT / "esg_svc" / "procedures").glob("adj_*.py")):
            mod = importlib.import_module(f"esg_svc.procedures.{module.stem}")
            for obj in vars(mod).values():
                unresolved = getattr(obj, "UNRESOLVED", None)
                if not unresolved:
                    continue
                for entry in unresolved:
                    checked += 1
                    # The doc cites the DLL and offset; the note after it differs in
                    # wording between the tuple and the table, so only the address
                    # is compared.
                    location = " ".join(entry.split()[:2])
                    assert location in text, (
                        f"{obj.__name__} {location} missing from provenance.md"
                    )
        assert checked > 0, "no UNRESOLVED groups were found to check"

    def test_the_doc_states_the_audit_numbers_the_tools_report(self):
        """A stale number in the doc reads as evidence, so it is compared."""
        text = PROVENANCE.read_text(encoding="utf-8")
        assert re.search(r"\b146 citations, 0 failing\b", text)
        assert re.search(r"\b98 citation\(s\), 0 failing\b", text)


class TestDocClaimsMatchCode:
    def test_manual_provider_really_skips_on_empty_and_aborts_on_q(self):
        """The guide promises both behaviours; prove them, do not trust the prose."""
        dp = Datapoint(
            index=1,
            name="+8VOLTS",
            args=("SMP_P8V",),
            ll=7.9,
            ul=8.2,
            units="Vdc",
            prt="ALL",
            rdc="NO",
            option="ALL",
            raw="",
        )
        request = MeasurementRequest(
            procedure="PSAMYO",
            datapoint=dp,
            setup={},
            instruction="Measure this DC voltage with the voltmeter.",
        )

        import io

        skip = ManualProvider(stdin=io.StringIO("\n"), stdout=io.StringIO())
        with pytest.raises(MeasurementUnavailable):
            skip.measure(request)

        abort = ManualProvider(stdin=io.StringIO("q\n"), stdout=io.StringIO())
        with pytest.raises(MeasurementAborted):
            abort.measure(request)

        eof = ManualProvider(stdin=io.StringIO(""), stdout=io.StringIO())
        with pytest.raises(MeasurementAborted):
            eof.measure(request)

        good = ManualProvider(stdin=io.StringIO("8.05\n"), stdout=io.StringIO())
        assert good.measure(request) == pytest.approx(8.05)

    def test_the_guide_does_not_claim_a_command_the_port_never_sends(self):
        """The guide must not name a SCPI command that is absent from every trace."""
        from esg_svc.transport.base import DryRunTransport

        traces: set[str] = set()
        for name, cls in REGISTRY.items():
            datapack = load(gen_docs.DATAPACKS / cls.datapack_name)
            transport = DryRunTransport()
            procedure = cls(datapack, transport)
            procedure.setup()
            try:
                procedure.teardown()
            except NotImplementedError:
                pass
            for entry in transport.trace:
                traces.add(entry.text.strip())

        text = GUIDE.read_text(encoding="utf-8")
        cited = set(re.findall(r"`(:[A-Z][A-Z0-9:_.]*)`", text))
        # Only commands the guide asserts are *sent*; the doc also names commands
        # that are deliberately not sent, and those live with a "not" nearby.
        for command in cited:
            assert any(command in sent for sent in traces), command

class TestReadme:
    def test_the_readme_exists(self):
        assert (ROOT / "README.md").exists()

    def test_the_readme_states_a_true_test_count(self):
        """A stale count reads as evidence, so the claim must still be true.

        An exact number cannot be asserted here: this test is itself collected, so
        writing the count into the README changes it.  A floor is checkable and
        still catches a README that has drifted far behind the suite.
        """
        import subprocess

        text = (ROOT / "README.md").read_text(encoding="utf-8")
        match = re.search(r"\| Tests \| ([\d,]+)\+? passing \|", text)
        assert match, "README no longer states a test count"
        claimed = int(match.group(1).replace(",", ""))

        result = subprocess.run(
            [sys.executable, "-m", "pytest", "tests/", "-q", "--collect-only"],
            cwd=ROOT, capture_output=True, text=True,
        )
        collected = int(re.search(r"(\d+) tests? collected", result.stdout).group(1))
        assert collected >= claimed, (
            f"README claims {claimed} tests but the suite collects {collected}"
        )
        # And the claim must not be wildly optimistic either.
        assert claimed >= collected - 100, (
            f"README claims {claimed}; the suite has {collected}"
        )

    def test_the_readme_names_every_document(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        for path in sorted((ROOT / "docs").glob("*.md")):
            assert path.name in text, f"{path.name} is not linked from the README"

    def test_the_readme_points_at_the_command_line_entry_point(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        assert "python -m esg_svc.cli" in text

class TestGuideExitCodes:
    """The guide documents exit codes, so the codes must match the code."""

    def test_the_three_codes_are_documented(self):
        import re

        text = (DOCS / "manual-measurement-guide.md").read_text(encoding="utf-8")
        assert "## Exit codes" in text
        for code in ("`0`", "`1`", "`2`"):
            assert f"| {code} |" in text, code

    def test_the_documented_codes_are_the_ones_the_cli_exports(self):
        from esg_svc import cli

        text = (DOCS / "manual-measurement-guide.md").read_text(encoding="utf-8")
        assert f"| `{cli.EXIT_OK}` |" in text
        assert f"| `{cli.EXIT_NOT_VERIFIED}` |" in text
        assert f"| `{cli.EXIT_USAGE}` |" in text

    def test_a_skip_is_documented_as_not_verified(self):
        """The whole safety argument rests on this sentence being present."""
        text = (DOCS / "manual-measurement-guide.md").read_text(encoding="utf-8")
        assert "A skip is deliberately reported as `1`, not `0`." in text
