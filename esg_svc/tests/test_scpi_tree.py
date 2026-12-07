"""Every command the port emits must be a command the instrument has.

Two independent sources are checked, because neither is complete on its own:

* ``re/scpi_commands.txt`` -- a 476-node dump of the instrument's own
  SCPI tree, taken from the firmware by the earlier investigation.  It is the
  only statement of what the *instrument* accepts, but it is a partial dump.
* the string table of ``drv4400B.dll`` -- the formats the Agilent driver itself
  sends, which is the only statement of what the *original software* did.  It
  carries nodes the tree omits, e.g. ``:STAT:QUES:FREQ:%s``.

A command that appears in neither is a real defect: it would be a command the
port invented.
"""

from __future__ import annotations

import pytest

from tools import scpi_tree


class TestTreeParsing:
    def test_optional_groups_expand_across_colons(self):
        """``DIAGnostic[:CPU]:BLOCk`` writes ``[`` before the colon and ``]`` after.

        Stripping brackets per word turns that into ``DIAGnostic[`` and ``CPU]``
        and silently loses the group, which once made every ``DIAG:BLOC`` command
        look unsupported.
        """
        paths = scpi_tree.expand("DIAGnostic[:CPU]:BLOCk:ABUS")
        assert ("DIAGnostic", "CPU", "BLOCk", "ABUS") in paths
        assert ("DIAGnostic", "BLOCk", "ABUS") in paths

    def test_a_bracket_prefixed_root_also_expands(self):
        paths = scpi_tree.expand("[:SOURce]:POWer[:LEVel]:ATTenuation")
        assert ("SOURce", "POWer", "LEVel", "ATTenuation") in paths
        assert ("POWer", "ATTenuation") in paths

    def test_bracket_prefixed_lines_are_parsed(self):
        """``[:SOURce]:...`` has no leading colon; requiring one dropped 260 nodes."""
        nodes = scpi_tree.load_tree()
        assert len(nodes) > 400
        assert scpi_tree.resolve(("POW", "ATT"), nodes) is not None


class TestSpelling:
    def test_short_form_is_the_upper_case_letters(self):
        assert scpi_tree.short_form("FREQuency") == "FREQ"
        assert scpi_tree.short_form("STATe") == "STAT"
        assert scpi_tree.short_form("BLOCk") == "BLOC"

    def test_a_node_accepts_both_spellings(self):
        nodes = scpi_tree.load_tree()
        assert scpi_tree.resolve(("FM", "STATE"), nodes) is not None
        assert scpi_tree.resolve(("SOUR", "FM", "STAT"), nodes) is not None

    def test_a_recorded_deviation_only_matches_its_own_node(self):
        """``ATTEN`` is not a legal SCPI abbreviation of ``ATTenuation``.

        AALCBIAS.DLL and AALCFLT.DLL both send it and a real E4425B accepts it, so
        it is recorded rather than "fixed" -- but the exception must not let
        ``ATTEN`` stand in for an unrelated mnemonic that merely starts similarly.
        """
        assert scpi_tree._word_matches("ATTEN", "ATTenuation")
        assert scpi_tree._word_matches("ATT", "ATTenuation")
        # An unrelated mnemonic that does not start with the deviation spelling.
        assert not scpi_tree._word_matches("ATTEN", "ATTitude")
        assert not scpi_tree._word_matches("ATTEN", "FREQuency")


class TestEveryEmittedCommandResolves:
    def test_nothing_fails(self):
        rows, failing = scpi_tree.check()
        assert failing == 0, [r for r in rows if r[2] in (
            "UNKNOWN", "NOT-QUERYABLE", "NOT-WRITABLE"
        )]

    def test_every_emitted_command_was_checked(self):
        rows, _ = scpi_tree.check()
        assert len(rows) == 137

    def test_nquery_and_qonly_flag_semantics(self):
        write_only = scpi_tree.Node(("SERVice", "PUP"), "nquery")
        assert write_only.writable and not write_only.readable
        query_only = scpi_tree.Node(("DIAGnostic", "IF?"), "qonly")
        assert query_only.readable and not query_only.writable
        both = scpi_tree.Node(("SERVice", "CALibrate"), None)
        assert both.writable and both.readable

    def test_the_unlock_query_is_proved_by_the_driver_format(self):
        """``:STAT:QUES:FREQ:EVENT?`` is not in the tree but is in the driver.

        The firmware tree lists no ``:STATus`` nodes at all, so the tree cannot
        prove it; ``drv4400B.dll`` emits ``:STAT:QUES:FREQ:%s`` and the DLLs also
        call ``MSG_STAT_QUERY_QEVENT``, which is what makes the query real.
        """
        rows, _ = scpi_tree.check()
        row = next(r for r in rows if r[0] == "STAT:QUES:FREQ:EVENT?")
        assert row[2] == "DRIVER"

    def test_the_coupling_prefix_is_reported_as_a_prefix(self):
        rows, _ = scpi_tree.check()
        row = next(r for r in rows if r[0].startswith(":COUP"))
        assert row[2] == "PREFIX"
        assert "1028:4175" in row[3]

    def test_no_command_is_reported_as_invented(self):
        rows, _ = scpi_tree.check()
        verdicts = {r[2] for r in rows}
        assert "UNKNOWN" not in verdicts


class TestCouplingTokens:
    def test_only_the_three_flatness_tests_have_a_coupling_column(self):
        from pathlib import Path

        from esg_svc.datapacks.parser import load
        from esg_svc.procedures import REGISTRY, TESTS

        dp = Path(__file__).resolve().parents[2] / "HP_SVC" / "ESG_APDP" / "DP"
        with_coupling = {
            name
            for name in TESTS
            if "COUP" in {c.key for c in load(dp / REGISTRY[name].datapack_name).block.columns}
        }
        assert with_coupling == {"PFMFRSP", "PAMFRSP", "PPMFRSP"}

    @pytest.mark.parametrize(
        ("datapack", "expected"),
        [
            ("pfmfrsp.000", {"0", "AC", "DC", "NA"}),
            ("pamfrsp.014", {"0", "AC"}),
            ("ppmfrsp.000", {"0", "AC", "DC"}),
        ],
    )
    def test_the_tokens_are_exactly_what_the_datapack_lists(self, datapack, expected):
        from pathlib import Path

        from esg_svc.datapacks.parser import load

        block = load(Path(__file__).resolve().parents[2] / "HP_SVC" / "ESG_APDP" / "DP" / datapack).block
        tokens = {str(dp.arg(block.columns, "COUP")) for dp in block.datapoints}
        assert tokens == expected
