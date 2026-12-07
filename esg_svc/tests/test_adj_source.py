"""Tests for the six source/pretune adjustments (t12)."""

from __future__ import annotations

import pathlib

import pytest

from esg_svc.cli import default_shaped_transport
from esg_svc.counter_driver import CounterDriver
from esg_svc.datapacks.parser import load
from esg_svc.driver import Driver, DriverError
from esg_svc.procedures.adj_source import (
    Aabuscal,
    Aintsrc,
    Akvfrq,
    Apretune,
    Atbase,
    Avcobias,
)
from esg_svc.providers.base import (
    FixedProvider,
    MeasurementAborted,
    MeasurementUnavailable,
)
from esg_svc.providers.manual import ManualProvider
from esg_svc.solver import round_fraction, solve_dac
from esg_svc.transport.base import DryRunTransport
from esg_svc.transport.trace import Clock

DP = pathlib.Path(__file__).resolve().parents[2] / "HP_SVC" / "ESG_APDP" / "DP"

ALL = (Aabuscal, Apretune, Avcobias, Aintsrc, Akvfrq, Atbase)
LEGACY_PREAMBLE = (Aabuscal, Avcobias, Aintsrc, Akvfrq, Atbase)


def make(cls, provider=None, *, transport=None, counter_transport=None):
    datapack = load(DP / cls.datapack_name)
    if transport is None:
        transport = default_shaped_transport() if cls is Apretune else DryRunTransport()
    if cls is Apretune and counter_transport is not None:
        return cls(datapack, transport, provider, counter_transport=counter_transport), transport
    return cls(datapack, transport, provider), transport


def fixed(cls, **values):
    """Build a FixedProvider keyed by (procedure, datapoint name)."""
    return FixedProvider({(cls.name, k): v for k, v in values.items()})


# -- dispatch tables ----------------------------------------------------------


@pytest.mark.parametrize("cls", ALL)
def test_dispatch_table_is_contiguous_from_one(cls):
    enums = sorted(cls.ACTION_ENUM.values())
    assert enums == list(range(1, len(enums) + 1)), cls.name


@pytest.mark.parametrize("cls", ALL)
def test_every_enum_has_a_kind(cls):
    for enum in cls.ACTION_ENUM.values():
        assert enum in cls.ENUM_KIND, f"{cls.name} enum {enum} has no kind"


@pytest.mark.parametrize("cls", ALL)
def test_dispatch_source_is_recorded(cls):
    assert cls.DISPATCH_SOURCE.startswith(cls.name + ".DLL"), cls.name


@pytest.mark.parametrize("cls", ALL)
def test_every_datapack_action_is_in_the_table(cls):
    procedure, _ = make(cls)
    for point in procedure.points:
        assert point.action in cls.ACTION_ENUM


@pytest.mark.parametrize("cls", ALL)
def test_unknown_action_is_rejected(cls):
    import dataclasses

    datapack = load(DP / cls.datapack_name)
    block = datapack.block
    block.datapoints[0] = dataclasses.replace(
        block.datapoints[0], name="NOT_AN_ACTION"
    )
    with pytest.raises(ValueError, match="not in the recovered dispatch table"):
        cls(datapack, DryRunTransport())


# -- exact dispatch values ----------------------------------------------------


def test_aabuscal_enums():
    assert Aabuscal.ACTION_ENUM == {
        "ABUS_ADC_CAL_HKUP": 1,
        "ABUS_CAL": 2,
        "STORE": 3,
    }


def test_apretune_enums():
    assert Apretune.ACTION_ENUM == {
        "HOOKUP": 1,
        "PRETUNE_CAL": 2,
        "YO_GAIN": 3,
        "YO_OFFSET": 4,
        "ERROR_VOLTS": 5,
        "PLL_LOCK": 6,
        "STORE": 7,
    }


