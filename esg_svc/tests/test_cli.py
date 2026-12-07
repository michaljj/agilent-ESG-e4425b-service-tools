"""The CLI is the interface an operator actually types, so its contract is tested.

The exit codes matter to anything that drives the runner from a script: a shell
checking ``$?`` must be able to tell "everything verified" from "not verified".
The subtle part is that a run with *skipped* datapoints is not verified either --
a skip means the instrument's behaviour was never checked, and a script that
treated that as success would report a passing calibration it never performed.
"""

from __future__ import annotations

import io
import subprocess
import sys
from pathlib import Path

import pytest

from esg_svc import cli
from esg_svc.cli import EXIT_NOT_VERIFIED, EXIT_OK, EXIT_USAGE

ROOT = Path(__file__).resolve().parents[1]
DP = ROOT.parent / "HP_SVC" / "ESG_APDP" / "DP"
APDP = ROOT.parent / "HP_SVC" / "ESG_APDP"


def run_cli(*args: str, stdin: str = "", monkeypatch=None) -> tuple[int, str, str]:
    """Invoke ``cli.main`` in-process and capture what it printed."""
    out, err = io.StringIO(), io.StringIO()
    if monkeypatch is not None:
        monkeypatch.setattr(sys, "stdout", out)
        monkeypatch.setattr(sys, "stderr", err)
        if stdin:
            monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
    code = cli.main(list(args))
    return code, out.getvalue(), err.getvalue()


class TestExitCodes:
    def test_the_constants_are_distinct(self):
        assert len({EXIT_OK, EXIT_NOT_VERIFIED, EXIT_USAGE}) == 3

    def test_an_unknown_procedure_is_a_usage_error(self, monkeypatch):
        code, _out, err = run_cli(
            "trace", "NOT_A_PROCEDURE", "--datapacks", str(DP), monkeypatch=monkeypatch
        )
        assert code == EXIT_USAGE
        assert "no procedure named" in err

    def test_an_unknown_selection_is_a_usage_error(self, monkeypatch):
        code, _out, err = run_cli(
            "run",
            "tests",
            "--only",
            "NOT_A_TEST",
            "--datapacks",
            str(DP),
            "--no-manual",
            monkeypatch=monkeypatch,
        )
        assert code == EXIT_USAGE
        assert "nothing selected" in err

    def test_a_run_that_skipped_everything_is_not_verified(self, monkeypatch):
        """UABUS has no measurements, so it passes; PHAR skips all 34 and must not."""
        code, out, _err = run_cli(
            "run",
            "tests",
            "--only",
            "PHAR",
            "--datapacks",
            str(DP),
            "--no-manual",
            monkeypatch=monkeypatch,
        )
        assert code == EXIT_NOT_VERIFIED
        assert "ABORTED (INCOMPLETE)." in out

    def test_a_setup_only_procedure_returns_success(self, monkeypatch):
        """UABUS measures nothing and skips nothing, so there is nothing unverified."""
        code, out, _err = run_cli(
            "run",
            "tests",
            "--only",
            "UABUS",
            "--datapacks",
            str(DP),
            "--no-manual",
            monkeypatch=monkeypatch,
        )
        assert code == EXIT_OK
        assert "UABUS" in out
        assert " PASSED." in out

    def test_a_fully_measured_clean_procedure_returns_success(self, monkeypatch):
        # AVCOBIAS has one measurable datapoint with an upper limit of 6 V.
        code, out, _err = run_cli(
            "run",
            "adjustments",
            "--only",
            "AVCOBIAS",
            "--datapacks",
            str(DP),
            stdin="4.8\n",
            monkeypatch=monkeypatch,
        )
        assert code == EXIT_OK
        assert " PASSED: 1 FAILED: 0" in out

    def test_an_out_of_limits_reading_returns_not_verified(self, monkeypatch):
        code, out, _err = run_cli(
            "run",
            "adjustments",
            "--only",
            "AVCOBIAS",
            "--datapacks",
            str(DP),
            stdin="9.5\n",
            monkeypatch=monkeypatch,
        )
        assert code == EXIT_NOT_VERIFIED
        assert "OUT OF LIMITS" in out
        assert "FAILED: 1" in out

    def test_listing_always_succeeds(self, monkeypatch):
        for command in ("tests", "adjustments"):
            code, out, _err = run_cli(command, monkeypatch=monkeypatch)
            assert code == EXIT_OK, command
            assert out.strip()


class TestTrace:
    def test_trace_prints_a_citation_for_every_line(self, monkeypatch):
        code, out, _err = run_cli(
            "trace", "PHAR", "--datapacks", str(DP), monkeypatch=monkeypatch
        )
        assert code == EXIT_OK
        lines = [l for l in out.splitlines() if l.strip()]
        assert lines
        for line in lines:
            assert "[" in line and "]" in line, line
            assert "PHAR.DLL" in line or "DRIVER" in line

    def test_trace_matches_the_committed_expected_trace(self, monkeypatch):
        import json

        expected = json.loads((ROOT / "re" / "expected_traces.json").read_text())
        code, out, _err = run_cli(
            "trace", "PHAR", "--datapacks", str(DP), monkeypatch=monkeypatch
        )
        assert code == EXIT_OK
        emitted = [l.split("WRITE")[1].split("  [")[0].strip() for l in out.splitlines() if "WRITE" in l]
        assert emitted == [e["text"] for e in expected["PHAR"]]

        # PSAMYO emits no dead-code setup preamble; its commands run in --body.
        code_s, out_s, _err_s = run_cli(
            "trace", "PSAMYO", "--datapacks", str(DP), monkeypatch=monkeypatch
        )
        assert code_s == EXIT_OK
        assert out_s.strip() == ""
        code_b, out_b, _err_b = run_cli(
            "trace", "PSAMYO", "--body", "--datapacks", str(DP), monkeypatch=monkeypatch
        )
        assert code_b == EXIT_OK
        assert "SERV:PRODUCTION:PUP" in out_b
        assert ":POW:ATT 0dB" not in out_b


