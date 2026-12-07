"""Tests for the 1-to-1 PFRACN procedure port (``PFRACN.DLL``)."""

from __future__ import annotations

from pathlib import Path
import pytest

from esg_svc.datapacks.parser import load, parse_text
from esg_svc.driver import SYNTH_DIVIDER_SCALE
from esg_svc.procedures.pfracn import (
    ACTION_ENUM,
    ENUM_KIND,
    Kind,
    Pfracn,
)
from esg_svc.providers.base import MeasurementAborted
from esg_svc.transport.base import DryRunTransport
from esg_svc.transport.trace import Clock

DATAPACK = str(Path(__file__).resolve().parents[2] / "HP_SVC" / "ESG_APDP" / "DP" / "pfracn.000")


class FakePfracnTransport(DryRunTransport):
    """In-memory Midgen E4425B DUT simulator for ``PFRACN.DLL`` tests."""

    def __init__(
        self,
        *,
        cal_165_20: str = "1",
        board_rev: str = "A0111",
        node_raw_v: dict[str, float | list[float]] | None = None,
        err_replies: list[str] | None = None,
    ) -> None:
        super().__init__(clock=Clock())
        self.cal_165_20 = cal_165_20
        self.board_rev = board_rev
        self.node_raw_v = dict(node_raw_v or {})
        self.err_replies = list(err_replies or [])
        self.current_node = ""
        self.current_dac = ""
        self.dac_history: list[tuple[str, int]] = []
        self._node_idx: dict[str, int] = {}

    def _write(self, text: str) -> None:
        s = text.strip()
        up = s.upper()
        if up.startswith("DIAG:BLOC:ABUS ") and not up.startswith("DIAG:BLOC:ABUS:"):
            self.current_node = up.split(None, 1)[1].rstrip(";").strip()
        elif up.startswith("DIAG:LATCH:SEL "):
            self.current_dac = s.split('"', 2)[1]
        elif up.startswith("DIAG:LATCH:VAL "):
            val = int(s.split(None, 1)[1].rstrip(";").strip())
            self.dac_history.append((self.current_dac, val))

    def _query(self, text: str) -> str:
        up = text.strip().upper()
        if up == "*IDN?":
            return "Agilent Technologies,E4425B,0,B.03.86"
        if up == "SYST:ERR?":
            if self.err_replies:
                return self.err_replies.pop(0)
            return '+0,"No error"'
        if up == "SERV:PRODUCTION:CAL? 165,20":
            return self.cal_165_20
        if up == 'SERV:PROD:CARD:DATA? "MG SYNTH BD"':
            return f"E4400-60001,0,0,{self.board_rev}"
        if up.startswith("DIAG:BLOC:ABUS:AVER?"):
            spec = self.node_raw_v.get(self.current_node)
            if spec is None:
                return "10.0" if self.current_node == "CPU_P10V_REF" else "1.0"
            if isinstance(spec, list):
                i = self._node_idx.get(self.current_node, 0)
                self._node_idx[self.current_node] = i + 1
                return str(spec[min(i, len(spec) - 1)])
            return str(spec)
        return "0"


@pytest.fixture(scope="module")
def datapack():
    return load(DATAPACK)


def make(datapack, transport=None, **kwargs):
    t = transport if transport is not None else FakePfracnTransport()
    return Pfracn(datapack, t, **kwargs), t


# -- dispatch table & metadata ------------------------------------------------


def test_requires_zero_external_instruments():
    assert Pfracn.required_ete == ()


def test_action_enum_matches_binary():
    assert ACTION_ENUM == {
        "HOOKUP": 1,
        "VOLT_REF+10": 2,
        "VOLT_REF-10": 3,
        "F/2": 4,
        "LOOP_GAIN_MAX": 5,
        "LOOP_GAIN_MIN": 6,
        "VCO_LOCK": 7,
        "VCO_VTUNE": 8,
        "FM_NONINVERT": 9,
        "FM_INVERT": 10,
        "STORE": 11,
    }
    assert set(ENUM_KIND) == set(ACTION_ENUM.values())


def test_abus_and_lock_actions():
    abus = {n for n, e in ACTION_ENUM.items() if ENUM_KIND[e] is Kind.ABUS}
    assert abus == {
        "VOLT_REF+10", "VOLT_REF-10", "F/2", "LOOP_GAIN_MAX",
        "LOOP_GAIN_MIN", "VCO_VTUNE", "FM_NONINVERT", "FM_INVERT",
    }
    assert {n for n, e in ACTION_ENUM.items() if ENUM_KIND[e] is Kind.LOCK} == {"VCO_LOCK"}