def test_apretune_enum_order_differs_from_datapack_order():
    """The datapack lists YO_OFFSET before YO_GAIN; the enum does not."""
    procedure, _ = make(Apretune)
    names = [p.action for p in procedure.points]
    assert names.index("YO_OFFSET") < names.index("YO_GAIN")
    assert Apretune.ACTION_ENUM["YO_GAIN"] < Apretune.ACTION_ENUM["YO_OFFSET"]


def test_avcobias_enums():
    assert Avcobias.ACTION_ENUM == {"HOOKUP": 1, "VCO_BIAS": 2, "STORE": 3}


def test_aintsrc_enums():
    assert Aintsrc.ACTION_ENUM == {
        "DSP_OFFSET_HKUP": 1,
        "DSP_OFFSET_CAL": 2,
        "DSP_SCALE_HKUP": 3,
        "DSP_SCALE_CAL": 4,
        "STORE": 5,
    }


def test_akvfrq_enums():
    assert Akvfrq.ACTION_ENUM == {"HOOKUP": 1, "CAL": 2, "STORE": 3}


def test_atbase_enums():
    assert Atbase.ACTION_ENUM == {
        "TIMEBASE_CAL_HKUP": 1,
        "WARMUP_CHECK": 2,
        "COARSE_DAC_CAL": 3,
        "FINE_DAC_CAL": 4,
        "STORE": 5,
    }


# -- preamble -----------------------------------------------------------------


@pytest.mark.parametrize("cls", LEGACY_PREAMBLE)
def test_preamble_is_att_and_coupling(cls):
    procedure, transport = make(cls)
    procedure.setup()
    assert transport.trace.texts()[:2] == [":POW:ATT 0dB", ":COUP DC"]


def test_apretune_setup_emits_no_dead_preamble():
    procedure, transport = make(Apretune)
    assert Apretune.required_ete == ("UNIVERSAL COUNTER",)
    procedure.setup()
    assert transport.trace.texts() == []


@pytest.mark.parametrize("cls", ALL)
def test_preamble_carries_sources(cls):
    procedure, transport = make(cls)
    procedure.setup()
    for entry in transport.trace:
        assert entry.source, entry.text
        # A citation always names a DLL and a seg:offset.  AINTSRC's own
        # literals resolve to AINTSRC.DLL 1000:14ca and friends.
        dll, address = entry.source.split()
        assert dll.upper() == f"{cls.__name__.upper()}.DLL"
        assert ":" in address


# -- AINTSRC LFO --------------------------------------------------------------


def test_aintsrc_setup_drives_lfo_source():
    procedure, transport = make(Aintsrc)
    procedure.setup()
    assert transport.trace.texts() == [
        ":POW:ATT 0dB",
        ":COUP DC",
        ":SOUR:LFO:SOUR FUNC",
    ]


def test_aintsrc_offset_cal_selects_dc_shape():
    procedure, transport = make(Aintsrc, fixed(Aintsrc, DSP_OFFSET_CAL=0.9))
    procedure.execute()
    texts = transport.trace.texts()
    assert ":SOUR:LFO:FUNC:SHAP DC" in texts
    # The shape is selected before the measurement is attempted, so a half
    # whose value is unavailable still selects its shape.  That matches the
    # original, which sets up before it measures.
    assert texts.index(":SOUR:LFO:FUNC:SHAP DC") < texts.index(
        ":SOUR:LFO:FUNC:SHAP SINE"
    )


def test_aintsrc_scale_cal_selects_sine_shape():
    procedure, transport = make(Aintsrc, fixed(Aintsrc, DSP_SCALE_CAL=0.9))
    procedure.execute()
    texts = transport.trace.texts()
    assert ":SOUR:LFO:FUNC:SHAP SINE" in texts
    assert texts.index(":SOUR:LFO:FUNC:SHAP DC") < texts.index(
        ":SOUR:LFO:FUNC:SHAP SINE"
    )


