"""Tests for the 1-to-1 PSAMYO procedure port (``PSAMYO.DLL``)."""

from __future__ import annotations

from pathlib import Path
import math

import pytest

from esg_svc.datapacks.parser import load, parse_text
from esg_svc.procedures.psamyo import (
    ACTION_ENUM,
    ENUM_KIND,
    SENTINEL_UNSET,
    Kind,
    Psamyo,
)
from esg_svc.providers.base import MeasurementAborted
from esg_svc.transport.base import DryRunTransport
from esg_svc.transport.trace import Clock

DATAPACK = str(Path(__file__).resolve().parents[2] / "HP_SVC" / "ESG_APDP" / "DP" / "psamyo.000")


class FakePsamyoTransport(DryRunTransport):
    """In-memory Midgen E4425B DUT simulator for ``PSAMYO.DLL`` tests."""

    def __init__(
        self,
        *,
        cal_165_20: str = "1",
        node_voltages: dict[str, float | list[float]] | None = None,
        err_replies: list[str] | None = None,
        dac_read: int = 2000,
        sampler_if_hz: float = 10_000_000.0,
    ) -> None:
        super().__init__(clock=Clock())
        self.cal_165_20 = cal_165_20
        self.node_voltages = dict(node_voltages or {})
        self.err_replies = list(err_replies or [])
        self.dac_read = dac_read
        self.sampler_if_hz = sampler_if_hz
        self.current_node = ""
        self.current_dac = ""
        self.dacs: dict[str, int] = {}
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
            self.dacs[self.current_dac] = val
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
        if up == "DIAG:INFO:OPT:DET?":
            return ""
        if up == "DIAG:LATCH:VAL?":
            return str(self.dac_read)
        if up == "DIAG:SAMP:IF?":
            return str(self.sampler_if_hz)
        if up.startswith("DIAG:BLOC:ABUS:AVER?"):
            spec = self.node_voltages.get(self.current_node)
            if spec is None:
                return "10.0" if self.current_node == "CPU_P10V_REF" else "0.0"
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
    t = transport if transport is not None else FakePsamyoTransport()
    return Psamyo(datapack, t, **kwargs), t


# -- dispatch table & metadata ------------------------------------------------


def test_requires_zero_external_instruments():
    assert Psamyo.required_ete == ()


def test_action_enum_matches_binary():
    assert ACTION_ENUM["HOOKUP"] == 1
    assert ACTION_ENUM["+8VOLTS"] == 2
    assert ACTION_ENUM["SAMPLER_UNLOCK"] == 11
    assert ACTION_ENUM["YO_PRETUNE_MIN"] == 14
    assert ACTION_ENUM["YO_UNLOCK"] == 17
    assert ACTION_ENUM["MODE_A_YO_LOCK"] == 18
    assert ACTION_ENUM["MODE_B_YO_LOCK"] == 19
    assert ACTION_ENUM["YO_LOOP_GAIN"] == 20
    assert ACTION_ENUM["FM_ATTEN_REF"] == 21
    assert ACTION_ENUM["FM_ATTEN"] == 22
    assert ACTION_ENUM["STORE"] == 23
    assert len(ACTION_ENUM) == 23
    assert set(ACTION_ENUM.values()) == set(range(1, 24))
    assert set(ENUM_KIND) == set(ACTION_ENUM.values())


def test_abus_lock_calc_setup_kinds():
    abus = {name for name, e in ACTION_ENUM.items() if ENUM_KIND[e] is Kind.ABUS}
    assert abus == {
        "+8VOLTS", "+25VOLTS", "+4_5VOLTS", "-5VOLTS", "ANALOG_GND",
        "VCO_BIAS_MIN", "VCO_BIAS_MAX", "VCO_TUNE_MIN", "VCO_TUNE_MAX",
        "YO_PRETUNE_MIN", "YO_PRETUNE_MAX", "YO_PLL_IFACE", "FM_ATTEN_REF",
    }
    lock = {name for name, e in ACTION_ENUM.items() if ENUM_KIND[e] is Kind.LOCK}
    assert lock == {
        "SAMPLER_UNLOCK", "SAMPLER_LOCK_MIN", "SAMPLER_LOCK_MAX",
        "YO_UNLOCK", "MODE_A_YO_LOCK", "MODE_B_YO_LOCK", "YO_LOOP_GAIN",
    }
    assert {n for n, e in ACTION_ENUM.items() if ENUM_KIND[e] is Kind.CALC} == {"FM_ATTEN"}
    assert {n for n, e in ACTION_ENUM.items() if ENUM_KIND[e] is Kind.SETUP} == {"HOOKUP", "STORE"}