def test_datapack_interpretation(datapack):
    p, _ = make(datapack)
    assert len(p.points) == 15
    assert [x.freq_mhz for x in p.points if x.action == "VCO_LOCK"] == [
        "500.000001", "750", "1000",
    ]
    assert next(x for x in p.points if x.action == "VOLT_REF+10").node == "10V"
    assert next(x for x in p.points if x.action == "VOLT_REF-10").node == "M10V"
    assert next(x for x in p.points if x.action == "VCO_VTUNE").node == "TUNE"
    assert all(x.datapoint.prt == "NON" for x in p.points)
    vco_t = [x for x in p.points if x.action == "VCO_VTUNE"]
    assert [(r.datapoint.ll, r.datapoint.ul) for r in vco_t] == [
        (3.0, 4.8), (10.2, 12.8), (17.7, 23.2),
    ]


def test_unknown_action_is_rejected(datapack):
    text = datapack.path.read_text(encoding="latin-1")
    broken = text.replace("VOLT_REF+10;10V", "BOGUS;10V")
    with pytest.raises(ValueError, match="not in the recovered dispatch table"):
        Pfracn(parse_text(broken), DryRunTransport())


def test_setup_emits_no_dead_preamble(datapack):
    p, t = make(datapack)
    p.setup()
    assert t.trace.texts() == []


# -- model gate & HOOKUP / STORE ----------------------------------------------


def test_non_midgen_aborts(datapack):
    t = FakePfracnTransport(cal_165_20="0")
    p, _ = make(datapack, t)
    with pytest.raises(MeasurementAborted, match="0x805"):
        p.run_point(p.points[0])


def test_hookup_bad_cpu_p10v_ref_aborts(datapack):
    t = FakePfracnTransport(node_raw_v={"CPU_P10V_REF": 9.90})
    p, _ = make(datapack, t)
    with pytest.raises(MeasurementAborted, match="0x805"):
        p.run_point(p.points[0])


def test_hookup_and_store_sequence(datapack):
    t = FakePfracnTransport(node_raw_v={"CPU_P10V_REF": 10.0})
    p, _ = make(datapack, t)
    assert p.run_point(p.points[0]).outcome.value == "SKIPPED"
    assert "SERV:PRODUCTION:PUP" in t.trace.texts()
    assert "*rst" in t.trace.texts()
    assert ":POW:ATT 0dB" not in t.trace.texts()

    t.trace.entries.clear()
    assert p.run_point(p.points[-1]).outcome.value == "SKIPPED"
    assert "SERV:PRODUCTION:PUP" in t.trace.texts()
    assert "*rst" in t.trace.texts()


# -- SYNTH_TUNE / SYNTH_F_2 20/63 divider correction -------------------------


def test_vco_vtune_applies_20_over_63_divider_factor(datapack):
    # Raw 1.25 V / (20/63) = 3.9375 V -> rounds to 3.94 V (within 3.0..4.8 Vdc).
    assert SYNTH_DIVIDER_SCALE == pytest.approx(20.0 / 63.0)
    t = FakePfracnTransport(node_raw_v={"SYNTH_TUNE": 1.25})
    p, _ = make(datapack, t)
    pt = next(x for x in p.points if x.action == "VCO_VTUNE")
    res = p.run_point(pt)
    assert res.measured == pytest.approx(3.94)
    assert res.outcome.value == "PASS"
    assert "DIAG:FRACN:FREQ 500000001.000000" in t.trace.texts()


def test_volt_refs_and_negative_rail(datapack):
    t = FakePfracnTransport(node_raw_v={"SYNTH_10V": 10.004, "SYNTH_M10V": -10.004})
    p, _ = make(datapack, t)
    r_pos = p.run_point(next(x for x in p.points if x.action == "VOLT_REF+10"))
    r_neg = p.run_point(next(x for x in p.points if x.action == "VOLT_REF-10"))
    assert r_pos.outcome.value == "PASS" and r_pos.measured == 10.0
    assert r_neg.outcome.value == "PASS" and r_neg.measured == -10.0


# -- F/2 board revision & non-volatile E-pot EEPROM trim ----------------------


def test_f_over_2_in_range_skips_epot_and_returns_unrounded_raw(datapack):
    # Non-A0110 window is (2.6, 4.0) V corrected. Raw 1.01234 * 3.15 = 3.1889 V.
    t = FakePfracnTransport(board_rev="A0111", node_raw_v={"SYNTH_F_2": 1.01234})
    p, _ = make(datapack, t)
    pt = next(x for x in p.points if x.action == "F/2")
    res = p.run_point(pt)
    assert res.measured == pytest.approx(1.01234)  # unrounded RAW!
    assert res.outcome.value == "PASS"
    assert t.dac_history == []
    assert "DIAG:FRACN:FREQ 780000000.000000" in t.trace.texts()