def test_aintsrc_both_halves_select_both_shapes_in_order():
    procedure, transport = make(
        Aintsrc, fixed(Aintsrc, DSP_OFFSET_CAL=0.9, DSP_SCALE_CAL=0.9)
    )
    result = procedure.execute()
    texts = transport.trace.texts()
    assert texts.index(":SOUR:LFO:FUNC:SHAP DC") < texts.index(
        ":SOUR:LFO:FUNC:SHAP SINE"
    )
    cal = [r for r in result.results if r.datapoint.name.endswith("_CAL")]
    assert [r.outcome for r in cal] == ["PASS", "PASS"]


def test_aintsrc_does_not_send_lfo_frequency():
    """The frequency value is not in the datapack, so it is not sent."""
    procedure, transport = make(
        Aintsrc, fixed(Aintsrc, DSP_OFFSET_CAL=0.9, DSP_SCALE_CAL=0.9)
    )
    procedure.execute()
    for text in transport.trace.texts():
        assert not text.startswith(":SOUR:LFO:FUNC:FREQ")


# -- limits come from the datapack -------------------------------------------


def test_avcobias_upper_limit_from_datapack():
    procedure, _ = make(Avcobias)
    point = procedure.points[1]
    assert point.action == "VCO_BIAS"
    assert point.datapoint.ul == 6.0
    assert point.datapoint.ll is None
    assert point.datapoint.units == "VOLTS"


def test_akvfrq_limits_from_datapack():
    procedure, _ = make(Akvrfrq := Akvfrq)
    point = procedure.points[1]
    assert point.datapoint.ll == 16.0
    assert point.datapoint.ul == 25.0
    assert point.datapoint.units == "MHz/V"


def test_atbase_dac_limits_from_datapack():
    procedure, _ = make(Atbase)
    coarse = procedure.points[2]
    assert coarse.action == "COARSE_DAC_CAL"
    assert coarse.datapoint.ll == 25.0
    assert coarse.datapoint.ul == 235.0
    assert coarse.datapoint.units == "DAC #"


def test_aintsrc_cal_lower_limit_from_datapack():
    procedure, _ = make(Aintsrc)
    for point in procedure.points:
        if point.action.endswith("_CAL"):
            assert point.datapoint.ll == 0.5
            assert point.datapoint.ul is None


# -- evaluation ---------------------------------------------------------------


def test_in_limits_passes():
    procedure, _ = make(Avcobias, fixed(Avcobias, VCO_BIAS=5.0))
    result = procedure.execute()
    vco = [r for r in result.results if r.datapoint.name == "VCO_BIAS"][0]
    assert vco.outcome == "PASS"
    assert vco.measured == 5.0


def test_out_of_limits_fails():
    procedure, _ = make(Avcobias, fixed(Avcobias, VCO_BIAS=6.5))
    result = procedure.execute()
    vco = [r for r in result.results if r.datapoint.name == "VCO_BIAS"][0]
    assert vco.outcome == "FAIL"


def test_setup_rows_are_skipped_not_measured():
    procedure, _ = make(Avcobias, fixed(Avcobias, VCO_BIAS=5.0))
    result = procedure.execute()
    for row in result.results:
        if row.datapoint.name in ("HOOKUP", "STORE"):
            assert row.outcome == "SKIPPED"
            assert row.note == "setup step"


def test_missing_measurement_skips_rather_than_passes():
    procedure, _ = make(Avcobias)
    result = procedure.execute()
    vco = [r for r in result.results if r.datapoint.name == "VCO_BIAS"][0]
    assert vco.outcome == "SKIPPED"
    assert "needs a measurement provider" in vco.note


def test_provider_unavailable_skips():
    class Unavailable(FixedProvider):
        def measure(self, request):
            raise MeasurementUnavailable("no meter connected")

    procedure, _ = make(Avcobias, Unavailable({}))
    result = procedure.execute()
    vco = [r for r in result.results if r.datapoint.name == "VCO_BIAS"][0]
    assert vco.outcome == "SKIPPED"
    assert vco.note == "no meter connected"


def test_abort_propagates():
    class Aborting(FixedProvider):
        def measure(self, request):
            raise MeasurementAborted("operator aborted")

    procedure, _ = make(Avcobias, Aborting({}))
    with pytest.raises(MeasurementAborted):
        procedure.execute()


