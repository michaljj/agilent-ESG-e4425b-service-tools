"""FM and PM path adjustments (t13).

Nine adjustments that calibrate the FM/PM modulation path:

===== ========== ==========================================================
key   datapack   title
===== ========== ==========================================================
AFMOFS    afmofs.000    RE FM Scale Dac Offset Cal
AFMPATH   afmpath.000   RE - FM Path Offset Cal
AFMBNDOF  afmbndof.000  SD - FM In-band DAC Offset Cal
AFMINV    afminv.000    SD - FM Invert Amp Offset Cal
AFMRTO    afmrto.000    RE - FM1/2 Path Ratio Gain Cal
AMDSRCGN  amdsrcgn.000  RE - Mod Source Rel Gain Cal
AFMLORTE  afmlorte.000  FN - FM/PM OB Cal & Delay Pot
AYOFREQ   ayofreq.000   YD - FM/PM YO Freq Comp Cal
ADCFM     adcfm.000     SD - DC FM Calibration
===== ========== ==========================================================

Dispatch tables
---------------

Recovered with ``tools/dispatch.py``.  Each table below is the string-compare
ladder in the DLL; the ``DISPATCH_SOURCE`` of each class names the code offset
and the dispatch variable.

SCPI
----

These nine DLLs emit very little.  Beyond the shared ``:POW:ATT 0dB`` /
``:COUP <token>`` preamble, the complete set is:

* ``:FM:STATE ON`` — AFMOFS, AFMPATH, AFMBNDOF, AFMINV, AFMRTO, ADCFM
* ``:FM:EXT:COUP DC`` — AFMPATH, AFMINV, AFMRTO, ADCFM
* ``:FM:EXT:COUP AC`` and ``:PM:EXT:COUP AC`` — AFMLORTE
* ``:FM2:STATE OFF`` — ADCFM

AMDSRCGN and AYOFREQ emit nothing beyond the preamble.

The ``:COUP <token>`` preamble token is built at run time by a shared helper
(the same code appears at ``0x1698`` in every one of these DLLs) from a
coupling code, not from a literal.  None of these nine datapacks has a
coupling column, so the token is a default rather than a datapack value; this
port sends ``DC`` and records that fact instead of pretending the datapack
supplied it.

What is not recovered
---------------------

The DAC values these adjustments compute are produced by per-adjustment
search algorithms.  Only the *limits* on those values are in the datapack, and
only the *dispatch* is in the DLL.  The search itself is not recovered, so the
DAC rows are obtained from the provider (the operator, or a recorded run) and
compared against the datapack limits.  Nothing is invented.
"""

from __future__ import annotations

from .adjust import Adjustment, Kind

# ---------------------------------------------------------------------------
# AFMOFS
# ---------------------------------------------------------------------------


class Afmofs(Adjustment):
    """RE FM Scale Dac Offset Cal — FM scale DAC offset.

    Dispatch ladder: ``AFMOFS.DLL`` segment 1, code ``0x1828``-``0x18e0``,
    dispatch variable ``0x3cc0``.  Enums: ``HOOKUP``=1, ``CAL``=2,
    ``VERIFY``=3, ``STORE``=4.

    SCPI: ``:FM:STATE ON`` (``AFMOFS.DLL`` 1020:02a2).

    ``CAL`` produces a DAC code limited to 50-205 ``DAC#``; ``VERIFY``
    produces a residual frequency error limited to -500..500 Hz.  Both are
    ``PRT=NON``.
    """

    name = "AFMOFS"
    title = "RE FM Scale Dac Offset Cal"
    datapack_name = "afmofs.000"
    required_ete = ("POWER METER", "AUDIO ANALYZER")
    DISPATCH_SOURCE = "AFMOFS.DLL 0001:1828 (var 0x3cc0)"

    ACTION_ENUM = {"HOOKUP": 1, "CAL": 2, "VERIFY": 3, "STORE": 4}
    ENUM_KIND = {
        1: Kind.SETUP,
        2: Kind.DAC,
        3: Kind.COUNTER,
        4: Kind.SETUP,
    }

    FM_STATE_SOURCE = "AFMOFS.DLL 1000:1a84"

    def setup(self) -> None:
        super().setup()
        self.transport.write(":FM:STATE ON", source=self.FM_STATE_SOURCE)