def test_f_over_2_out_of_range_trims_and_stores_epot_eeprom(datapack):
    # A0110 board: window (3.0, 4.5) V corrected, target 3.7 V corrected (~1.1746 V raw).
    # Initial read 0.5 raw (1.575 corr) -> out of range.
    # 3 reads during wipe + 1 initial after reversing + 3 step reads (crosses 3.7 V on step 3) + 1 final raw.
    reads = [0.5, 0.5, 0.5, 0.2, 0.2, 0.8, 1.0, 1.25, 1.16789]
    t = FakePfracnTransport(board_rev="A0110", node_raw_v={"SYNTH_F_2": reads})
    p, _ = make(datapack, t)
    pt = next(x for x in p.points if x.action == "F/2")
    res = p.run_point(pt)
    assert res.measured == pytest.approx(1.16789)
    assert res.outcome.value == "PASS"
    # Verify non-volatile EEPROM latch sequence (0x1111=1, 0x1113=1, 0x1113=0).
    store_seq = [
        ("MG_SYNTH: INCREMENT", 1),
        ("MG_SYNTH: L_SELECT_E_POT", 1),
        ("MG_SYNTH: L_SELECT_E_POT", 0),
    ]
    joined = t.dac_history
    assert any(joined[i : i + 3] == store_seq for i in range(len(joined) - 2))
    # Verify 100-pulse wipe + 3 steps + EEPROM latch + 100-pulse wipe + (3-1)=2 restore pulses.
    cs_idx = next(
        i for i, item in enumerate(joined) if item == ("MG_SYNTH: L_SELECT_E_POT", 0)
    )
    after_store = joined[cs_idx + 1 :]
    assert after_store.count(("MG_SYNTH: INCREMENT", 1)) == 100 + 2


def test_f_over_2_step_32_aborts_with_0x805(datapack):
    # 4 pre-loop reads + 1 loop-init read + 31 low reads + 1 crossing read at step 32.
    reads = [0.5] * 5 + [0.5] * 31 + [1.5]
    t = FakePfracnTransport(board_rev="A0110", node_raw_v={"SYNTH_F_2": reads})
    p, _ = make(datapack, t)
    pt = next(x for x in p.points if x.action == "F/2")
    with pytest.raises(MeasurementAborted, match="0x805"):
        p.run_point(pt)
    assert not any(name == "MG_SYNTH: L_SELECT_E_POT" for name, _ in t.dac_history)


# -- loop gain, lock polling, FM invert/noninvert, retry loop -----------------


def test_loop_gain_and_fm_dac_writes(datapack):
    t = FakePfracnTransport(node_raw_v={"SYNTH_LOOP": 2.0, "SYNTH_FM": 0.0})
    p, _ = make(datapack, t)
    p.run_point(next(x for x in p.points if x.action == "LOOP_GAIN_MAX"))
    assert "DIAG:FRACN:FREQ 750000000.000000" in t.trace.texts()
    assert ("synth gain control", 4095) in t.dac_history

    t.dac_history.clear()
    p.run_point(next(x for x in p.points if x.action == "FM_NONINVERT"))
    assert "DIAG:FRACN:FREQ 1000000000.000000" in t.trace.texts()
    assert ":POWER:AMPL 0.000000 " in t.trace.texts()
    assert ("MG_SYNTH: H_FM_INV", 0) in t.dac_history

    t.dac_history.clear()
    p.run_point(next(x for x in p.points if x.action == "FM_INVERT"))
    assert ("MG_SYNTH: H_FM_INV", 1) in t.dac_history


def test_vco_lock_reports_unlock_on_plus_508(datapack):
    # First SYST:ERR? drains before DIAG:FRACN:FREQ, next reports +508.
    t = FakePfracnTransport(err_replies=['+0,"No error"', '+508,"FN Unlock"'])
    p, _ = make(datapack, t)
    pt = next(x for x in p.points if x.action == "VCO_LOCK")
    res = p.run_point(pt)
    assert res.measured == 0.0 and res.outcome.value == "FAIL"


def test_strict_100_attempt_retry_loop(datapack):
    calls: list[str] = []
    t = FakePfracnTransport(node_raw_v={"SYNTH_10V": 12.0})
    p, _ = make(datapack, t, on_retry=lambda msg: (calls.append(msg), "retry")[1])
    pt = next(x for x in p.points if x.action == "VOLT_REF+10")
    res = p.run_point(pt)
    assert len(calls) == 100
    assert "Failed Abus measurement for the node SYNTH_10V" in calls[0]
    assert "between 9.900000 and 10.100000" in calls[0]
    assert res.outcome.value == "FAIL"