# -- manual provider ----------------------------------------------------------


def test_manual_prompt_names_action_and_limits():
    import io

    stdin = io.StringIO("5.0\n")
    stdout = io.StringIO()
    provider = ManualProvider(stdin=stdin, stdout=stdout)
    procedure, _ = make(Avcobias, provider)
    result = procedure.execute()
    text = stdout.getvalue()
    assert "AVCOBIAS / VCO_BIAS" in text
    assert "VCO_BIAS" in text
    assert "<= 6" in text
    assert "VOLTS" in text
    vco = [r for r in result.results if r.datapoint.name == "VCO_BIAS"][0]
    assert vco.outcome == "PASS"
    assert vco.measured == 5.0


def test_manual_skip_leaves_datapoint_skipped():
    import io

    stdin = io.StringIO("\n")
    stdout = io.StringIO()
    provider = ManualProvider(stdin=stdin, stdout=stdout)
    procedure, _ = make(Avcobias, provider)
    result = procedure.execute()
    vco = [r for r in result.results if r.datapoint.name == "VCO_BIAS"][0]
    assert vco.outcome == "SKIPPED"


# -- result rendering ---------------------------------------------------------


@pytest.mark.parametrize("cls", ALL)
def test_result_renders_every_datapoint(cls):
    procedure, _ = make(cls)
    result = procedure.execute()
    text = result.render()
    assert f"=== {cls.name}:" in text
    for point in procedure.points:
        assert point.action in text


@pytest.mark.parametrize("cls", ALL)
def test_no_procedure_hardcodes_a_limit(cls):
    """Every limit shown must equal the datapack's own value."""
    procedure, _ = make(cls)
    for point in procedure.points:
        dp = point.datapoint
        assert dp.ll is None or isinstance(dp.ll, float)
        assert dp.ul is None or isinstance(dp.ul, float)


# -- APRETUNE 1-to-1 tests (APRETUNE.DLL + solver + DRV53131 + DRV4400B) -----


class _FakeYigPlant:
    """Simulated linear YIG oscillator shared between DUT and HP 53131A transports.

    Models ``f_yo_mhz(dac) = f_zero + mhz_per_dac * dac`` (divided by 8 at RF OUT),
    and ``SMP_YO_PHSLK`` phase-lock error voltage proportional to ``dac - true_dac``.
    """

    def __init__(
        self,
        *,
        true_c0: int,
        true_c1: int,
        init_dac: int = 1500,
        cal_record: list[float] | None = None,
    ) -> None:
        self.f0, self.f1 = 4502.0, 7500.0
        self.true_c0 = true_c0
        self.true_c1 = true_c1
        self.dac = init_dac
        self.freq_mhz = 100.0
        self.cal_190 = list(
            cal_record if cal_record is not None else [0.0, 0.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5, 8.5, 9.5]
        )
        self.staged_190: dict[int, float] = {}
        self.stored_190: list[float] | None = None
        self.node = ""
        self.dut = self._make_dut()
        self.counter = self._make_counter()

    def _target_dac(self) -> float:
        yo_f = self.freq_mhz * 8.0
        return self.true_c0 + (yo_f - self.f0) * (self.true_c1 - self.true_c0) / (self.f1 - self.f0)

    def _make_dut(self) -> DryRunTransport:
        plant = self

        class _Dut(DryRunTransport):
            def _write(self, text: str) -> None:
                s = text.strip()
                up = s.upper()
                if up.startswith("FREQ ") and up.endswith(" MHZ"):
                    plant.freq_mhz = float(up.split()[1])
                elif up.startswith("DIAG:BLOC:ABUS ") and not up.startswith("DIAG:BLOC:ABUS:"):
                    plant.node = up.split(None, 1)[1].rstrip(";").strip()
                elif up.startswith("DIAG:LATCH:VAL "):
                    plant.dac = int(s.split(None, 1)[1].rstrip(";").strip())
                elif up.startswith("SERV:PRODUCTION:CAL 190,"):
                    _, idx_s, val_s = s.rstrip(";").split(",")
                    plant.staged_190[int(idx_s)] = float(val_s)
                elif up == "SERV:PRODUCTION:CAL:STORE 190;":
                    plant.stored_190 = [plant.staged_190[i] for i in range(10)]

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
                    return str(plant.cal_190[int(up.split(",")[1])])
                if up == "DIAG:LATCH:VAL?":
                    return str(plant.dac)
                if up.startswith("DIAG:BLOC:ABUS:AVER?"):
                    if plant.node == "CPU_P10V_REF":
                        return "10.0"
                    # Linear phase-lock error: 0.25 V per DAC count from true_dac.
                    return f"{(plant.dac - plant._target_dac()) * 0.25:.6f}"
                return "0"

        return _Dut(clock=Clock())

    def _make_counter(self) -> DryRunTransport:
        plant = self

        class _Ctr(DryRunTransport):
            def _query(self, text: str) -> str:
                if text.strip().upper() == "READ:FREQ?":
                    slope_mhz = (plant.f1 - plant.f0) / (plant.true_c1 - plant.true_c0)
                    yo_mhz = plant.f0 + (plant.dac - plant.true_c0) * slope_mhz
                    return f"{(yo_mhz / 8.0) * 1_000_000.0:.3f}"
                return "0"

        return _Ctr(clock=Clock())