# ---------------------------------------------------------------------------
# AFMPATH
# ---------------------------------------------------------------------------


class Afmpath(Adjustment):
    """RE - FM Path Offset Cal — offset DAC per FM path.

    Dispatch ladder: ``AFMPATH.DLL`` segment 3, code ``0x1174``-``0x13c8``,
    dispatch variable ``0x3d42``.  Enums, in ladder order:

    ``HOOKUP``=1, ``FM1_EXT1_AC_``=2, ``FM1_EXT1_DC_``=3, ``FM1_EXT2_AC_``=4,
    ``FM1_EXT2_DC_``=5, ``FM1_INT_MOD_``=6, ``FM1_OFF_OFST``=7,
    ``FM2_EXT1_AC_``=8, ``FM2_EXT1_DC_``=9, ``FM2_EXT2_AC_``=10,
    ``FM2_EXT2_DC_``=11, ``FM2_INT_MOD_``=12, ``STORE``=13.

    SCPI: ``:FM:EXT:COUP DC`` then ``:FM:STATE ON``.

    The datapack's ``DEVICE`` column is ``COUNTER`` on every measured row, so
    the value comes from a counter.  The FM1 paths are limited to 50-205
    ``DAC#``; the FM2 paths to -20..20 ``DAC#``.  The two ranges differ by an
    order of magnitude, which is why the limits are read per row rather than
    shared.
    """

    name = "AFMPATH"
    title = "RE - FM Path Offset Cal"
    datapack_name = "afmpath.000"
    required_ete = ("POWER METER", "AUDIO ANALYZER")
    DISPATCH_SOURCE = "AFMPATH.DLL 0003:1174 (var 0x3d42)"

    ACTION_ENUM = {
        "HOOKUP": 1,
        "FM1_EXT1_AC_": 2,
        "FM1_EXT1_DC_": 3,
        "FM1_EXT2_AC_": 4,
        "FM1_EXT2_DC_": 5,
        "FM1_INT_MOD_": 6,
        "FM1_OFF_OFST": 7,
        "FM2_EXT1_AC_": 8,
        "FM2_EXT1_DC_": 9,
        "FM2_EXT2_AC_": 10,
        "FM2_EXT2_DC_": 11,
        "FM2_INT_MOD_": 12,
        "STORE": 13,
    }
    ENUM_KIND = {
        1: Kind.SETUP,
        2: Kind.COUNTER,
        3: Kind.COUNTER,
        4: Kind.COUNTER,
        5: Kind.COUNTER,
        6: Kind.COUNTER,
        7: Kind.COUNTER,
        8: Kind.COUNTER,
        9: Kind.COUNTER,
        10: Kind.COUNTER,
        11: Kind.COUNTER,
        12: Kind.COUNTER,
        13: Kind.SETUP,
    }

    FM_COUP_SOURCE = "AFMPATH.DLL 1010:0384"
    FM_STATE_SOURCE = "AFMPATH.DLL 1010:039f"

    def setup(self) -> None:
        super().setup()
        self.transport.write(":FM:EXT:COUP DC", source=self.FM_COUP_SOURCE)
        self.transport.write(":FM:STATE ON", source=self.FM_STATE_SOURCE)


# ---------------------------------------------------------------------------
# AFMBNDOF
# ---------------------------------------------------------------------------


class Afmbndof(Adjustment):
    """SD - FM In-band DAC Offset Cal.

    Dispatch ladder: ``AFMBNDOF.DLL`` segment 3, code ``0x07e2``-``0x0870``,
    dispatch variable ``0x3c4a``.  Enums: ``HOOKUP``=1, ``CAL``=2,
    ``STORE``=3.

    SCPI: ``:FM:STATE ON``.  ``CAL`` is a 12-bit DAC code, 0-4095 ``DAC #``.
    """

    name = "AFMBNDOF"
    title = "SD - FM In-band DAC Offset Cal"
    datapack_name = "afmbndof.000"
    required_ete = ("POWER METER", "AUDIO ANALYZER")
    DISPATCH_SOURCE = "AFMBNDOF.DLL 0003:07e2 (var 0x3c4a)"

    ACTION_ENUM = {"HOOKUP": 1, "CAL": 2, "STORE": 3}
    ENUM_KIND = {1: Kind.SETUP, 2: Kind.DAC, 3: Kind.SETUP}

    FM_STATE_SOURCE = "AFMBNDOF.DLL 1010:02cf"

    def setup(self) -> None:
        super().setup()
        self.transport.write(":FM:STATE ON", source=self.FM_STATE_SOURCE)


