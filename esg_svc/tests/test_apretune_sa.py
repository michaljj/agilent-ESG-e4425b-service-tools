"""Tests for ``tools/apretune_sa.py`` (spectrum-analyzer Pretune Calibration)."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

import apretune_sa as sa  # noqa: E402
from esg_svc.solver import round_fraction  # noqa: E402
from esg_svc.transport.base import DryRunTransport  # noqa: E402
from esg_svc.transport.trace import Clock  # noqa: E402


class _LinearPlant(DryRunTransport):
    """Deterministic linear YIG plant exposing exact RF OUT MHz per DAC step."""

    def __init__(
        self,
        *,
        true_c0: int = 1810,
        true_c1: int = 3005,
        init_dac: int = 1500,
        cal_190: list[float] | None = None,
    ) -> None:
        super().__init__(clock=Clock())
        self.true_c0 = true_c0
        self.true_c1 = true_c1
        self.dac = init_dac
        self.freq_mhz = 100.0
        self.node = ""
        self.cal_190 = list(
            cal_190 if cal_190 is not None else [5.0, 0.9, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5, 8.5, 9.5]
        )
        self.staged: dict[int, float] = {}
        self.store_count = 0

    def rf_mhz(self) -> float:
        f0, f1 = sa.FREQ_POINTS
        slope = (f1 - f0) / (self.true_c1 - self.true_c0)
        return (f0 + (self.dac - self.true_c0) * slope) / sa.PRESCALE

    def _target_dac(self) -> float:
        f0, f1 = sa.FREQ_POINTS
        yo_f = self.freq_mhz * sa.PRESCALE
        return self.true_c0 + (yo_f - f0) * (self.true_c1 - self.true_c0) / (f1 - f0)

    def _write(self, text: str) -> None:
        s = text.strip()
        up = s.upper()
        if up.startswith("FREQ ") and up.endswith(" MHZ"):
            self.freq_mhz = float(up.split()[1])
        elif up.startswith("DIAG:BLOC:ABUS ") and not up.startswith("DIAG:BLOC:ABUS:"):
            self.node = up.split(None, 1)[1].rstrip(";").strip()
        elif up.startswith("DIAG:LATCH:VAL "):
            self.dac = int(s.split(None, 1)[1].rstrip(";").strip())
        elif up.startswith("SERV:PRODUCTION:CAL 190,"):
            _, i_s, v_s = s.rstrip(";").split(",")
            self.staged[int(i_s)] = float(v_s)
        elif up == "SERV:PRODUCTION:CAL:STORE 190;":
            self.cal_190 = [self.staged[i] for i in range(10)]
            self.store_count += 1

    def _query(self, text: str) -> str:
        up = text.strip().upper()
        if up == "*IDN?":
            return "Agilent Technologies,E4425B,0,B.03.86"
        if up == "SYST:ERR?":
            return '+0,"No error"'
        if up == "SERV:PRODUCTION:CAL? 165,20":
            return "1"
        if up == "DIAG:INFO:OPT:DET?":
            return ""
        if up.startswith("SERV:PRODUCTION:CAL? 190,"):
            return str(self.cal_190[int(up.split(",")[1])])
        if up == "DIAG:LATCH:VAL?":
            return str(self.dac)
        if up.startswith("DIAG:BLOC:ABUS:AVER?"):
            if self.node == "CPU_P10V_REF":
                return "10.0"
            return f"{(self.dac - self._target_dac()) * 0.25:.6f}"
        return "0"


class _AutoSaStdin:
    """Feeds the plant's live marker reading formatted in MHz at every prompt."""

    def __init__(self, plant: _LinearPlant, *, store_answer: str = "") -> None:
        self.plant = plant
        self.store_answer = store_answer
        self.first = True
        self.calls = 0

    def readline(self) -> str:
        self.calls += 1
        if self.first:
            self.first = False
            return "y\n"  # hookup confirm
        if self.calls > 40:
            raise AssertionError("too many prompts")
        return f"{self.plant.rf_mhz():.6f}M\n"


class _StorePromptStdin(_AutoSaStdin):
    def __init__(self, plant: _LinearPlant, stdout: io.StringIO, store_answer: str) -> None:
        super().__init__(plant, store_answer=store_answer)
        self.stdout = stdout

    def readline(self) -> str:
        buf = self.stdout.getvalue()
        if buf.endswith("[y/N]: "):
            return self.store_answer
        return super().readline()


# -- unit parsing & DAC nudge commands ---------------------------------------


def test_parse_frequency_units():
    assert sa.parse_frequency_mhz("562.75M") == (pytest.approx(562.75), False)
    assert sa.parse_frequency_mhz("562.75 MHz") == (pytest.approx(562.75), False)
    assert sa.parse_frequency_mhz("562750k") == (pytest.approx(562.75), False)
    assert sa.parse_frequency_mhz("0.9375 GHz") == (pytest.approx(937.5), False)
    assert sa.parse_frequency_mhz("937500000 Hz") == (pytest.approx(937.5), False)
    assert sa.parse_frequency_mhz("937500000") == (pytest.approx(937.5), False)
    assert sa.parse_frequency_mhz("562.75") == (pytest.approx(562.75), True)
    with pytest.raises(ValueError):
        sa.parse_frequency_mhz("42")
    with pytest.raises(ValueError):
        sa.parse_frequency_mhz("500 foo")