def test_datapack_interpretation(datapack):
    p, _ = make(datapack)
    assert len(p.points) == 36
    by_action = {pt.action: pt for pt in p.points}
    assert by_action["+8VOLTS"].node == "SMP_P8V"
    assert by_action["+25VOLTS"].node == "SMP_P525V"
    assert by_action["-5VOLTS"].node == "YO_N5V"
    assert by_action["YO_PRETUNE_MIN"].node == "YO_PRETUNE"
    assert by_action["HOOKUP"].node is None
    assert (by_action["+8VOLTS"].datapoint.ll, by_action["+8VOLTS"].datapoint.ul) == (7.9, 8.2)


def test_unknown_action_is_rejected(datapack):
    text = datapack.path.read_text(encoding="latin-1")
    broken = text.replace("+8VOLTS;SMP_P8V", "NOT_AN_ACTION;SMP_P8V")
    with pytest.raises(ValueError, match="not in the recovered dispatch table"):
        Psamyo(parse_text(broken), DryRunTransport())


# -- no dead-code preamble ----------------------------------------------------


def test_setup_emits_no_dead_preamble(datapack):
    p, t = make(datapack)
    p.setup()
    assert t.trace.texts() == []


# -- model gate & HOOKUP / STORE ----------------------------------------------


def test_non_midgen_cal_flag_aborts(datapack):
    prompts: list[str] = []
    t = FakePsamyoTransport(cal_165_20="0")
    p, _ = make(datapack, t, on_prompt=prompts.append)
    with pytest.raises(MeasurementAborted, match="0x805"):
        p.run_point(p.points[0])
    assert any("does not support" in m for m in prompts)


def test_hookup_bad_cpu_p10v_ref_reboots_and_aborts(datapack):
    t = FakePsamyoTransport(node_voltages={"CPU_P10V_REF": 9.5})
    p, _ = make(datapack, t)
    with pytest.raises(MeasurementAborted, match="0x805"):
        p.run_point(p.points[0])
    # HOOKUP calls powerup_preset before the check and again on ABUS ref failure.
    assert t.trace.texts().count("SERV:PRODUCTION:PUP") == 2


def test_hookup_and_store_sequence(datapack):
    t = FakePsamyoTransport(node_voltages={"CPU_P10V_REF": 10.0})
    p, _ = make(datapack, t)
    r_hk = p.run_point(p.points[0])
    assert r_hk.outcome.value == "SKIPPED" and r_hk.note == "setup step"
    texts = t.trace.texts()
    assert "DIAG:BLOC:LNF:AUTO OFF" in texts
    assert "SERV:PRODUCTION:PUP" in texts
    assert "DIAG:BLOC:ABUS:CAL 1024,20" in texts
    assert "*rst" in texts
    assert ":POW:ATT 0dB" not in texts
    # Asymmetric leading-colon quirk on modsys_off_for_abus (DRV4400B 0xd01a..0xd021)
    assert ":SOUR:AM1:STAT off" in texts
    assert "SOUR:AM2:STAT off" in texts

    t.trace.entries.clear()
    r_st = p.run_point(p.points[-1])
    assert r_st.outcome.value == "SKIPPED" and r_st.note == "setup step"
    assert "SERV:PRODUCTION:PUP" in t.trace.texts()
    assert "*rst" in t.trace.texts()


# -- ABUS measurements & DAC actions ------------------------------------------


def test_abus_rail_uses_fixed_correction_and_rounds_to_2_decimals(datapack):
    # SMP_P525V is unity-scaled (1.0, 0.0) in DRV4400B.dll; psamyo.000 limits are 4.9..5.1 Vdc.
    t = FakePsamyoTransport(node_voltages={"SMP_P8V": 8.054, "SMP_P525V": 5.004})
    p, _ = make(datapack, t)
    pt_8v = next(x for x in p.points if x.action == "+8VOLTS")
    pt_25v = next(x for x in p.points if x.action == "+25VOLTS")
    r8 = p.run_point(pt_8v)
    r25 = p.run_point(pt_25v)
    assert r8.outcome.value == "PASS" and r8.measured == 8.05
    assert r25.outcome.value == "PASS" and r25.measured == 5.0


def test_vco_bias_and_tune_program_multr_dac_5_and_51(datapack):
    t = FakePsamyoTransport(node_voltages={"SMP_VCO_BIAS": 2.0, "SMP_VCO_TUNE": 5.0})
    p, _ = make(datapack, t)
    p.run_point(next(x for x in p.points if x.action == "VCO_BIAS_MIN"))
    assert ("MG_SMP: MULTR", 5) in t.dac_history
    t.dac_history.clear()
    p.run_point(next(x for x in p.points if x.action == "VCO_BIAS_MAX"))
    assert ("MG_SMP: MULTR", 51) in t.dac_history