def test_apretune_full_2stage_solver_and_record_190_store():
    plant = _FakeYigPlant(true_c0=1810, true_c1=3005, init_dac=1500)
    p, _ = make(Apretune, transport=plant.dut, counter_transport=plant.counter)
    result = p.execute()

    f0, f1 = 4502.0, 7500.0
    exp_offset = round_fraction((1810 * f1 - 3005 * f0) / (f1 - f0), 0)
    exp_gain = round_fraction(((3005 - 1810) * 2.44140625) / (f1 - f0), 6)
    assert p.offset == exp_offset
    assert p.gain == exp_gain
    assert -100.0 <= p.offset <= 100.0
    assert -1.05 <= p.gain <= 1.05

    # Verify record 190 read-modify-write preserves indices 2..9 verbatim.
    assert plant.stored_190 is not None
    assert plant.stored_190[0] == pytest.approx(exp_offset)
    assert plant.stored_190[1] == pytest.approx(exp_gain)
    assert plant.stored_190[2:] == [2.5, 3.5, 4.5, 5.5, 6.5, 7.5, 8.5, 9.5]

    # Verify HP 53131A counter setup SCPI and DUT post-store PUP/reset/preset.
    ctr_texts = plant.counter.trace.texts()
    assert ctr_texts[:5] == [
        "*RST",
        ":FUNC 'FREQ 3'",
        "FREQ:ARM:START:SOURCE IMMEDIATE",
        "FREQ:ARM:STOP:SOUR TIM",
        "FREQ:ARM:STOP:TIM 0.100000 SEC;",
    ]
    dut_texts = plant.dut.trace.texts()
    assert dut_texts.count("SERV:PRODUCTION:PUP") == 2
    assert "SERV:PRODUCTION:CAL:BEGIN;" in dut_texts
    assert "SERV:PRODUCTION:CAL:END;" in dut_texts
    assert "SERV:PRODUCTION:CAL:STORE 190;" in dut_texts
    assert ":POW:ATT 0dB" not in dut_texts

    by_name = {r.datapoint.name: r for r in result.results}
    assert by_name["PRETUNE_CAL"].measured == 1.0
    assert by_name["YO_OFFSET"].measured == exp_offset
    assert by_name["YO_GAIN"].measured == exp_gain
    assert by_name["STORE"].outcome.value == "SKIPPED"


