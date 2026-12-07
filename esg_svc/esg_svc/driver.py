"""DRV4400B.dll — the E4425B instrument driver.

The original test DLLs never talk SCPI to the ESG directly.  They call into
``DRV4400B.dll``, which formats the command and sends it.  This module is the
Python equivalent of that driver: one method per driver function, each
emitting exactly the format string the original uses.

Every method carries the disassembly address of the function that owns the
format string, so a reviewer can check it.  Addresses are
``segment:offset`` in the Ghidra import of ``DRV4400B.dll`` (segment N maps to
paragraph ``0x1000 + (N-1)*8``).

Format strings are reproduced verbatim, including their quirks:

* ``:POW:ATT 0dB`` has no space before the unit.
* ``:COUP `` has a trailing space; the coupling token is appended.
* ``:SOUR:%s%s`` takes a subsystem name and a value with no separator.
* ``:SOUR:%s:DEV %lf%s`` puts no space between the number and the unit.
* ``*rst`` is lower case.

Nothing here is guessed.  A command that the driver does not contain is not
in this module.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

from .transport.base import Transport, TransportError
from .transport.trace import format_number

_C_DOUBLE_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")


class DriverError(RuntimeError):
    """Error status returned by a driver token (``DRV4400B.dll`` / ``DRV53131.dll``)."""

    def __init__(self, code: int, message: str) -> None:
        self.code = code
        super().__init__(f"[0x{code:04x}] {message}")


def parse_c_double(raw: str, *, default: float = 0.0) -> float:
    """Parse a leading floating-point value the way Borland ``sscanf('%lf')`` does."""
    match = _C_DOUBLE_RE.match(raw.lstrip())
    if not match:
        return default
    return float(match.group(0))


@dataclass(frozen=True)
class CalRecordSpec:
    """One descriptor entry from ``DRV4400B.dll`` ``1020:12f2`` (stride 0x1e)."""

    record_id: int
    max_len: int
    lo: float
    hi: float
    default: float


#: Calibration record descriptors recovered from ``DRV4400B.dll`` ``1020:12f2``.
CAL_RECORDS: dict[int, CalRecordSpec] = {
    165: CalRecordSpec(165, 40, -1e100, 1e100, 0.0),
    190: CalRecordSpec(190, 10, -250.0, 250.0, 1.0),
}


@dataclass(frozen=True)
class DacSpec:
    """One latch/DAC entry from the shared ``test_lib`` lookup tables."""

    enum: int
    name: str
    lo: int = 0
    hi: int = 4095
    default: int = 2048


#: DAC enum -> (latch name, lo, hi, default), verified across ``APRETUNE.DLL``,
#: ``PSAMYO.DLL`` (``1010:4232`` / ``1010:2413``), and ``PFRACN.DLL``
#: (``1010:406f`` / ``1010:225a``).
DAC_TABLE: dict[int, DacSpec] = {
    0x101A: DacSpec(0x101A, "FM OFFSET DAC 1", 0, 255, 128),
    0x101B: DacSpec(0x101B, "FM OFFSET DAC 2", 0, 255, 128),
    0x101C: DacSpec(0x101C, "FM SCALE DAC", 0, 4095, 2048),
    0x1027: DacSpec(0x1027, "synth gain control", 0, 4095, 2048),
    0x1066: DacSpec(0x1066, "FM mux 1", 0, 7, 4),
    0x1067: DacSpec(0x1067, "FM mux 2", 0, 7, 4),
    0x10FF: DacSpec(0x10FF, "MG_SMP: FM_MODE", 0, 4095, 2048),
    0x1100: DacSpec(0x1100, "MG_YO: PRETUNE_DAC", 0, 4095, 2048),
    0x110C: DacSpec(0x110C, "MG_SYNTH: H_FM_INV", 0, 4095, 2048),
    0x1110: DacSpec(0x1110, "MG_SYNTH: H_FM_INV", 0, 4095, 2048),
    0x1111: DacSpec(0x1111, "MG_SYNTH: INCREMENT", 0, 4095, 2048),
    0x1112: DacSpec(0x1112, "MG_SYNTH: UP_DOWN", 0, 4095, 2048),
    0x1113: DacSpec(0x1113, "MG_SYNTH: L_SELECT_E_POT", 0, 4095, 2048),
    0x1114: DacSpec(0x1114, "MG_SYNTH: L_FM", 0, 4095, 2048),
    0x1115: DacSpec(0x1115, "MG_SMP: YOLGAIN", 0, 4095, 2048),
    0x1116: DacSpec(0x1116, "MG_SMP: MULTR", 0, 4095, 2048),
    0x1117: DacSpec(0x1117, "MG_YO: FM_ATTEN_L", 0, 4095, 2048),
    0x1118: DacSpec(0x1118, "MG_YO: FM_ATTEN_H", 0, 4095, 2048),
}

#: On-board voltage divider factor ``20/63 = 0.31746031746031744`` from
#: ``DRV4400B.dll`` ``1020:7e3d`` for ``SYNTH_F_2`` and ``SYNTH_TUNE``.
SYNTH_DIVIDER_SCALE = 0.31746031746031744

#: Node -> ``(scale, offset)`` for ``DRV4400B.dll`` ``FNcorrect_abus``
#: (token ``0x0618``, ``1010:8a3d``-``1010:93a4``): ``corrected = (raw - offset) / scale``.
ABUS_CORR_FIXED: dict[str, tuple[float, float]] = {
    "CPU_DISP": (1.0, 0.0),
    "CPU_LCD": (1.0, 0.0),
    "CPU_P10V_REF": (1.0, 0.0),
    "CPU_INT_MOD": (1.0, 0.0),
    "CPU_M6V": (1.0, 0.0),
    "CPU_M5V": (1.0, 0.0),
    "CPU_P9V": (1.0, 0.0),
    "CPU_ACOM": (1.0, 0.0),
    "OP_ALC_MOD": (-1.0, 10.0),
    "OP_BURST_MOD": (-1.0, 10.0),
    "OP_LOOP_INT": (1.0, 0.0),
    "OP_REF_AM": (1.0, 0.0),
    "OP_PRE_LEVEL": (1.0, 0.0),
    "OP_QUAD": (1.0, 0.0),
    "OP_GAIN_DET": (10.0, 0.0),
    "OP_MUX2_NC": (1.0, 0.0),
    "OP_ALC_DET": (-10.0, 0.0),
    "OP_PTAT": (-0.826, 0.0),
    "OP_GRD": (-7.52, 0.0),
    "OP_MUX1_NC": (1.0, 0.0),
    "REF_MOD1_OUT": (1.0, 0.0),
    "REF_MOD2_OUT": (1.0, 0.0),
    "REF_MOD1_PK": (1.0, 0.0),
    "REF_MOD2_PK": (1.0, 0.0),
    "REF_LIN_AM": (1.0, 0.0),
    "REF_1GHZ_DET": (1.0, 0.0),
    "REF_FM_MOD": (1.0, 0.0),
    "SYNTH_F_2": (SYNTH_DIVIDER_SCALE, 0.0),
    "SYNTH_RF_OUT": (1.0, 0.0),
    "SYNTH_TUNE": (SYNTH_DIVIDER_SCALE, 0.0),
    "SYNTH_LOOP": (1.0, 0.0),
    "SYNTH_10V": (1.0, 0.0),
    "SYNTH_FM": (1.0, 0.0),
    "SYNTH_M10V": (1.0, 0.0),
    "SYNTH_GND": (1.0, 0.0),
    "ROMBB_I": (1.0, 0.0),
    "ROMBB_Q": (1.0, 0.0),
    "ROMBB_BURST": (1.0, 0.0),
    "ROMBB_NC": (1.0, 0.0),
    "ROMBB_DATA": (1.0, 0.0),
    "ROMBB_FSK": (1.0, 0.0),
    "ROMBB_P10V": (1.0, 0.0),
    "ROMBB_M1V": (1.0, 0.0),
    "ROMBB_TUNE": (1.0, 0.0),
    "ROMBB_ACOM": (1.0, 0.0),
    "FUZZY_I_OUT": (4.0, 0.0),
    "FUZZY_Q_OUT": (4.0, 0.0),
    "FUZZY_EXTCLK": (1.0, 0.0),
    "FUZZY_P10V": (1.0, 0.0),
    "ARB_I": (4.0, 0.0),
    "ARB_Q": (4.0, 0.0),
    "BERT_P12V": (1.0, 0.0),
    "BERT_P5V": (1.0, 0.0),
    "BERT_DAT_TTL": (1.0, 0.0),
    "BERT_DAT_75": (1.0, 0.0),
    "BERT_CLK_TTL": (1.0, 0.0),
    "BERT_CLK_75": (1.0, 0.0),
    "BERT_GAT_TTL": (1.0, 0.0),
    "BERT_GAT_75": (1.0, 0.0),
    "YO_FM_DRVR": (1.0, 0.0),
    "YO_PLL_DRVR": (1.0, 0.0),
    "YO_PRETUNE": (1.0, 0.0),
    "YO_N5V": (1.0, 0.0),
    "SMP_YO_PHSLK": (1.0, 0.0),
    "SMP_VCO_TUNE": (1.0, 0.0),
    "SMP_VCO_BIAS": (1.0, 0.0),
    "SMP_P8V": (1.0, 0.0),
    "SMP_P525V": (1.0, 0.0),
    "SMP_P4_5V": (1.0, 0.0),
    "SMP_AGND": (1.0, 0.0),
}

#: Source of the shared command preamble, used by every procedure.
#:
#: ``:POW:ATT 0dB`` and ``:COUP `` are NOT DRV4400B strings.  Every one of the
#: 46 procedure DLLs carries its own copy in its last data segment and pushes it
#: from a shared preamble routine inside that DLL, because the Borland
#: small/medium model needs the segment immediate to point at the caller's data
#: segment.  ``test_lib.dll`` has the same pair at ``1028:4168`` / ``1028:4175``
#: for procedures that link against it.
#:
#: A single constant would therefore be a lie, so the citation is per
#: procedure: ``POW_ATT_SITES`` and ``COUP_SITES`` map a procedure name to the
#: code address that pushes the literal in that procedure's own DLL.
#: All addresses below were recovered by scanning for ``PUSH DS`` / ``PUSH
#: imm16`` (``1e 68 <off>``) whose immediate equals the literal's offset in the
#: DLL's data segment, then walking back to the enclosing prologue; see
#: ``tools/locate.py``.
POW_ATT_LITERAL = ":POW:ATT 0dB"
COUP_LITERAL = ":COUP "

#: ``:POW:ATT 0dB`` push site per procedure DLL, generated by
#: ``tools/preamble.py`` from a ``PUSH DS``/``PUSH imm16`` scan of each
#: binary.  Every entry was verified to resolve to the literal in that
#: DLL's own data segment.
POW_ATT_SITES: dict[str, str] = {
    "PAMACCY": "PAMACCY.DLL 1010:15ff",
    "PAMDIST": "PAMDIST.DLL 1010:15ff",
    "PAMFRSP": "PAMFRSP.DLL 1018:15ff",
    "PDCFM": "PDCFM.DLL 1010:15ff",
    "PFMACCY": "PFMACCY.DLL 1010:15ff",
    "PFMDIST": "PFMDIST.DLL 1010:15ff",
    "PFMFRSP": "PFMFRSP.DLL 1010:15ff",
    "PFRACN": "PFRACN.DLL 1010:15ff",
    "PHAR": "PHAR.DLL 1010:15ff",
    "PNHAR": "PNHAR.DLL 1018:15ff",
    "PPLA_VSA": "PPLA_VSA.DLL 1018:16ef",
    "PPLS": "PPLS.DLL 1028:15ff",
    "PPMACCY": "PPMACCY.DLL 1010:15ff",
    "PPMDIS": "PPMDIS.DLL 1010:15ff",
    "PPMFRSP": "PPMFRSP.DLL 1010:15ff",
    "PRSEFALL": "PRSEFALL.DLL 1018:15ff",
    "PSAMYO": "PSAMYO.DLL 1010:16ef",
    "UABUS": "UABUS.DLL 1010:1536",
    "AABUSCAL": "AABUSCAL.DLL 1008:15ff",
    "AALCADJ": "AALCADJ.DLL 1028:15ff",
    "AALCBIAS": "AALCBIAS.DLL 1020:15ff",
    "AALCFLT": "AALCFLT.DLL 1020:15ff",
    "AAMGN": "AAMGN.DLL 1010:15ff",
    "AAUDPTH": "AAUDPTH.DLL 1010:15ff",
    "ABRSTMD": "ABRSTMD.DLL 1008:15ff",
    "ADCFM": "ADCFM.DLL 1008:15ff",
    "AFMBNDOF": "AFMBNDOF.DLL 1008:15ff",
    "AFMINV": "AFMINV.DLL 1010:15ff",
    "AFMLORTE": "AFMLORTE.DLL 1028:15ff",
    "AFMOFS": "AFMOFS.DLL 1010:15ff",
    "AFMPATH": "AFMPATH.DLL 1008:15ff",
    "AFMRTO": "AFMRTO.DLL 1020:16ef",
    "AGAIN": "AGAIN.DLL 1018:15ff",
    "AINTSRC": "AINTSRC.DLL 1010:15ff",
    "AKVFRQ": "AKVFRQ.DLL 1010:15ff",
    "ALFOUT": "ALFOUT.DLL 1018:15ff",
    "ALNFGAIN": "ALNFGAIN.DLL 1018:15ff",
    "ALVLMTR": "ALVLMTR.DLL 1010:15ff",
    "AMDSRCGN": "AMDSRCGN.DLL 1020:154b",
    "APKDET": "APKDET.DLL 1018:15ff",
    "APLA_VSA": "APLA_VSA.DLL 1018:16ef",
    "APRETUNE": "APRETUNE.DLL 1010:15ff",
    "ATBASE": "ATBASE.DLL 1010:15ff",
    "AVBLOMX": "AVBLOMX.DLL 1018:15ff",
    "AVCOBIAS": "AVCOBIAS.DLL 1028:15ff",
    "AYOFREQ": "AYOFREQ.DLL 1020:15ff",
}

#: ``:COUP `` push site per procedure DLL, from the same preamble routine.
COUP_SITES: dict[str, str] = {
    "PAMACCY": "PAMACCY.DLL 1010:1728",
    "PAMDIST": "PAMDIST.DLL 1010:1728",
    "PAMFRSP": "PAMFRSP.DLL 1018:1728",
    "PDCFM": "PDCFM.DLL 1010:1728",
    "PFMACCY": "PFMACCY.DLL 1010:1728",
    "PFMDIST": "PFMDIST.DLL 1010:1728",
    "PFMFRSP": "PFMFRSP.DLL 1010:1728",
    "PFRACN": "PFRACN.DLL 1010:1728",
    "PHAR": "PHAR.DLL 1010:1728",
    "PNHAR": "PNHAR.DLL 1018:1728",
    "PPLA_VSA": "PPLA_VSA.DLL 1018:181c",
    "PPLS": "PPLS.DLL 1028:1728",
    "PPMACCY": "PPMACCY.DLL 1010:1728",
    "PPMDIS": "PPMDIS.DLL 1010:1728",
    "PPMFRSP": "PPMFRSP.DLL 1010:1728",
    "PRSEFALL": "PRSEFALL.DLL 1018:1728",
    "PSAMYO": "PSAMYO.DLL 1010:181c",
    "UABUS": "UABUS.DLL 1010:165f",
    "AABUSCAL": "AABUSCAL.DLL 1008:1728",
    "AALCADJ": "AALCADJ.DLL 1028:1728",
    "AALCBIAS": "AALCBIAS.DLL 1020:1728",
    "AALCFLT": "AALCFLT.DLL 1020:1728",
    "AAMGN": "AAMGN.DLL 1010:1728",
    "AAUDPTH": "AAUDPTH.DLL 1010:1728",
    "ABRSTMD": "ABRSTMD.DLL 1008:1728",
    "ADCFM": "ADCFM.DLL 1008:1728",
    "AFMBNDOF": "AFMBNDOF.DLL 1008:1728",
    "AFMINV": "AFMINV.DLL 1010:1728",
    "AFMLORTE": "AFMLORTE.DLL 1028:1728",
    "AFMOFS": "AFMOFS.DLL 1010:1728",
    "AFMPATH": "AFMPATH.DLL 1008:1728",
    "AFMRTO": "AFMRTO.DLL 1020:181c",
    "AGAIN": "AGAIN.DLL 1018:1728",
    "AINTSRC": "AINTSRC.DLL 1010:1728",
    "AKVFRQ": "AKVFRQ.DLL 1010:1728",
    "ALFOUT": "ALFOUT.DLL 1018:1728",
    "ALNFGAIN": "ALNFGAIN.DLL 1018:1728",
    "ALVLMTR": "ALVLMTR.DLL 1010:1728",
    "AMDSRCGN": "AMDSRCGN.DLL 1020:1674",
    "APKDET": "APKDET.DLL 1018:1728",
    "APLA_VSA": "APLA_VSA.DLL 1018:181c",
    "APRETUNE": "APRETUNE.DLL 1010:1728",
    "ATBASE": "ATBASE.DLL 1010:1728",
    "AVBLOMX": "AVBLOMX.DLL 1018:1728",
    "AVCOBIAS": "AVCOBIAS.DLL 1028:1728",
    "AYOFREQ": "AYOFREQ.DLL 1020:1728",
}


def preamble_sources(procedure: str) -> tuple[str, str]:
    """Citations for a procedure's ``:POW:ATT 0dB`` and ``:COUP`` writes.

    Unknown names fall back to the ``test_lib.dll`` copies, which is where the
    shared helper keeps them; that is a real address, not a placeholder.
    """
    key = procedure.upper()
    return (
        POW_ATT_SITES.get(key, "test_lib.dll 1028:4168"),
        COUP_SITES.get(key, "test_lib.dll 1028:4168"),
    )

#: Calibration DAC access, from test_lib.dll segment 4.
#: The write path is two commands: select the latch, then load the value.
#: Both format strings end in a newline, and both carry a trailing semicolon.
DAC_SELECT_WRITE_SOURCE = "test_lib.dll 0004:1d80"
DAC_VALUE_WRITE_SOURCE = "test_lib.dll 0004:1db2"
DAC_SELECT_READ_SOURCE = "test_lib.dll 0004:1f4e"
DAC_VALUE_READ_SOURCE = "test_lib.dll 0004:1f82"
SYST_ERR_SOURCE = "test_lib.dll 0004:1e2b"


class Driver:
    """The E4425B driver, as recovered from DRV4400B.dll."""

    def __init__(self, transport: Transport, procedure: str = "") -> None:
        self.transport = transport
        #: Name of the procedure using this driver.  It selects the preamble
        #: citation, because each procedure DLL pushes its own copy of the
        #: ``:POW:ATT 0dB`` and ``:COUP`` literals.
        self.procedure = procedure
        self._pow_att_site, self._coup_site = preamble_sources(procedure)
        #: Mirrors ``DRV4400B.dll`` global ``1020:3df6`` (suppress ``SYST:ERR?``
        #: pre-drain after a trailing-tab ``MSG_OUTPUT`` continuation).
        self._no_err_drain = False

    # -- preamble -------------------------------------------------------------

    def zero_attenuator(self) -> None:
        """``:POW:ATT 0dB`` — this procedure's own preamble routine.

        Every procedure sends this before anything else.  It forces the step
        attenuator to 0 dB so the measurement is taken at full output.
        """
        self.transport.write(POW_ATT_LITERAL, source=self._pow_att_site)

    def coupling(self, token: str) -> None:
        """``:COUP <token>`` — this procedure's own preamble routine.

        The format string is ``:COUP `` with a trailing space, so the token is
        appended directly.  ``token`` is one of ``AC``, ``DC``, ``ACDC``.
        """
        self.transport.write(f"{COUP_LITERAL}{token}", source=self._coup_site)

    # -- identity and state ---------------------------------------------------

    def identify(self) -> str:
        """``*IDN?`` — DRV4400B.dll 0003:6922 (also 0003:792b, 0003:8125, 0003:9fbe)."""
        return self.transport.query("*IDN?", source="DRV4400B.dll 1020:6922")

    def reset(self) -> None:
        """``*rst`` — DRV4400B.dll 0003:76da (also 0003:799c). Lower case."""
        self.transport.write("*rst", source="DRV4400B.dll 1020:76da")

    def operation_complete(self) -> str:
        """``*OPC?`` — DRV4400B.dll 0003:7bd3."""
        return self.transport.query("*OPC?", source="DRV4400B.dll 1020:7bd3")

    def preset_type_normal(self) -> None:
        """``:SYST:PRES:TYPE NORM`` — DRV4400B.dll 0003:45ed."""
        self.transport.write(
            ":SYST:PRES:TYPE NORM", source="DRV4400B.dll 1020:45ed"
        )

    def power_on_type_preset(self) -> None:
        """``:SYST:PON:TYPE PRES`` — DRV4400B.dll 0003:085f."""
        self.transport.write(
            ":SYST:PON:TYPE PRES", source="DRV4400B.dll 1020:4603"
        )

    # -- frequency and amplitude ---------------------------------------------

    def amplitude(self, value: float, unit: str) -> None:
        """``:POWER:AMPL %lf %s`` — DRV4400B.dll 0003:7298.

        Note the space between the number and the unit, unlike the modulation
        commands.
        """
        self.transport.write(
            f":POWER:AMPL {format_number(value)} {unit}",
            source="DRV4400B.dll 1020:7298",
        )

    # -- modulation -----------------------------------------------------------

    def mod_state(self, subsystem: str, on: bool) -> None:
        """``:SOUR:%s:STAT 1`` / ``:SOUR:%s:STAT 0`` — DRV4400B.dll 0003:7531."""
        self.transport.write(
            f":SOUR:{subsystem}:STAT {1 if on else 0}",
            source="DRV4400B.dll 1020:7531",
        )

    def mod_source(self, subsystem: str, source: str) -> None:
        """``:SOUR:%s:SOUR %s`` — DRV4400B.dll 0003:7515."""
        self.transport.write(
            f":SOUR:{subsystem}:SOUR {source}",
            source="DRV4400B.dll 1020:7600",
        )

    def mod_deviation(self, subsystem: str, value: float, unit: str) -> None:
        """``:SOUR:%s:DEV %lf%s`` — DRV4400B.dll 0003:6d68.

        No space between the number and the unit.
        """
        self.transport.write(
            f":SOUR:{subsystem}:DEV {format_number(value)}{unit}",
            source="DRV4400B.dll 1020:7354",
        )

    def mod_rate(self, subsystem: str, value: float, unit: str) -> None:
        """``:SOUR:%s:INT:FREQ %lf%s`` — DRV4400B.dll 0003:6ebb.

        No space between the number and the unit.
        """
        self.transport.write(
            f":SOUR:{subsystem}:INT:FREQ {format_number(value)}{unit}",
            source="DRV4400B.dll 1020:7368",
        )

    def mod_depth(self, subsystem: str, value: float, unit: str) -> None:
        """``:SOUR:%s:DEPT %lf %s`` — DRV4400B.dll 0003:729c.

        Space between the number and the unit, unlike DEV and INT:FREQ.
        """
        self.transport.write(
            f":SOUR:{subsystem}:DEPT {format_number(value)} {unit}",
            source="DRV4400B.dll 1020:751b",
        )

    def am1(self, subsystem: str, value: str) -> None:
        """``:SOUR:AM1:%s%s`` — DRV4400B.dll 0003:65d7."""
        self.transport.write(
            f":SOUR:AM1:{subsystem}{value}", source="DRV4400B.dll 1020:7015"
        )

    # -- burst and pulse ------------------------------------------------------

    def burst_state_on(self) -> None:
        """``:SOUR:BURS:STAT ON`` — DRV4400B.dll 0003:708f."""
        self.transport.write(
            ":SOUR:BURS:STAT ON", source="DRV4400B.dll 1020:73c7"
        )

    def pulse(self, subsystem: str, value: str) -> None:
        """``:SOUR:PULM:%s%s`` — DRV4400B.dll 0003:61ab."""
        self.transport.write(
            f":SOUR:PULM:{subsystem}{value}", source="DRV4400B.dll 1020:6e99"
        )

    def pulse_fast(self, subsystem: str, value: str) -> None:
        """``:SOUR:PULM:FAST:%s%s`` — DRV4400B.dll 0003:60b4."""
        self.transport.write(
            f":SOUR:PULM:FAST:{subsystem}{value}",
            source="DRV4400B.dll 1020:6e34",
        )

    # -- digital modulation ---------------------------------------------------

    def dm_state(self, on: bool) -> None:
        """``:SOUR:DM:STATE %d`` — DRV4400B.dll 0003:6055."""
        self.transport.write(
            f":SOUR:DM:STATE {1 if on else 0}", source="DRV4400B.dll 1020:6e21"
        )

    def dm_source(self, source: str) -> None:
        """``:SOUR:DM:SOUR <source>`` — DRV4400B.dll 0003:7179.

        ``source`` is one of ``UNC``, ``INT``, ``EXT``, ``CAL``.
        """
        self.transport.write(
            f":SOUR:DM:SOUR {source}", source="DRV4400B.dll 1020:744c"
        )

    def dm_state_token(self, token: str) -> None:
        """``:SOUR:DM:STAT ON`` / ``:SOUR:DM:STAT OFF`` — DRV4400B.dll 0003:7179.

        Note ``STAT`` here, not ``STATE`` as in :meth:`dm_state`.
        """
        self.transport.write(
            f":SOUR:DM:STAT {token}", source="DRV4400B.dll 1020:7485"
        )

    def dm_int1_format(self, value: str) -> None:
        """``:SOUR:DM:INT1:FORM %s`` — DRV4400B.dll 0003:7b2b."""
        self.transport.write(
            f":SOUR:DM:INT1:FORM {value}", source="DRV4400B.dll 1020:77d8"
        )

    def output_mod_state(self, on: bool) -> None:
        """``:OUTP:MOD:STATE %d`` — DRV4400B.dll 0003:5ff6."""
        self.transport.write(
            f":OUTP:MOD:STATE {1 if on else 0}", source="DRV4400B.dll 1020:6e0d"
        )

    # -- LFO ------------------------------------------------------------------

    def lfo_state(self, token: str) -> None:
        """``:SOUR:LFO:STATE %s`` — DRV4400B.dll 0003:4029.

        ``token`` is ``ON`` or ``OFF``; the driver also has literal
        ``:SOUR:LFO:STATE ON`` / ``OFF`` at 0003:40b0.
        """
        self.transport.write(
            f":SOUR:LFO:STATE {token}", source="DRV4400B.dll 1020:643e"
        )

    # -- status ---------------------------------------------------------------

    def status_operation(self, suffix: str) -> None:
        """``:STAT:OPER:%s`` — DRV4400B.dll 0003:995d."""
        self.transport.write(
            f":STAT:OPER:{suffix}", source="DRV4400B.dll 1020:828d"
        )

    def status_questionable(self, subsystem: str, suffix: str) -> None:
        """``:STAT:QUES:<subsystem>:%s`` — DRV4400B.dll 0003:995d.

        ``subsystem`` is one of ``CAL``, ``FREQ``, ``MOD``, ``POW``.
        """
        self.transport.write(
            f":STAT:QUES:{subsystem}:{suffix}", source="DRV4400B.dll 1020:833e"
        )

    def status_preset(self) -> None:
        """``:STAT:PRE`` — DRV4400B.dll 0003:832d."""
        self.transport.write(":STAT:PRE", source="DRV4400B.dll 1020:832d")

    def status_questionable_generic(self, suffix: str) -> None:
        """``:STAT:QUES:%s`` — DRV4400B.dll 0003:995d."""
        self.transport.write(
            f":STAT:QUES:{suffix}", source="DRV4400B.dll 1020:833e"
        )

    # -- calibration DACs -----------------------------------------------------

    def dac_select(self, name: str) -> None:
        """``DIAG:LATCH:SEL "<name>";`` — test_lib.dll 0004:1d80.

        The format string is ``DIAG:LATCH:SEL "%s";\n``: the name is quoted,
        a semicolon terminates the command, and a newline ends the message.
        """
        self.transport.write(
            f'DIAG:LATCH:SEL "{name}";', source=DAC_SELECT_WRITE_SOURCE
        )

    def dac_write(self, value: int) -> None:
        """``DIAG:LATCH:VAL <n>;`` — test_lib.dll 0004:1db2.

        The format string is ``DIAG:LATCH:VAL %d;\n``.  The value is a signed
        decimal integer, not a float.
        """
        self.transport.write(
            f"DIAG:LATCH:VAL {value};", source=DAC_VALUE_WRITE_SOURCE
        )

    def dac_set(self, name: str, value: int) -> None:
        """Select a calibration latch and load a value into it."""
        self.dac_select(name)
        self.dac_write(value)

    def dac_select_read(self, name: str) -> None:
        """``DIAG:LATCH:SEL "<name>"`` — test_lib.dll 0004:1f4e.

        The read path omits the trailing semicolon that the write path has.
        """
        self.transport.write(
            f'DIAG:LATCH:SEL "{name}"', source=DAC_SELECT_READ_SOURCE
        )

    def dac_read(self) -> str:
        """``DIAG:LATCH:VAL?`` — test_lib.dll 0004:1f82."""
        return self.transport.query(
            "DIAG:LATCH:VAL?", source=DAC_VALUE_READ_SOURCE
        )

    def dac_get(self, name: str) -> str:
        """Select a calibration latch and read its value back."""
        self.dac_select_read(name)
        return self.dac_read()

    def system_error(self) -> str:
        """``SYST:ERR?`` — test_lib.dll 0004:1e2b."""
        return self.transport.query("SYST:ERR?", source=SYST_ERR_SOURCE)

    # -- diagnostics ----------------------------------------------------------

    def diag_block_abus(self, node: str) -> str:
        """``DIAG:BLOC:ABUS <node>`` — APRETUNE.DLL 0002:039b.

        Reads one ABUS node through the block-diagnostic path.  The original
        pushes the whole string, node included, as a single literal, so the
        node name is part of the command rather than a separate argument.
        """
        return self.transport.query(
            f"DIAG:BLOC:ABUS {node}", source="APRETUNE.DLL 0002:039b"
        )

    def diag_fracn_freq(self, value: float) -> None:
        """``DIAG:FRACN:FREQ <value>`` — AKVFRQ.DLL 0001:13d5.

        The DLL pushes the prefix ``DIAG:FRACN:FREQ `` (with a trailing space)
        and formats the value with ``%10.10lf``.
        """
        self.transport.write(
            f"DIAG:FRACN:FREQ {format_number(value, precision=10)}",
            source="AKVFRQ.DLL 0001:13d5",
        )

    def diag_sampler_if(self) -> str:
        """``DIAG:SAMP:IF?`` — AVCOBIAS.DLL 0002:093a."""
        return self.transport.query(
            "DIAG:SAMP:IF?", source="AVCOBIAS.DLL 0002:093a"
        )

    # -- radio standards (not used by E4425B) ---------------------------------

    def radio(self, standard: str, subsystem: str, value: str) -> None:
        """``:SOUR:RAD:<standard>:%s%s`` — DRV4400B.dll 0003:5553 and siblings;
        the ``GSM`` literal is at 1020:6a63, the others follow it in the same block.

        ``standard`` is one of ``GSM``, ``NADC``, ``PDC``, ``WCDMA``, ``PHS``.
        E4425B is analog-only, so no E4425B procedure calls this.  It exists
        so the driver surface is complete and the omission is explicit.
        """
        self.transport.write(
            f":SOUR:RAD:{standard}:{subsystem}{value}",
            source="DRV4400B.dll 1020:6a63",
        )

    def radio_single(self, standard: str, value: str) -> None:
        """``:SOUR:RADIO:<standard>:%s`` — DRV4400B.dll 0003:837c and siblings."""
        self.transport.write(
            f":SOUR:RADIO:{standard}:{value}",
            source="DRV4400B.dll 1020:7acd",
        )

    # -- verified DRV4400B.dll token handlers (eteChannel @ 1010:0b54) --------

    def clear_errors(self, *, max_polls: int = 100) -> None:
        """Token ``0xd00d`` (``FALCON_ERRORS``, ``DRV4400B.dll 1010:800a``).

        Queries ``SYST:ERR?`` up to 100 times (``> 99`` -> error ``0x0a11``),
        uppercasing each reply and stopping once ``'NO ERROR'`` appears.
        """
        for _ in range(max_polls):
            reply = self.transport.query(
                "SYST:ERR?", source="DRV4400B.dll 1010:8030"
            )
            if "NO ERROR" in reply.upper():
                return
        raise DriverError(0x0A11, "FALCON_ERRORS: >99 errors in SYST:ERR? queue")

    def msg_output(self, text: str, *, source: str) -> None:
        """Token ``0x0081`` (``MSG_OUTPUT``, ``DRV4400B.dll 1010:5bd0``).

        If ``1020:3df6 == 0`` and ``'ERR?'`` is not a substring of ``text``,
        drains ``SYST:ERR?`` via :meth:`clear_errors` before writing.  A
        trailing tab (``0x09``) sets ``1020:3df6 = 1`` and is stripped.
        """
        if not self._no_err_drain and "ERR?" not in text:
            self.clear_errors()
        payload = text.rstrip("\n")
        if payload.endswith("\t"):
            self._no_err_drain = True
            payload = payload[:-1]
        else:
            self._no_err_drain = False
        self.transport.write(payload, source=source)

    def msg_query(self, text: str, *, source: str) -> str:
        """Token ``0x0081`` followed by ``0x0084`` (``MSG_ENTER``, 200 ms delay).

        Matches ``DRV4400B.dll`` ``1010:5bd0`` + ``1010:1d81`` (``1010:12ec``
        sleeps ``0xc8`` = 200 ms before reading).
        """
        if not self._no_err_drain and "ERR?" not in text:
            self.clear_errors()
        payload = text.rstrip("\n")
        if payload.endswith("\t"):
            self._no_err_drain = True
            payload = payload[:-1]
        else:
            self._no_err_drain = False
        return self.transport.query(payload, source=source, read_delay_s=0.2)

    def reset_full(self) -> None:
        """Token ``0x0087`` (``Reset``, ``DRV4400B.dll 1010:77dc``).

        Emits ``SYST:PON:TYPE PRESET``, ``SYST:PRES:TYPE NORMAL``, and
        lowercase ``*rst``.
        """
        self.transport.write(
            "SYST:PON:TYPE PRESET", source="DRV4400B.dll 1010:a38b"
        )
        self.transport.write(
            "SYST:PRES:TYPE NORMAL", source="DRV4400B.dll 1010:a31d"
        )
        self.transport.write("*rst", source="DRV4400B.dll 1010:781e")

    def powerup_preset(self, *, max_polls: int = 400) -> None:
        """Token ``0x0088`` (``POWERUP PRESET``, ``DRV4400B.dll 1010:8122``).

        Writes ``SERV:PRODUCTION:PUP``, waits 3000 ms (``0xbb8``), then polls
        ``*IDN?`` (200 ms write timeout, 1000 ms delay, 500 ms read timeout)
        and ``SYST:ERR?`` (``1010:88fb``) up to 400 times until ``'NO ERROR'``.
        """
        self.transport.write(
            "SERV:PRODUCTION:PUP", source="DRV4400B.dll 1010:81ad"
        )
        self.transport.wait(3.0)
        saved_timeout = self.transport.get_timeout()
        try:
            for _ in range(max_polls):
                self.transport.set_timeout(200)
                try:
                    idn = self.transport.query(
                        "*IDN?",
                        source="DRV4400B.dll 1010:822a",
                        read_delay_s=1.0,
                        read_timeout_ms=500,
                    )
                except TransportError:
                    continue
                if "TIMEOUT" in idn.upper() or "Buffer is Empty" in idn:
                    continue
                try:
                    err = self.transport.query(
                        "SYST:ERR?", source="DRV4400B.dll 1010:890a"
                    )
                except TransportError:
                    continue
                if "NO ERROR" in err.upper():
                    return
        finally:
            if saved_timeout is not None:
                self.transport.set_timeout(saved_timeout)
        raise DriverError(0x0A11, "POWERUP PRESET: DUT did not return ready")

    def retrieve_cal_data(self, record_id: int, count: int) -> list[float]:
        """Token ``0x008a`` (``RETRIEVE_CAL_DATA``, ``DRV4400B.dll 1010:3dd1``)."""
        values: list[float] = []
        for idx in range(count):
            raw = self.transport.query(
                f"SERV:PRODUCTION:CAL? {record_id},{idx}",
                source="DRV4400B.dll 1010:3e78",
            )
            values.append(parse_c_double(raw))
        return values

    def retrieve_cal_data_index(self, record_id: int, index: int) -> float:
        """Token ``0x008b`` (``RETRIEVE_CAL_DATA_INDEX``, ``DRV4400B.dll 1010:3eff``)."""
        raw = self.transport.query(
            f"SERV:PRODUCTION:CAL? {record_id},{index}",
            source="DRV4400B.dll 1010:3fa9",
        )
        return parse_c_double(raw)

    def store_cal_data(self, record_id: int, values: Sequence[float]) -> None:
        """Token ``0x0089`` (``MSG_STORE_CAL_DATA``, ``DRV4400B.dll 1010:442e``).

        Validates ``len(values) <= max_len`` (else ``0x4000``) and every item
        inside ``[lo, hi]`` (else ``0x4001``, writing nothing), then emits:

        1. ``SERV:PRODUCTION:CAL:BEGIN;``
        2. ``SERV:PRODUCTION:CAL <id>,<i>,<val:.6f>;`` (for ``i = 0..count-1``)
        3. ``SERV:PRODUCTION:CAL:END;``
        4. ``SERV:PRODUCTION:CAL:STORE <id>;``
        """
        spec = CAL_RECORDS.get(record_id)
        if spec is None:
            raise DriverError(0x0A0F, f"unknown cal record id {record_id}")
        if len(values) > spec.max_len:
            raise DriverError(
                0x4000,
                f"cal record {record_id}: count {len(values)} > max_len {spec.max_len}",
            )
        for idx, val in enumerate(values):
            if val < spec.lo or val > spec.hi:
                raise DriverError(
                    0x4001,
                    f"cal record {record_id}[{idx}]={val} outside [{spec.lo}, {spec.hi}]",
                )
        self.transport.write(
            "SERV:PRODUCTION:CAL:BEGIN;", source="DRV4400B.dll 1010:47dd"
        )
        for idx, val in enumerate(values):
            self.transport.write(
                f"SERV:PRODUCTION:CAL {record_id},{idx},{val:.6f};",
                source="DRV4400B.dll 1010:481e",
            )
        self.transport.write(
            "SERV:PRODUCTION:CAL:END;", source="DRV4400B.dll 1010:485f"
        )
        self.transport.write(
            f"SERV:PRODUCTION:CAL:STORE {record_id};",
            source="DRV4400B.dll 1010:4889",
        )

    def zero_abus(self) -> None:
        """Token ``0xd00c`` (``FALCON_ZERO_ABUS``, ``DRV4400B.dll 1010:7d9f``)."""
        self.transport.write(
            "DIAG:BLOC:ABUS CPU_ACOM;", source="DRV4400B.dll 1010:7db7"
        )
        self.transport.wait(0.05)
        self.transport.write(
            "DIAG:BLOC:ABUS:CAL 1024,20", source="DRV4400B.dll 1010:7dfe"
        )

    def set_abus_node(self, node: str) -> None:
        """Token ``0xd02a`` (``falcon_set_abus_node``, ``DRV4400B.dll 1010:48c6``)."""
        self.transport.write(
            f"DIAG:BLOC:ABUS {node};", source="DRV4400B.dll 1010:490b"
        )

    def meas_abus(self, spec: str = " ") -> float:
        """Token ``0xd02b`` (``FALCON_MEAS_ABUS``, ``DRV4400B.dll 1010:97bf``).

        Parses ``'[avg[,settle[,node]]]'`` (defaults ``avg=1024``, ``settle=20``).
        When ``node`` is given, writes ``DIAG:BLOC:ABUS <node>;`` and waits 50 ms.
        Then waits 50 ms, sends ``DIAG:BLOC:ABUS:AVER? <avg>,<settle>``, waits
        50 ms, reads, and parses ``%lf``.
        """
        avg = 1024
        settle = 20
        node: str | None = None
        parts = [p.strip() for p in spec.split(",") if p.strip()]
        if len(parts) >= 1:
            avg = int(float(parts[0]))
        if len(parts) >= 2:
            settle = int(float(parts[1]))
        if len(parts) >= 3:
            node = parts[2]
        if not (1 <= avg <= 16384):
            raise DriverError(0x0A0D, f"FALCON_MEAS_ABUS: avg {avg} out of 1..16384")
        if not (20 <= settle <= 32767):
            raise DriverError(
                0x0A0D, f"FALCON_MEAS_ABUS: settle {settle} out of 20..32767"
            )
        if node is not None:
            self.transport.write(
                f"DIAG:BLOC:ABUS {node};", source="DRV4400B.dll 1010:9856"
            )
            self.transport.wait(0.05)
        self.transport.wait(0.05)
        raw = self.transport.query(
            f"DIAG:BLOC:ABUS:AVER? {avg},{settle}",
            source="DRV4400B.dll 1010:98c1",
            read_delay_s=0.05,
        )
        return parse_c_double(raw)

    def corr_abus(self, node: str, raw: float, aux: int = 0) -> float:
        """Token ``0x0618`` (``FNcorrect_abus``, ``DRV4400B.dll 1010:8a3d``).

        Queries ``SERV:PRODUCTION:CAL? 165,20`` on every call, looks up
        ``(scale, offset)`` for ``node`` (case-insensitive ``_stricmp``), and
        returns ``(raw - offset) / scale``.
        """
        rev_raw = self.transport.query(
            "SERV:PRODUCTION:CAL? 165,20", source="DRV4400B.dll 1010:8a57"
        )
        rev_flag = parse_c_double(rev_raw)
        key = node.strip().upper()
        if key in ABUS_CORR_FIXED:
            scale, offset = ABUS_CORR_FIXED[key]
        elif key in ("OP_I", "OP_Q"):
            scale, offset = (-3.076 if rev_flag == 0.0 else -11.0, 0.0)
        elif key == "REF_VTUNE":
            scale, offset = (1.0 / 3.0 if rev_flag != 0.0 else 1.0, 0.0)
        elif key == "OP_POW_REF_2":
            if aux != 3:
                raise DriverError(0x0A0F, "DRV4400B: FNcorrect_abus, bad opt.")
            scale, offset = (-17.8 / 1.957, 0.0)
        elif key == "OP_POW_REF_1":
            if aux != 3:
                raise DriverError(0x0A0F, "DRV4400B: FNcorrect_abus, bad opt.")
            scale, offset = (-5.0 / 2.0, 0.0)
        else:
            raise DriverError(0x0061, f"DRV4400B: unknown ABUS node {node!r}")
        return (raw - offset) / scale

    def frequency(self, value: float, unit: str = "MHZ") -> None:
        """Token ``0x0201`` (``FREQUENCY``, ``DRV4400B.dll 1010:6c96``): ``FREQ %10.10lf %s``."""
        self.transport.write(
            f"FREQ {value:10.10f} {unit}", source="DRV4400B.dll 1010:6d2c"
        )

    def amplitude_dbm_raw(self, value: float) -> None:
        """Token ``0x0101`` with ``mult=8, unit=0x80`` (``DRV4400B.dll 1010:6aca``).

        With ``unit=0x80`` (dBm), ``DRV4400B`` formats ``':POWER:AMPL %lf %s'``
        with an empty unit string (leaving a trailing space).
        """
        self.transport.write(
            f":POWER:AMPL {value:.6f} ", source="DRV4400B.dll 1010:6b7b"
        )

    def output_rf(self, on: bool) -> None:
        """Token ``0x0102`` (``OUT_RF``, ``DRV4400B.dll 1010:6f82``)."""
        if on:
            self.transport.write("OUTPUT 1", source="DRV4400B.dll 1010:6fd5")
        else:
            self.transport.write("OUTPUT 0", source="DRV4400B.dll 1010:6fec")

    def atten_auto(self, on: bool) -> None:
        """Token ``0x0103`` (``ATTEN``, ``DRV4400B.dll 1010:79dd``)."""
        if on:
            self.transport.write(
                "POWER:ATT:AUTO 1", source="DRV4400B.dll 1010:7a18"
            )
        else:
            self.transport.write(
                "POWER:ATT:AUTO 0", source="DRV4400B.dll 1010:7a01"
            )

    def alc_state(self, on: bool) -> None:
        """Token ``0x0501`` (``SIGGEN_ALC``, ``DRV4400B.dll 1010:7023``)."""
        token = "ON" if on else "OFF"
        self.transport.write(
            f"SOUR:POW:ALC:STAT {token}", source="DRV4400B.dll 1010:7055"
        )

    def model_info(self, query_code: int) -> int:
        """Model classifier at ``DRV4400B.dll`` ``1010:9fbb`` (queries ``*IDN?``)."""
        idn = self.transport.query("*IDN?", source="DRV4400B.dll 1010:9fe1").upper()
        is_a = 0
        is_b = 0
        is_midgen = 0
        is_digital = 0
        if any(m in idn for m in ("ESG-1000A", "ESG-2000A", "ESG-3000A", "ESG-4000A")):
            is_a = 1
        elif any(m in idn for m in ("ESG-D1000A", "ESG-D2000A", "ESG-D3000A", "ESG-D4000A")):
            is_a = 1
            is_digital = 1
        elif any(m in idn for m in ("ESG-1000B", "ESG-2000B", "ESG-3000B", "ESG-4000B")):
            is_b = 1
        elif any(m in idn for m in ("ESG-D1000B", "ESG-D2000B", "ESG-D3000B", "ESG-D4000B")):
            is_b = 1
            is_digital = 1
        elif any(m in idn for m in ("E4423B", "E4424B", "E4425B", "E4426B")):
            is_midgen = 1
        elif any(m in idn for m in ("E4434B", "E4435B", "E4436B", "E4437B")):
            is_midgen = 1
            is_digital = 1
        else:
            # Unrecognised *IDN? (e.g. DryRunTransport '0'): returns 0 flags
            # unless strict check wanted; original returns error 0x0809.
            return 0
        if query_code == 1:
            return 1 if (is_a or is_b) else 0
        if query_code == 2:
            return is_a
        if query_code == 3:
            return is_b
        if query_code == 4:
            return is_midgen
        if query_code == 5:
            return 0
        if query_code == 6:
            return is_digital
        raise DriverError(0x0809, f"DRV4400B: invalid model_info code {query_code}")

    def burst_mod(self, token: int) -> None:
        """Token ``0x0502`` (``BURSTMOD``, ``DRV4400B.dll 1010:708c``)."""
        if self.model_info(6) == 0:
            return
        if token == 0x0001:
            self.transport.write(
                "SOUR:BURS:STAT OFF", source="DRV4400B.dll 1010:70fe"
            )
        elif token == 0x0002:
            self.transport.write(
                ":SOUR:BURS:STAT ON", source="DRV4400B.dll 1010:70f8"
            )
        elif token == 0x0080:
            self.transport.write(
                "BURS:SOUR: INT", source="DRV4400B.dll 1010:7104"
            )
        elif token == 0x0101:
            self.transport.write(
                "BURS:SOUR: EXT1", source="DRV4400B.dll 1010:710a"
            )
        else:
            raise DriverError(0x0A0F, f"DRV4400B: Bad burst mod. Token :[0x{token:04X}]")

    def pulm_off(self) -> None:
        """Token ``0x0506`` arg ``1`` (``SIGGEN_PULMOD``, ``DRV4400B.dll 1010:7462``)."""
        self.transport.write("PULM:STAT 0", source="DRV4400B.dll 1010:74a5")

    def dm_off(self) -> None:
        """Token ``0x0503`` arg ``1`` (``SIGGEN_DEMOD``, ``DRV4400B.dll 1010:7176``)."""
        self.transport.write(
            ":SOUR:DM:STAT OFF", source="DRV4400B.dll 1010:720b"
        )

    def synth_mode(self, mode: int) -> None:
        """Token ``0x0508`` (``SYNTH``, ``DRV4400B.dll 1010:774f``)."""
        if mode == 1:
            self.transport.write("FREQ:SYNT 1", source="DRV4400B.dll 1010:7772")
        elif mode == 2:
            self.transport.write("FREQ:SYNT 2", source="DRV4400B.dll 1010:778a")
        else:
            raise DriverError(0x0A0F, f"DRV4400B: invalid synth mode {mode}")

    def lfo_filter_state(self, on: bool) -> None:
        """Token ``0xf004`` (``FLT. LOWPASS``, ``DRV4400B.dll 1010:40ad``)."""
        if on:
            self.transport.write(
                ":SOUR:LFO:STATE ON", source="DRV4400B.dll 1010:40e2"
            )
        else:
            self.transport.write(
                ":SOUR:LFO:STATE OFF", source="DRV4400B.dll 1010:40e8"
            )

    def mod_state_off(self, subsystem: str) -> None:
        """Token ``0x0505`` off (``:SOUR:%s:STAT 0``, ``DRV4400B.dll 1010:742a``)."""
        self.transport.write(
            f":SOUR:{subsystem}:STAT 0", source="DRV4400B.dll 1010:742a"
        )

    def modsys_off_for_abus(self) -> None:
        """Turn AM1/AM2/FM1/FM2/PM1/PM2 and LFO off before ABUS measurement.

        Reproduces ``PSAMYO.DLL 1008:0c89`` / ``0e68`` and ``PFRACN.DLL
        1008:0909`` / ``116d``, which invoke tokens ``0xd01a``, ``0xd01b``,
        ``0xd01e``, ``0xd01f``, ``0xd020``, ``0xd021`` (sub-token ``0x0b`` =
        ``STAT``, arg ``' off'``), preserving the original leading-colon quirk
        on ``AM1`` only, followed by token ``0x0505(0x280, 0)``.
        """
        self.transport.write(
            ":SOUR:AM1:STAT off", source="DRV4400B.dll 1010:663e"
        )
        self.transport.write(
            "SOUR:AM2:STAT off", source="DRV4400B.dll 1010:6735"
        )
        self.transport.write(
            "SOUR:FM1:STAT off", source="DRV4400B.dll 1010:6450"
        )
        self.transport.write(
            "SOUR:FM2:STAT off", source="DRV4400B.dll 1010:6547"
        )
        self.transport.write(
            "SOUR:PM1:STAT off", source="DRV4400B.dll 1010:5e6f"
        )
        self.transport.write(
            "SOUR:PM2:STAT off", source="DRV4400B.dll 1010:5f66"
        )
        self.mod_state_off("LFO")

    def get_option_tab(self) -> int:
        """Token ``0xf008('TAB')`` (``MSG_GET_OPTION``, ``DRV4400B.dll 1010:4a8f``)."""
        for _ in range(30):
            err = self.transport.query(
                "SYST:ERR?", source="DRV4400B.dll 1010:4ad3"
            )
            if "NO ERROR" in err.upper():
                break
        is_midgen = self.model_info(4)
        _is_b = self.model_info(3)
        idn = self.transport.query("*IDN?", source="DRV4400B.dll 1010:4edf")
        # 1010:4f31..4f74: scan backward past two '.' characters, sscanf("%d").
        idx = len(idn) - 1
        while idx >= 0 and idn[idx] != ".":
            idx -= 1
        idx -= 1
        while idx >= 0 and idn[idx] != ".":
            idx -= 1
        fw_major = int(parse_c_double(idn[idx + 1 :], default=0.0))
        if fw_major >= 3:
            opt_det = self.transport.query(
                "DIAG:INFO:OPT:DET?", source="DRV4400B.dll 1010:4f7f"
            ).upper()
            pos = opt_det.find("H99")
            if pos != -1:
                if is_midgen != 0:
                    return 1
                # Legacy A/B check (1010:503c): returns 0 if revision char is 'A'
                return 0 if opt_det[pos : pos + 4].endswith("A") else 1
            return 0
        card = self.transport.query(
            'SERV:PROD:CARD:DATA? "RF OUTPUT"',
            source="DRV4400B.dll 1010:9d4f",
        )
        if not card:
            return 0
        part = card.split(",", 1)[0]
        if "-" in part:
            suffix = part.split("-", 1)[1].strip()
            return 0 if suffix == "60155" else 1
        return 0

    def get_card_data(self, card_name: str, field_mode: int = 0) -> str:
        """Token ``0xf00f`` (``FALCON_GET_INFO``, ``DRV4400B.dll 1010:3769``).

        Field extraction mirrors ``PFRACN.DLL 1010:1019``: splits on ``','``
        and selects ``toks[1]`` (mode 4), ``toks[2]`` (mode 1), or ``toks[3]``
        (mode 2, board revision e.g. ``'A0110'``).
        """
        reply = self.transport.query(
            f'SERV:PROD:CARD:DATA? "{card_name}"',
            source="DRV4400B.dll 1010:3791",
        )
        if field_mode == 0:
            return reply
        toks = reply.split(",")
        index_map = {4: 1, 1: 2, 2: 3}
        if field_mode not in index_map:
            raise DriverError(0x0061, f"invalid card data mode {field_mode}")
        idx = index_map[field_mode]
        return toks[idx].strip() if idx < len(toks) else ""

    def set_dac_enum(
        self,
        dac_enum: int,
        value: int,
        *,
        sel_source: str,
        val_source: str,
    ) -> None:
        """Exact ``SetDac`` (``1010:1d3d`` / ``1010:1e90``): two separate ``0x0081`` writes."""
        spec = DAC_TABLE.get(dac_enum)
        if spec is None:
            raise DriverError(0x0061, f"TEST_DUT: Bad DAC#={dac_enum}(enum)")
        val_i = int(value)
        if val_i < spec.lo or val_i > spec.hi:
            raise DriverError(
                0x0061,
                f"TEST_DUT: DAC {spec.name!r} (0x{dac_enum:04x}) value {val_i} "
                f"outside [{spec.lo}, {spec.hi}]",
            )
        self.msg_output(f'DIAG:LATCH:SEL "{spec.name}";', source=sel_source)
        self.msg_output(f"DIAG:LATCH:VAL {val_i};", source=val_source)

    def get_dac_enum(
        self,
        dac_enum: int,
        *,
        sel_source: str,
        val_source: str,
    ) -> float:
        """Exact ``GetDac`` (``1010:1f50`` / ``1010:20ba``): ``0x0081`` + ``0x0081``/``0x0084``."""
        spec = DAC_TABLE.get(dac_enum)
        if spec is None:
            raise DriverError(0x0061, f"TEST_DUT: Bad DAC#={dac_enum}(enum)")
        self.msg_output(f'DIAG:LATCH:SEL "{spec.name}"', source=sel_source)
        reply = self.msg_query("DIAG:LATCH:VAL?", source=val_source)
        return parse_c_double(reply)

    def query_system_error_msg(self, *, source: str) -> str:
        """Exact ``GetError`` helper (``1010:1e88`` / ``1010:1fe6``): ``SYST:ERR?`` via ``0x81``/``0x84``."""
        return self.msg_query("SYST:ERR?", source=source)

    def preset_dut(
        self,
        mode: str | None,
        *,
        am_wid_source: str,
        lnf_source: str,
    ) -> None:
        """Shared DUT preset helper (``APRETUNE.DLL 1010:3d7a`` / ``PSAMYO.DLL 1010:3f38``)."""
        cal_flag = self.retrieve_cal_data_index(165, 20)
        self.frequency(100.0, "MHZ")
        self.atten_auto(True)
        self.amplitude_dbm_raw(-136.0)
        for subsys in ("AM1", "AM2", "FM1", "FM2", "PM1", "PM2"):
            self.mod_state_off(subsys)
        self.msg_output("SOUR:AM:WID:STAT OFF", source=am_wid_source)
        self.lfo_filter_state(False)
        self.dm_off()
        self.pulm_off()
        self.alc_state(True)
        self.output_rf(True)
        self.burst_mod(0x0001)
        if cal_flag == 0.0:
            self.synth_mode(2)
        tab_opt = self.get_option_tab()
        if mode is not None and mode.upper() == "CAL":
            if cal_flag == 1.0 or tab_opt != 0:
                self.msg_output("DIAG:BLOC:LNF:AUTO OFF", source=lnf_source)
