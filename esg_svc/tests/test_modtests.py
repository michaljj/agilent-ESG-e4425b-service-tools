"""Tests for the ten modulation tests.

All ten share :class:`~esg_svc.procedures.modtest.ModTest`, so the shared
behaviour is tested once and each subclass is checked for its declaration.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from esg_svc.datapacks.parser import load, parse_text
from esg_svc.procedures.modtest import (
    CAL_NAMES,
    ETE_COMMANDS,
    LOW_VERNIER_MESSAGE,
    SETUP_NAMES,
    Kind,
    ModTest,
    classify,
)
from esg_svc.procedures.modtests import (
    Pamaccy,
    Pamdist,
    Pamfrsp,
    Pdcfm,
    Pfmaccy,
    Pfmdist,
    Pfmfrsp,
    Ppmaccy,
    Ppmdis,
    Ppmfrsp,
)
from esg_svc.providers.base import FixedProvider, MeasurementProvider
from esg_svc.transport.base import DryRunTransport

DP = Path(__file__).resolve().parents[2] / "HP_SVC" / "ESG_APDP" / "DP"

#: (class, datapack, expected datapoint count, expected measured count)
CASES = [
    (Pfmaccy, "pfmaccy.000", 14, 12),
    (Pfmdist, "pfmdist.017", 16, 14),
    (Pamaccy, "pamaccy.014", 20, 16),
    (Pamdist, "pamdist.014", 17, 13),
    (Ppmaccy, "ppmaccy.000", 25, 23),
    (Ppmdis, "ppmdis.017", 8, 6),
    (Pfmfrsp, "pfmfrsp.000", 39, 37),
    (Pamfrsp, "pamfrsp.014", 13, 10),
    (Ppmfrsp, "ppmfrsp.000", 26, 24),
    (Pdcfm, "pdcfm.014", 26, 12),
]


def fixed(value: float) -> FixedProvider:
    class _All(FixedProvider):
        def measure(self, request):
            self.requests.append(request)
            return value

    return _All({})


def make(cls, datapack_name, provider=None):
    datapack = load(os.path.join(DP, datapack_name))
    t = DryRunTransport()
    return cls(datapack, t, provider), t, datapack


# -- shared classification ----------------------------------------------------


def test_setup_names_are_lowercase():
    assert all(n == n.lower() for n in SETUP_NAMES)


def test_cal_names_are_lowercase():
    assert all(n == n.lower() for n in CAL_NAMES)


def test_classify_setup():
    assert classify("FM_ACC_HKUP") is Kind.SETUP
    assert classify("STORE") is Kind.SETUP
    assert classify("AM_BW_1") is Kind.SETUP
    assert classify("AM_ACC_1") is Kind.SETUP


def test_classify_setup_by_missing_limits():
    """A row with no limits is a setup row even if its name is unknown."""
    from esg_svc.datapacks.parser import Datapoint

    dp = Datapoint(
        index=99, name="SOMETHING_NEW", args=(), ll=None, ul=None,
        units=None, prt=None, rdc=None, option=None, raw="",
    )
    assert classify("SOMETHING_NEW", dp) is Kind.SETUP


def test_classify_cal():
    assert classify("CAL_DCFM") is Kind.CAL


def test_classify_meas():
    assert classify("ACC") is Kind.MEAS
    assert classify("DIS") is Kind.MEAS
    assert classify("FLAT") is Kind.MEAS
    assert classify("MEAS") is Kind.MEAS


def test_ete_commands_recorded_for_pfmfrsp():
    assert ETE_COMMANDS["PFMFRSP"] == (":FREQ 1 KHZ", ":SOUR:", ":FREQ ")


def test_low_vernier_message_is_verbatim():
    assert LOW_VERNIER_MESSAGE == (
        "Low vernier datapoint is not supported by the test."
    )


# -- per-class declarations ---------------------------------------------------


@pytest.mark.parametrize("cls,datapack_name,count,measured", CASES)
def test_datapoint_count(cls, datapack_name, count, measured):
    p, _, _ = make(cls, datapack_name)
    assert len(p.points) == count


@pytest.mark.parametrize("cls,datapack_name,count,measured", CASES)
def test_measured_count(cls, datapack_name, count, measured):
    p, _, _ = make(cls, datapack_name, fixed(1.0))
    result = p.run()
    assert len([r for r in result.results if r.measured is not None]) == measured


@pytest.mark.parametrize("cls,datapack_name,count,measured", CASES)
def test_setup_preamble(cls, datapack_name, count, measured):
    p, t, _ = make(cls, datapack_name)
    p.setup()
    texts = t.trace.texts()
    assert texts[:2] == [":POW:ATT 0dB", ":COUP DC"]


@pytest.mark.parametrize("cls,datapack_name,count,measured", CASES)
def test_setup_commands_carry_sources(cls, datapack_name, count, measured):
    p, t, _ = make(cls, datapack_name)
    p.setup()
    for entry in t.trace:
        assert entry.source, entry.text


@pytest.mark.parametrize("cls,datapack_name,count,measured", CASES)
def test_run_without_provider_skips(cls, datapack_name, count, measured):
    p, _, _ = make(cls, datapack_name)
    result = p.run()
    assert result.passed_count == 0
    assert result.failed_count == 0
    assert all(r.outcome.value == "SKIPPED" for r in result.results)


@pytest.mark.parametrize("cls,datapack_name,count,measured", CASES)
def test_limits_come_from_datapack(cls, datapack_name, count, measured):
    p, _, _ = make(cls, datapack_name)
    for point in p.points:
        if point.kind is Kind.MEAS:
            assert point.datapoint.ll is not None or point.datapoint.ul is not None


# -- PDCFM extra commands -----------------------------------------------------


def test_pdcfm_sends_extra_dut_commands():
    p, t, _ = make(Pdcfm, "pdcfm.014")
    p.setup()
    assert t.trace.texts() == [
        ":POW:ATT 0dB",
        ":COUP DC",
        ":FM:EXT:COUP DC",
        ":FM:STATE ON",
    ]


def test_pdcfm_extra_commands_cite_pdcfm_dll():
    p, t, _ = make(Pdcfm, "pdcfm.014")
    p.setup()
    sources = [e.source for e in t.trace]
    assert sources[2] == "PDCFM.DLL 0001:1664"
    assert sources[3] == "PDCFM.DLL 0001:1676"


def test_other_mod_tests_send_no_extra_commands():
    for cls, datapack_name, _, _ in CASES:
        if cls is Pdcfm:
            continue
        p, t, _ = make(cls, datapack_name)
        p.setup()
        assert t.trace.texts() == [":POW:ATT 0dB", ":COUP DC"], cls.__name__


# -- low-vernier guard --------------------------------------------------------


def test_pamaccy_rejects_low_vernier():
    datapack = load(os.path.join(DP, "pamaccy.014"))
    text = datapack.path.read_text(encoding="latin-1")
    broken = text.replace("ACC;HI;200;30", "ACC;LO;200;30", 1)
    bad = parse_text(broken, datapack.path)
    with pytest.raises(ValueError, match="Low vernier datapoint"):
        Pamaccy(bad, DryRunTransport())


def test_pamdist_rejects_low_vernier():
    datapack = load(os.path.join(DP, "pamdist.014"))
    text = datapack.path.read_text(encoding="latin-1")
    broken = text.replace("DIS;HI;.501", "DIS;LO;.501", 1)
    bad = parse_text(broken, datapack.path)
    with pytest.raises(ValueError, match="Low vernier datapoint"):
        Pamdist(bad, DryRunTransport())


def test_guard_is_off_for_tests_without_it():
    for cls in (Pfmaccy, Pfmdist, Ppmaccy, Ppmdis, Pfmfrsp, Pamfrsp, Ppmfrsp, Pdcfm):
        assert cls.low_vernier_guard is False, cls.__name__


# -- measurement request contents ---------------------------------------------


def test_request_carries_datapack_columns():
    p, _, _ = make(Pamaccy, "pamaccy.014", fixed(30.0))
    p.run()
    request = p.provider.requests[0]
    assert request.procedure == "PAMACCY"
    assert request.setup["MEASUREMENT"] == "ACC"
    assert request.setup["VERNIER"] == "HI"
    assert request.setup["FREQ"] == "200"
    assert request.setup["DEV"] == "30"


def test_request_omits_zero_placeholders():
    p, _, _ = make(Pdcfm, "pdcfm.014", fixed(0.05))
    p.run()
    request = p.provider.requests[0]
    assert "0" not in request.setup.values()


def test_cal_row_is_not_measured():
    p, _, _ = make(Pdcfm, "pdcfm.014", fixed(0.05))
    result = p.run()
    cal = [r for r in result.results if r.datapoint.name == "CAL_DCFM"]
    assert cal
    assert cal[0].outcome.value == "SKIPPED"
    assert cal[0].note == "calibration step"


class TestPerDatapointCoupling:
    """Three flatness tests change coupling per datapoint; forty-three do not.

    ``pfmfrsp.000`` lists ``AC``, ``DC`` and ``NA``; ``pamfrsp.014`` lists ``AC``;
    ``ppmfrsp.000`` lists ``AC`` and ``DC``.  The setup preamble sends ``:COUP DC``
    once for every modulation procedure, so a ``DC`` row needs no write and a run
    of identical tokens needs only the first one.  Sending per row would put
    dozens of writes on the wire that the original never made.
    """

    @staticmethod
    def _couplings(name):
        from esg_svc.datapacks.parser import load
        from esg_svc.procedures import REGISTRY
        from esg_svc.transport.base import DryRunTransport

        cls = REGISTRY[name]
        transport = DryRunTransport()
        cls(load(DP / cls.datapack_name), transport, AnyValue(1.0)).execute()
        return [x for x in transport.trace.texts() if x.startswith(":COUP")]

    def test_the_three_flatness_tests_declare_a_coupling_column(self):
        from esg_svc.datapacks.parser import load
        from esg_svc.procedures import REGISTRY

        for name in ("PFMFRSP", "PAMFRSP", "PPMFRSP"):
            cls = REGISTRY[name]
            keys = {c.key for c in load(DP / cls.datapack_name).block.columns}
            assert "COUP" in keys, name
        # And no other modulation test does.
        for name in (
            "PFMACCY", "PFMDIST", "PAMACCY", "PAMDIST", "PPMACCY", "PPMDIS", "PDCFM"
        ):
            cls = REGISTRY[name]
            keys = {c.key for c in load(DP / cls.datapack_name).block.columns}
            assert "COUP" not in keys, name

    def test_a_run_of_identical_tokens_is_sent_once(self):
        # pamfrsp.014 is all AC after the header, so exactly one change is needed.
        assert self._couplings("PAMFRSP") == [":COUP DC", ":COUP AC"]

    def test_alternating_tokens_are_sent_on_each_change(self):
        for name in ("PFMFRSP", "PPMFRSP"):
            coups = self._couplings(name)
            assert coups[0] == ":COUP DC"
            # Every consecutive pair differs, which is what "on change" means.
            assert all(a != b for a, b in zip(coups, coups[1:])), (name, coups)
            assert ":COUP AC" in coups and ":COUP DC" in coups

    def test_na_is_never_sent_as_a_token(self):
        for name in ("PFMFRSP", "PPMFRSP"):
            assert ":COUP NA" not in self._couplings(name)

    def test_a_procedure_without_the_column_sends_dc_once(self):
        assert self._couplings("PFMACCY") == [":COUP DC"]


class AnyValue(MeasurementProvider):
    """Answer every datapoint with the same value.

    The coupling tests care about the command stream, not the verdicts, so the
    value only has to be numeric.
    """

    name = "any"

    def __init__(self, value: float) -> None:
        self.value = value

    def measure(self, request):  # noqa: ANN001 - protocol shape
        return self.value