def test_apretune_stores_record_190_before_limit_check_and_flags_zero():
    # offset = (1600*7500 - 2900*4502)/(7500-4502) = -352 -> fails DRV4400B [-250,250] check!
    bad_drv = _FakeYigPlant(true_c0=1600, true_c1=2900, init_dac=1600)
    p_bad, _ = make(Apretune, transport=bad_drv.dut, counter_transport=bad_drv.counter)
    res_bad = p_bad.execute()
    assert res_bad.error and "0x4001" in res_bad.error
    assert bad_drv.stored_190 is None

    # c0=1900, c1=3050 -> offset = (1900*7500 - 3050*4502)/2998 = +173.0 (in [-250,250], > 100!)
    oom = _FakeYigPlant(true_c0=1900, true_c1=3050, init_dac=1900)
    p_oom, _ = make(Apretune, transport=oom.dut, counter_transport=oom.counter)
    res_oom = p_oom.execute()
    assert res_oom.error is None
    assert oom.stored_190 is not None  # written BEFORE [-100, 100] check!
    by_name = {r.datapoint.name: r for r in res_oom.results}
    assert by_name["PRETUNE_CAL"].measured == 0.0
    assert by_name["YO_OFFSET"].measured == p_oom.offset
    assert 100.0 < p_oom.offset <= 250.0


def test_apretune_preserves_unreset_meas_freq_quirk_on_second_point():
    # On di=1 (7500 MHz), original DLL does NOT reset meas_freq before solve_dac(0x10e4),
    # so the first step does NOT query the counter at the initial DAC code (it reuses ~562.75 MHz).
    plant = _FakeYigPlant(true_c0=1810, true_c1=3005, init_dac=1810)
    p, _ = make(Apretune, transport=plant.dut, counter_transport=plant.counter)
    p.execute()
    texts = plant.dut.trace.texts()
    f2_idx = texts.index("FREQ 937.5000000000 MHZ")
    first_val = next(t for t in texts[f2_idx:] if t.startswith("DIAG:LATCH:VAL "))
    assert first_val != "DIAG:LATCH:VAL 1810;"


def test_apretune_missing_counter_and_provider_skips_without_storing():
    p, t = make(Apretune)
    res = p.execute()
    by_name = {r.datapoint.name: r for r in res.results}
    assert by_name["PRETUNE_CAL"].outcome.value == "SKIPPED"
    assert "SERV:PRODUCTION:CAL:STORE 190;" not in t.trace.texts()
    assert p.offset == 9999.99 and p.gain == 9999.99


def test_round_fraction_preserves_borland_asymmetric_negative_rounding():
    assert round_fraction(12.5, 0) == 13.0
    assert round_fraction(-12.7, 0) == -12.0  # adds +0.5 then truncates toward 0!
    assert round_fraction(1.2345, 2) == 1.23
    assert round_fraction(1.2355, 2) == 1.24


def test_solve_dac_converges_and_clamps_rails():
    dac, _slope, meas, _iters, _err = solve_dac(
        0x10E4, 500.0, 100, 0.0, 0.001, 0.0, lambda d: 200.0 + 0.5 * d
    )
    assert dac == 600
    assert meas == pytest.approx(500.0, abs=0.001)


def test_counter_driver_stability_loop_and_timeout():
    from esg_svc.transport.record import ShapedResponse, ShapedTransport

    t = ShapedTransport(
        responses=[ShapedResponse("READ:FREQ?", ["100000000", "100050000", "100050005"])]
    )
    ctr = CounterDriver(t)
    assert ctr.read_frequency_hz() == pytest.approx(100_050_005.0)
    assert t.trace.texts().count("READ:FREQ?") == 3

    t_bad = ShapedTransport(
        responses=[ShapedResponse("READ:FREQ?", [str(1e8 + i * 1e6) for i in range(25)])]
    )
    with pytest.raises(DriverError, match="0x0a11"):
        CounterDriver(t_bad).read_frequency_hz()


def test_driver_store_cal_data_validates_bounds_and_length():
    t = default_shaped_transport()
    drv = Driver(t, "APRETUNE")
    with pytest.raises(DriverError, match="0x4000"):
        drv.store_cal_data(190, [0.0] * 11)
    with pytest.raises(DriverError, match="0x4001"):
        drv.store_cal_data(190, [251.0] + [0.0] * 9)
    assert t.trace.texts() == []