class TestNoInstrumentContact:
    @pytest.mark.parametrize("command", [("trace", "PHAR"), ("tests",), ("adjustments",)])
    def test_no_command_needs_pyvisa(self, command, tmp_path):
        """A dry run must work on a machine with no VISA library installed."""
        script = (
            "import sys; import esg_svc.cli as c; "
            f"c.main({list(command)!r}); "
            "print('pyvisa' in sys.modules)"
        )
        result = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            cwd=ROOT,
        )
        assert result.returncode == 0, result.stderr[-800:]
        assert result.stdout.strip().endswith("False")


class TestDemoModeWarning:
    def test_no_manual_with_a_resource_warns_that_nothing_will_be_measured(
        self, monkeypatch
    ):
        """Silently skipping is the failure mode this whole port exists to avoid."""
        # Replacing the transport keeps the test off real hardware: opening a
        # VISA resource here once took four minutes and touched the GPIB bus.
        monkeypatch.setattr(cli, "_transport", lambda args: DryRunTransport())
        code, _out, err = run_cli(
            "run",
            "tests",
            "--only",
            "PHAR",
            "--datapacks",
            str(DP),
            "--no-manual",
            "--resource",
            "GPIB0::19::INSTR",
            monkeypatch=monkeypatch,
        )
        assert code == EXIT_NOT_VERIFIED
        assert "skips every measurement" in err


class TestMissingInstrument:
    def test_an_unopenable_resource_reports_a_hint_not_a_traceback(self, monkeypatch):
        """A missing GPIB card is operator-fixable, so it must not raise."""
        from esg_svc.transport.base import TransportError

        def explode(resource, *, timeout_ms, baud_rate=None):
            raise TransportError(
                "cannot open 'GPIB0::19::INSTR': no interface configured"
            )

        monkeypatch.setattr(
            "esg_svc.transport.pyvisa_transport.PyVisaTransport", explode
        )
        code, _out, err = run_cli(
            "run",
            "tests",
            "--only",
            "PHAR",
            "--datapacks",
            str(DP),
            "--no-manual",
            "--resource",
            "GPIB0::19::INSTR",
            monkeypatch=monkeypatch,
        )
        assert code == EXIT_NOT_VERIFIED
        assert "cannot open GPIB0::19::INSTR" in err
        assert "no interface configured" in err
        assert "Omit --resource" in err
        assert "Traceback" not in err


class TestPathOptions:
    """The path options must work on either side of the verb.

    They lived only on the top-level parser, so ``trace P --datapacks X`` -- the
    order an operator types -- failed with "unrecognized arguments".
    """

    def test_after_the_verb(self, monkeypatch):
        code, out, _err = run_cli(
            "trace", "PHAR", "--datapacks", str(DP), monkeypatch=monkeypatch
        )
        assert code == EXIT_OK
        assert "PHAR.DLL" in out

    def test_before_the_verb(self, monkeypatch):
        code, out, _err = run_cli(
            "--datapacks", str(DP), "trace", "PHAR", monkeypatch=monkeypatch
        )
        assert code == EXIT_OK
        assert "PHAR.DLL" in out

    def test_a_second_path_option_does_not_erase_the_first(self, monkeypatch):
        """The subparser copy defaults to SUPPRESS so a pre-verb value survives."""
        code, out, _err = run_cli(
            "--esg-apdp", str(APDP), "plan-tests", monkeypatch=monkeypatch
        )
        assert code == EXIT_OK
        assert "PFMACCY" in out

    def test_the_model_can_be_selected_on_the_subcommand(self, monkeypatch):
        code, out, _err = run_cli(
            "plan-tests", "--esg-apdp", str(APDP), "--model", "E4425B",
            monkeypatch=monkeypatch,
        )
        assert code == EXIT_OK
        assert "18" not in out.splitlines()[0]
        assert "PFMACCY" in out


from esg_svc.transport.base import DryRunTransport  # noqa: E402  (test helper)

class TestTraceBody:
    def test_a_body_error_does_not_return_success(self, monkeypatch):
        """The trace is still printed, but a broken body is not a clean run."""
        from esg_svc import runner as runner_mod
        from esg_svc.procedures.base import ProcedureResult

        def broken_build(item, datapack_dir, transport, real_build):
            procedure = real_build(item, datapack_dir, transport)
            original_run = procedure.run

            def run():
                result = original_run()
                result.error = "simulated body failure"
                return result

            procedure.run = run
            return procedure

        # Patch the name cli.py resolved, not the module attribute: cli calls
        # cli.runner_mod.build, so patching runner_mod would recurse into this
        # wrapper when broken_build calls the real builder.
        real_build = runner_mod.build
        monkeypatch.setattr(cli.runner_mod, "build", lambda *a: broken_build(*a, real_build))
        code, out, err = run_cli(
            "trace",
            "PHAR",
            "--body",
            "--datapacks",
            str(DP),
            monkeypatch=monkeypatch,
        )
        assert code == EXIT_NOT_VERIFIED
        assert "simulated body failure" in err
        # The commands are still shown, because seeing what was attempted matters.
        assert "WRITE" in out

    def test_a_clean_body_returns_success(self, monkeypatch):
        code, out, _err = run_cli(
            "trace",
            "PHAR",
            "--body",
            "--datapacks",
            str(DP),
            monkeypatch=monkeypatch,
        )
        assert code == EXIT_OK
        assert "WRITE" in out