# ---------------------------------------------------------------------------
# AFMINV
# ---------------------------------------------------------------------------


class Afminv(Adjustment):
    """SD - FM Invert Amp Offset Cal.

    Dispatch ladder: ``AFMINV.DLL`` segment 1, code ``0x1731``-``0x17c0``,
    dispatch variable ``0x3c1a``.  Enums: ``HOOKUP``=1, ``CAL``=2,
    ``STORE``=3.

    SCPI: ``:FM:EXT:COUP DC`` then ``:FM:STATE ON``.  ``CAL`` is limited to
    -20..20 ``DAC #`` — a signed offset, unlike the unsigned codes elsewhere.
    """

    name = "AFMINV"
    title = "SD - FM Invert Amp Offset Cal"
    datapack_name = "afminv.000"
    required_ete = ("POWER METER", "AUDIO ANALYZER")
    DISPATCH_SOURCE = "AFMINV.DLL 0001:1731 (var 0x3c1a)"

    ACTION_ENUM = {"HOOKUP": 1, "CAL": 2, "STORE": 3}
    ENUM_KIND = {1: Kind.SETUP, 2: Kind.DAC, 3: Kind.SETUP}

    FM_COUP_SOURCE = "AFMINV.DLL 1000:12a7"
    FM_STATE_SOURCE = "AFMINV.DLL 1000:12c2"

    def setup(self) -> None:
        super().setup()
        self.transport.write(":FM:EXT:COUP DC", source=self.FM_COUP_SOURCE)
        self.transport.write(":FM:STATE ON", source=self.FM_STATE_SOURCE)


# ---------------------------------------------------------------------------
# AFMRTO
# ---------------------------------------------------------------------------


class Afmrto(Adjustment):
    """RE - FM1/2 Path Ratio Gain Cal.

    Dispatch ladder: ``AFMRTO.DLL`` segment 3, code ``0x0a3d``-``0x0ad0``,
    dispatch variable ``0x6d64``.  Enums: ``HOOKUP``=1, ``CAL``=2,
    ``STORE``=3.

    SCPI: ``:FM:EXT:COUP DC`` then ``:FM:STATE ON``.  ``CAL`` is a 12-bit DAC
    code, 0-4095 ``DAC #``.
    """

    name = "AFMRTO"
    title = "RE - FM1/2 Path Ratio Gain Cal"
    datapack_name = "afmrto.000"
    required_ete = ("POWER METER", "AUDIO ANALYZER")
    DISPATCH_SOURCE = "AFMRTO.DLL 0003:0a3d (var 0x6d64)"

    ACTION_ENUM = {"HOOKUP": 1, "CAL": 2, "STORE": 3}
    ENUM_KIND = {1: Kind.SETUP, 2: Kind.DAC, 3: Kind.SETUP}

    FM_COUP_SOURCE = "AFMRTO.DLL 1010:048a"
    FM_STATE_SOURCE = "AFMRTO.DLL 1010:04a5"

    def setup(self) -> None:
        super().setup()
        self.transport.write(":FM:EXT:COUP DC", source=self.FM_COUP_SOURCE)
        self.transport.write(":FM:STATE ON", source=self.FM_STATE_SOURCE)


# ---------------------------------------------------------------------------
# AMDSRCGN
# ---------------------------------------------------------------------------