def test_mode_a_yo_lock_oscillates_plus_minus_2_and_caches_dac(datapack):
    # First 3 ABUS reads unlocked (|v| >= 3.0), 4th locked (0.5 V).
    # Sequence: init=2000 -> 1998 -> 2002 -> 1996 (locks!).
    t = FakePsamyoTransport(
        dac_read=2000,
        node_voltages={"SMP_YO_PHSLK": [4.5, -4.0, 3.5, 0.5]},
    )
    p, _ = make(datapack, t)
    pt_a = next(x for x in p.points if x.action == "MODE_A_YO_LOCK")
    res = p.run_point(pt_a)
    assert res.outcome.value == "PASS" and res.measured == 1.0
    pretune_writes = [v for name, v in t.dac_history if name == "MG_YO: PRETUNE_DAC"]
    assert pretune_writes == [1998, 2002, 1996]
    assert p.last_mode_a_dac == 1996
    assert p.last_mode_a_freq == pt_a.freq


def test_mode_b_yo_lock_uses_mode_a_cache_and_sampler_if(datapack):
    t = FakePsamyoTransport(sampler_if_hz=12_500_000.0)
    p, _ = make(datapack, t)
    pt_b = next(x for x in p.points if x.action == "MODE_B_YO_LOCK")
    # Without prior MODE_A, prerequisite fails -> returns 0.0 (FAIL).
    res_no_prereq = p.run_point(pt_b)
    assert res_no_prereq.measured == 0.0 and res_no_prereq.outcome.value == "FAIL"

    p.last_mode_a_freq = 4000.0
    p.last_mode_a_dac = 1996
    t.trace.entries.clear()
    t.dac_history.clear()
    res = p.run_point(pt_b)
    assert res.measured == 1.0 and res.outcome.value == "PASS"
    assert "DIAG:SAMP:IF?" in t.trace.texts()
    assert ("MG_SMP: FM_MODE", 1) in t.dac_history
    assert "DIAG:FRACN:FREQ 762500000.000000" in t.trace.texts()
    # Original DLL quirk: restores freq & DAC twice in MODE_B.
    assert t.trace.texts().count("FREQ 500.0000000000 MHZ") == 2


def test_fm_atten_computes_20_log10_and_sentinel_when_uncached(datapack):
    t = FakePsamyoTransport(node_voltages={"YO_FM_DRVR": 2.0})
    p, _ = make(datapack, t)
    pt_att = next(x for x in p.points if x.action == "FM_ATTEN")
    # Uncached FM_ATTEN_REF -> returns 9999.0 sentinel (1030:0540).
    res_unset = p.run_point(pt_att)
    assert res_unset.measured == SENTINEL_UNSET

    # Cache FM_ATTEN_REF = 4.004 V (unrounded!), then measure 2.002 V (-6.0206 dB).
    t2 = FakePsamyoTransport(node_voltages={"YO_FM_DRVR": [4.004, 2.002]})
    p2, _ = make(datapack, t2)
    pt_ref = next(x for x in p2.points if x.action == "FM_ATTEN_REF")
    r_ref = p2.run_point(pt_ref)
    assert r_ref.measured == 4.0  # returned rounded to 2 decimals
    assert p2.fm_atten_ref == pytest.approx(4.004)  # cached unrounded!
    r_att = p2.run_point(pt_att)
    expected = math.floor((20.0 * math.log10(2.002 / 4.004) + pt_att.nom_db) * 10.0 + 0.5) / 10.0
    assert r_att.measured == pytest.approx(expected)


def test_strict_boundary_triggers_retry_and_11_attempt_cap(datapack):
    # +8VOLTS limits are [7.9, 8.2]. Measuring exact 7.9 fails strict ll < v < ul
    # retry guard (prompting on_retry), yet passes inclusive libRangeTest!
    calls: list[str] = []
    t = FakePsamyoTransport(node_voltages={"SMP_P8V": 7.9})
    p, _ = make(datapack, t, on_retry=lambda msg: (calls.append(msg), "retry")[1])
    pt = next(x for x in p.points if x.action == "+8VOLTS")
    res = p.run_point(pt)
    assert len(calls) == 11  # di = 0..10 (MAX_RETRY_ATTEMPTS)
    assert res.measured == 7.9
    assert res.outcome.value == "PASS"


def test_retry_abort_raises_measurement_aborted(datapack):
    t = FakePsamyoTransport(node_voltages={"SMP_P8V": 9.5})
    p, _ = make(datapack, t, on_retry=lambda _msg: "abort")
    pt = next(x for x in p.points if x.action == "+8VOLTS")
    with pytest.raises(MeasurementAborted, match="0x805"):
        p.run_point(pt)


def test_result_renders_all_36_datapoints(datapack):
    t = FakePsamyoTransport(node_voltages={"CPU_P10V_REF": 10.0, "YO_FM_DRVR": 1.0})
    p, _ = make(datapack, t)
    result = p.execute()
    text = result.render()
    assert "PSAMYO" in text
    assert "Sampler/YO Driver Boards Check" in text
    assert len(result.results) == 36
    assert ":POW:ATT 0dB" not in t.trace.texts()
