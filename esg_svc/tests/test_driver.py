"""Tests for the DRV4400B driver port.

Each test asserts the exact bytes the original driver would send, including
its formatting quirks.  The expected strings are copied from the format
strings in DRV4400B.dll, not from documentation.
"""

from __future__ import annotations

import pytest

from esg_svc.driver import Driver
from esg_svc.transport.base import DryRunTransport


@pytest.fixture
def drv():
    t = DryRunTransport()
    return Driver(t), t


def test_zero_attenuator_has_no_space_before_unit(drv):
    d, t = drv
    d.zero_attenuator()
    assert t.trace.texts() == [":POW:ATT 0dB"]


def test_coupling_appends_token_after_trailing_space(drv):
    d, t = drv
    d.coupling("DC")
    assert t.trace.texts() == [":COUP DC"]


def test_coupling_ac(drv):
    d, t = drv
    d.coupling("AC")
    assert t.trace.texts() == [":COUP AC"]


def test_identify_is_a_query(drv):
    d, t = drv
    d.identify()
    assert t.trace.texts() == ["*IDN?"]
    assert t.trace.entries[0].direction.value == "query"


def test_reset_is_lower_case(drv):
    d, t = drv
    d.reset()
    assert t.trace.texts() == ["*rst"]


def test_amplitude_has_space_before_unit(drv):
    d, t = drv
    d.amplitude(-10.0, "dBm")
    assert t.trace.texts() == [":POWER:AMPL -10 dBm"]


def test_mod_deviation_has_no_space_before_unit(drv):
    d, t = drv
    d.mod_deviation("FM1", 2.5, "kHz")
    assert t.trace.texts() == [":SOUR:FM1:DEV 2.5kHz"]


def test_mod_rate_has_no_space_before_unit(drv):
    d, t = drv
    d.mod_rate("AM1", 1.0, "kHz")
    assert t.trace.texts() == [":SOUR:AM1:INT:FREQ 1kHz"]


def test_mod_depth_has_space_before_unit(drv):
    d, t = drv
    d.mod_depth("AM1", 30.0, "PCT")
    assert t.trace.texts() == [":SOUR:AM1:DEPT 30 PCT"]


def test_mod_state_uses_numeric_flag(drv):
    d, t = drv
    d.mod_state("FM1", True)
    d.mod_state("FM1", False)
    assert t.trace.texts() == [":SOUR:FM1:STAT 1", ":SOUR:FM1:STAT 0"]


def test_dm_state_uses_state_keyword(drv):
    d, t = drv
    d.dm_state(True)
    assert t.trace.texts() == [":SOUR:DM:STATE 1"]


def test_dm_state_token_uses_stat_keyword(drv):
    d, t = drv
    d.dm_state_token("ON")
    assert t.trace.texts() == [":SOUR:DM:STAT ON"]


def test_status_questionable_freq(drv):
    d, t = drv
    d.status_questionable("FREQ", "EVENT?")
    assert t.trace.texts() == [":STAT:QUES:FREQ:EVENT?"]


def test_every_command_carries_a_source(drv):
    d, t = drv
    d.zero_attenuator()
    d.coupling("DC")
    d.identify()
    d.reset()
    d.amplitude(0.0, "dBm")
    d.mod_deviation("FM1", 1.0, "kHz")
    d.mod_rate("AM1", 1.0, "kHz")
    d.mod_depth("AM1", 10.0, "PCT")
    d.mod_state("FM1", True)
    d.mod_source("FM1", "INT")
    d.dm_state(True)
    d.dm_source("INT")
    d.dm_state_token("ON")
    d.dm_int1_format("NORM")
    d.output_mod_state(True)
    d.lfo_state("ON")
    d.status_operation("COND?")
    d.status_questionable("FREQ", "EVENT?")
    d.status_preset()
    d.status_questionable_generic("COND?")
    d.burst_state_on()
    d.pulse("WIDT", " 1us")
    d.pulse_fast("RISE", " 1us")
    d.preset_type_normal()
    d.power_on_type_preset()
    d.operation_complete()
    d.radio("GSM", "STATE", " ON")
    d.radio_single("GSM", "ON")
    d.am1("SOUR", " INT")
    for entry in t.trace.entries:
        assert entry.source, f"{entry.text!r} has no source"


def test_no_command_is_uppercased_or_reformatted(drv):
    """The driver's own casing must survive: *rst is lower case."""
    d, t = drv
    d.reset()
    assert t.trace.texts()[0] == "*rst"
    assert t.trace.texts()[0] != "*RST"


# -- calibration DAC access ---------------------------------------------------


def test_dac_select_quotes_name_and_terminates():
    t = DryRunTransport()
    Driver(t).dac_select("ALC REF DAC")
    assert t.trace.texts() == ['DIAG:LATCH:SEL "ALC REF DAC";']


def test_dac_write_is_integer():
    t = DryRunTransport()
    Driver(t).dac_write(-12)
    assert t.trace.texts() == ["DIAG:LATCH:VAL -12;"]


def test_dac_set_is_select_then_value():
    t = DryRunTransport()
    Driver(t).dac_set("QUAD DAC", 2047)
    assert t.trace.texts() == [
        'DIAG:LATCH:SEL "QUAD DAC";',
        "DIAG:LATCH:VAL 2047;",
    ]


def test_dac_read_path_omits_semicolon():
    t = DryRunTransport({"DIAG:LATCH:VAL?": "1024"})
    driver = Driver(t)
    driver.dac_select_read("QUAD DAC")
    value = driver.dac_read()
    assert t.trace.texts() == ['DIAG:LATCH:SEL "QUAD DAC"', "DIAG:LATCH:VAL?"]
    assert value == "1024"


def test_dac_get_returns_value():
    t = DryRunTransport({"DIAG:LATCH:VAL?": "512"})
    assert Driver(t).dac_get("I GAIN DAC") == "512"


def test_dac_commands_carry_sources():
    t = DryRunTransport({"DIAG:LATCH:VAL?": "0"})
    driver = Driver(t)
    driver.dac_set("QUAD DAC", 1)
    driver.dac_get("QUAD DAC")
    for entry in t.trace:
        assert entry.source and entry.source.startswith("test_lib.dll"), entry.text


def test_system_error_queries():
    t = DryRunTransport({"SYST:ERR?": "0,\"No error\""})
    assert Driver(t).system_error() == '0,"No error"'