class Amdsrcgn(Adjustment):
    """RE - Mod Source Rel Gain Cal — relative gain of each modulation source.

    Dispatch ladder: ``AMDSRCGN.DLL`` segment 3, code ``0x0f39``-``0x1050``,
    dispatch variable ``0x6ef8``.  Enums: ``HOOKUP``=1, ``INT_MOD_CAL``=2,
    ``EXT1_MOD_CAL``=3, ``EXT2_MOD_CAL``=4, ``OFF_MOD_CAL``=5, ``STORE``=6.

    SCPI: nothing beyond the shared preamble.  This adjustment measures the
    instrument's own modulation sources; it does not reconfigure them.

    The four ``*_MOD_CAL`` rows are dimensionless ratios.  The three active
    sources are limited to 1.07-1.20; the ``OFF`` source to 0.99-1.20.  The
    ``OFF`` row's wider lower bound is deliberate: with modulation off the
    ratio should be near unity, so a smaller value is still acceptable.
    """

    name = "AMDSRCGN"
    title = "RE - Mod Source Rel Gain Cal"
    datapack_name = "amdsrcgn.000"
    required_ete = ("POWER METER", "AUDIO ANALYZER")
    DISPATCH_SOURCE = "AMDSRCGN.DLL 0003:0f39 (var 0x6ef8)"

    ACTION_ENUM = {
        "HOOKUP": 1,
        "INT_MOD_CAL": 2,
        "EXT1_MOD_CAL": 3,
        "EXT2_MOD_CAL": 4,
        "OFF_MOD_CAL": 5,
        "STORE": 6,
    }
    ENUM_KIND = {
        1: Kind.SETUP,
        2: Kind.MOD,
        3: Kind.MOD,
        4: Kind.MOD,
        5: Kind.MOD,
        6: Kind.SETUP,
    }


# ---------------------------------------------------------------------------
# AFMLORTE
# ---------------------------------------------------------------------------


class Afmlorte(Adjustment):
    """FN - FM/PM OB Cal & Delay Pot — out-of-band FM/PM calibration.

    Dispatch ladder: ``AFMLORTE.DLL`` segment 4, code ``0x130f``-``0x14b0``,
    dispatch variable ``0x7284``.  Enums, in ladder order:

    ``HOOKUP``=1, ``FM_FN_COARSE``=2, ``FM_YO_COARSE``=3,
    ``FM_FN_DELAY_ADJ``=4, ``FM_FN_FINE``=5, ``FM_YO_FINE``=6,
    ``PM1_FN_NORMAL_BW``=7, ``PM2_FN_WIDE_BW``=8, ``STORE``=9.

    SCPI: ``:FM:EXT:COUP AC`` then ``:PM:EXT:COUP AC``.  Both are AC-coupled
    here, unlike the DC coupling the other FM adjustments use.

    ``FM_FN_DELAY_ADJ`` (enum 4) is in the dispatch table but not in
    ``afmlorte.000``; it is reachable only from a different datapack.  The
    datapack's row order also differs from the enum order: the datapack lists
    ``FM_FN_FINE`` before ``FM_YO_FINE``, and the enum places
    ``FM_FN_DELAY_ADJ`` between ``FM_YO_COARSE`` and ``FM_FN_FINE``.

    Every measured row is a pass/fail flag with a lower limit of 0.5 in
    ``P/F`` units, and the datapack carries the rate and deviation each row
    needs in its ``RATE_KHZ`` and ``DEV_KHZ_RAD`` columns.

    The DLL's own prompt for a failed pot adjustment is
    ``"The pot adjustment did not reduce the voltage.  Readjust it?"``, which
    is why this adjustment is interactive in the original.
    """

    name = "AFMLORTE"
    title = "FN - FM/PM OB Cal & Delay Pot"
    datapack_name = "afmlorte.000"
    required_ete = ("POWER METER", "AUDIO ANALYZER")
    DISPATCH_SOURCE = "AFMLORTE.DLL 0004:130f (var 0x7284)"

    ACTION_ENUM = {
        "HOOKUP": 1,
        "FM_FN_COARSE": 2,
        "FM_YO_COARSE": 3,
        "FM_FN_DELAY_ADJ": 4,
        "FM_FN_FINE": 5,
        "FM_YO_FINE": 6,
        "PM1_FN_NORMAL_BW": 7,
        "PM2_FN_WIDE_BW": 8,
        "STORE": 9,
    }
    ENUM_KIND = {
        1: Kind.SETUP,
        2: Kind.FLAG,
        3: Kind.FLAG,
        4: Kind.FLAG,
        5: Kind.FLAG,
        6: Kind.FLAG,
        7: Kind.FLAG,
        8: Kind.FLAG,
        9: Kind.SETUP,
    }

    FM_COUP_SOURCE = "AFMLORTE.DLL 1018:1519"
    PM_COUP_SOURCE = "AFMLORTE.DLL 1018:15a0"
    POT_PROMPT = "The pot adjustment did not reduce the voltage.  Readjust it?"

    def setup(self) -> None:
        super().setup()
        self.transport.write(":FM:EXT:COUP AC", source=self.FM_COUP_SOURCE)
        self.transport.write(":PM:EXT:COUP AC", source=self.PM_COUP_SOURCE)