def test_parse_dac_command():
    assert sa.parse_dac_command("+15", 1000) == 1015
    assert sa.parse_dac_command("-25", 1000) == 975
    assert sa.parse_dac_command("=2048", 1000) == 2048
    assert sa.parse_dac_command("=9999", 1000) == 4095
    assert sa.parse_dac_command("-500", 100) == 0
    assert sa.parse_dac_command("562.75M", 1000) is None


# -- end-to-end equivalence & double store guard -----------------------------


def test_without_store_flag_never_writes_eeprom(tmp_path):
    plant = _LinearPlant(true_c0=1810, true_c1=3005, init_dac=1500)
    backup = tmp_path / "rec190.json"
    out = io.StringIO()
    outcome = sa.run_pretune_sa(
        plant,
        allow_store=False,
        backup_path=backup,
        stdin=_AutoSaStdin(plant),
        stdout=out,
    )
    f0, f1 = 4502.0, 7500.0
    assert outcome.offset == round_fraction((1810 * f1 - 3005 * f0) / (f1 - f0), 0)
    assert outcome.gain == round_fraction(((3005 - 1810) * 2.44140625) / (f1 - f0), 6)
    assert outcome.flag == 1.0
    assert outcome.stored is False
    assert plant.store_count == 0
    assert "SERV:PRODUCTION:CAL:STORE 190;" not in plant.trace.texts()
    assert plant.trace.texts().count("SERV:PRODUCTION:PUP") == 1  # HOOKUP only
    assert sa.load_backup(backup) == outcome.old_cal


@pytest.mark.parametrize("reply", ["\n", "n\n", "no\n", ""])
def test_store_flag_declined_or_eof_does_not_write_eeprom(reply):
    plant = _LinearPlant(true_c0=1810, true_c1=3005, init_dac=1810)
    out = io.StringIO()
    stdin = _StorePromptStdin(plant, out, store_answer=reply)
    outcome = sa.run_pretune_sa(
        plant, allow_store=True, stdin=stdin, stdout=out
    )
    assert outcome.stored is False
    assert plant.store_count == 0
    assert "SERV:PRODUCTION:CAL:STORE 190;" not in plant.trace.texts()


def test_store_flag_with_yes_writes_preserves_tail_and_reloads(tmp_path):
    plant = _LinearPlant(true_c0=1810, true_c1=3005, init_dac=1500)
    backup = tmp_path / "rec190.json"
    out = io.StringIO()
    stdin = _StorePromptStdin(plant, out, store_answer="y\n")
    outcome = sa.run_pretune_sa(
        plant, allow_store=True, backup_path=backup, stdin=stdin, stdout=out
    )
    assert outcome.stored is True
    assert plant.store_count == 1
    assert plant.cal_190[0] == pytest.approx(outcome.offset)
    assert plant.cal_190[1] == pytest.approx(outcome.gain)
    assert plant.cal_190[2:] == [2.5, 3.5, 4.5, 5.5, 6.5, 7.5, 8.5, 9.5]
    assert plant.trace.texts().count("SERV:PRODUCTION:PUP") == 2  # HOOKUP + post-store
    assert outcome.verified_cal == pytest.approx(plant.cal_190)


def test_manual_nudge_and_ok_handoff_to_automatic_fine_abus():
    # Operator jumps within 4 counts of true_c0/true_c1 and types 'ok';
    # automatic stage-2 solve_dac(0x10e5) centers SMP_YO_PHSLK to exact codes.
    plant = _LinearPlant(true_c0=1810, true_c1=3005, init_dac=1500)
    script = io.StringIO(
        "y\n"        # hookup confirm
        "=1806\n"    # manual jump 4 counts below true_c0
        "ok\n"       # hand off to fine ABUS -> converges to 1810
        "=3008\n"    # manual jump 3 counts above true_c1
        "ok\n"       # hand off to fine ABUS -> converges to 3005
    )
    out = io.StringIO()
    outcome = sa.run_pretune_sa(plant, allow_store=False, stdin=script, stdout=out)
    assert outcome.points[0].fine_dac == 1810
    assert outcome.points[1].fine_dac == 3005
    assert outcome.flag == 1.0
    assert plant.store_count == 0


def test_typo_guard_rejects_missing_zero_when_declined():
    plant = _LinearPlant(true_c0=1810, true_c1=3005, init_dac=1810)
    script = io.StringIO(
        "y\n"
        "56.275M\n"  # missing zero typo
        "n\n"        # reject implausible reading
        "ok\n"
        "=3005\n"
        "ok\n"
    )
    out = io.StringIO()
    outcome = sa.run_pretune_sa(plant, allow_store=False, stdin=script, stdout=out)
    assert "missing zero" in out.getvalue()
    assert outcome.points[0].fine_dac == 1810


def test_restore_also_requires_store_flag_and_yes(tmp_path):
    backup = tmp_path / "orig.json"
    orig = [12.0, 0.96, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0]
    sa.save_backup(backup, orig)

    plant = _LinearPlant(cal_190=[99.0, 0.5, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0])
    assert sa.run_restore(plant, backup, allow_store=False, stdin=io.StringIO("y\n"), stdout=io.StringIO()) is False
    assert plant.store_count == 0

    assert sa.run_restore(plant, backup, allow_store=True, stdin=io.StringIO("n\n"), stdout=io.StringIO()) is False
    assert plant.store_count == 0

    assert sa.run_restore(plant, backup, allow_store=True, stdin=io.StringIO("yes\n"), stdout=io.StringIO()) is True
    assert plant.store_count == 1
    assert plant.cal_190 == pytest.approx(orig)