# ---------------------------------------------------------------------------
# AYOFREQ
# ---------------------------------------------------------------------------


class Ayofreq(Adjustment):
    """YD - FM/PM YO Freq Comp Cal — YO frequency compensation.

    Dispatch ladder: ``AYOFREQ.DLL`` segment 2, code ``0x0d71``-``0x0e60``,
    dispatch variable ``0x7fac``.  Enums: ``HOOKUP``=1,
    ``YO_FREQ_COMP_CAL``=2, ``FREQ_COMP_LO_ERROR``=3, ``FREQ_COMP_HI_ERROR``=4,
    ``STORE``=5.

    SCPI: nothing beyond the shared preamble.

    ``YO_FREQ_COMP_CAL`` is a pass/fail flag with a lower limit of 0.5.  The
    two error rows are in dB and limited to -1.0..1.0, so the compensation is
    accepted only if it lands within 1 dB at both ends of the band.
    """

    name = "AYOFREQ"
    title = "YD - FM/PM YO Freq Comp Cal"
    datapack_name = "ayofreq.000"
    required_ete = ("POWER METER", "UNIVERSAL COUNTER")
    DISPATCH_SOURCE = "AYOFREQ.DLL 0002:0d71 (var 0x7fac)"

    ACTION_ENUM = {
        "HOOKUP": 1,
        "YO_FREQ_COMP_CAL": 2,
        "FREQ_COMP_LO_ERROR": 3,
        "FREQ_COMP_HI_ERROR": 4,
        "STORE": 5,
    }
    ENUM_KIND = {
        1: Kind.SETUP,
        2: Kind.FLAG,
        3: Kind.POWER,
        4: Kind.POWER,
        5: Kind.SETUP,
    }


# ---------------------------------------------------------------------------
# ADCFM
# ---------------------------------------------------------------------------


class Adcfm(Adjustment):
    """SD - DC FM Calibration.

    Dispatch ladder: ``ADCFM.DLL`` segment 3, code ``0x04ce``-``0x0590``,
    dispatch variable ``0x3bcc``.  Enums: ``DC_FM_HKUP``=1, ``DCFM_CAL``=2,
    ``DCFM_VERIFY``=3, ``STORE``=4.

    SCPI, in order: ``:FM:EXT:COUP DC``, ``:FM:STATE ON``, ``:FM2:STATE OFF``.
    The ``FM2:STATE OFF`` is specific to this adjustment: DC FM calibration
    must run with the second FM path disabled, or the two paths interact.

    ``DCFM_CAL`` is a pass/fail flag with a lower limit of 0.5.
    ``DCFM_VERIFY`` is a percentage error limited to -0.03..0.03 ``%ERR`` —
    three hundredths of a percent, the tightest limit in the whole package.
    """

    name = "ADCFM"
    title = "SD - DC FM Calibration"
    datapack_name = "adcfm.000"
    required_ete = ("POWER METER", "UNIVERSAL COUNTER")
    DISPATCH_SOURCE = "ADCFM.DLL 0003:04ce (var 0x3bcc)"

    ACTION_ENUM = {
        "DC_FM_HKUP": 1,
        "DCFM_CAL": 2,
        "DCFM_VERIFY": 3,
        "STORE": 4,
    }
    ENUM_KIND = {
        1: Kind.SETUP,
        2: Kind.FLAG,
        3: Kind.MOD,
        4: Kind.SETUP,
    }

    FM_COUP_SOURCE = "ADCFM.DLL 1010:02e3"
    FM_STATE_SOURCE = "ADCFM.DLL 1010:02fe"
    FM2_STATE_SOURCE = "ADCFM.DLL 1010:0319"

    def setup(self) -> None:
        super().setup()
        self.transport.write(":FM:EXT:COUP DC", source=self.FM_COUP_SOURCE)
        self.transport.write(":FM:STATE ON", source=self.FM_STATE_SOURCE)
        self.transport.write(":FM2:STATE OFF", source=self.FM2_STATE_SOURCE)
