"""Audio, level and gain adjustments (t14).

Eight adjustments that calibrate the audio path, the level detector, the
burst modulator, the mixer bias and the gain stages:

===== ========== ==========================================================
key   datapack   title
===== ========== ==========================================================
ALFOUT    alfout.000    RE - LF Output Calibration
APKDET    apkdet.000    SD - Ext Input Peak Det Cal
AAUDPTH   aaudpth.000   RE AM Offset Cal
ABRSTMD   abrstmd.000   OB - Burst Modulator Cal
AVBLOMX   avblomx.000   VBLO Mixer BIAS Calibration
AGAIN     again.000     Gain Adjust Calibration
ALNFGAIN  alnfgain.000  LNF Gain Adjust Calibration
ALVLMTR   alvlmtr.000   ET-199 Level Meter Calibration
===== ========== ==========================================================

Dispatch tables
---------------

Recovered with ``tools/dispatch.py``; each class names its chain offset and
dispatch variable in ``DISPATCH_SOURCE``.

What is emitted, and what is not
--------------------------------

These eight DLLs share a large block of boilerplate: the ``:POW:ATT 0dB`` /
``:COUP <token>`` preamble, the ``DIAG:LATCH:SEL`` / ``DIAG:LATCH:VAL`` DAC
accessors, and the ``SOUR:AM:WID:STAT OFF`` / ``DIAG:BLOC:LNF:AUTO OFF``
teardown.  The DAC accessors are already modelled by :class:`Driver`; the
teardown pair is not emitted because the DLLs send it from a shared epilogue
whose trigger condition is not recovered.

Beyond that, only a handful of commands are provably complete.  A command is
counted as complete when the DLL pushes a whole literal into the send helper
``test_lib.dll`` ``0x1010:0532`` as ``(buffer, 0x81, DS:<literal>)``.  Commands
built with ``sprintf`` — where the literal is a format string and the value is
a separate argument — are *not* complete, because the format string lives at a
relocated address that cannot be read statically.

``UNRESOLVED`` on each class lists the commands that were found but cannot be
reconstructed exactly.  Datapoints that depend on them are SKIPPED with a note
naming the command, never passed and never approximated.
"""

from __future__ import annotations

from .adjust import Adjustment, Kind

# ---------------------------------------------------------------------------
# ALFOUT
# ---------------------------------------------------------------------------


class Alfout(Adjustment):
    """RE - LF Output Calibration — LF output level.

    Dispatch ladder: ``ALFOUT.DLL`` segment 1, code ``0x1b7b``-``0x1bd5``,
    dispatch variable ``0x6c8e``.  Enums: ``LF_OUTPUT_HKUP``=1,
    ``LF_OUTPUT_CAL``=2, ``STORE``=3.

    ``LF_OUTPUT_CAL`` is a DAC code limited to 2000-4095 ``DAC #`` — the upper
    half of the 12-bit range, because the LF output attenuator only has
    meaningful resolution there.

    The DLL builds its LF setup by appending literals into a command buffer at
    ``0x6c90`` and then sending the buffer.  The literals, in address order,
    are ``:SOUR:LFO:FUNC:SHAP SINE`` (``ALFOUT.DLL`` 1000:17d1), ``ON``
    (1000:180c), ``LFO:FUNC:FREQ 1 KHZ`` (1000:182a) and ``LFO:AMPL 0``
    (1000:1845).  Only the first is a complete command; the other three are
    arguments to a ``sprintf`` whose format string is relocated, so the exact
    bytes the instrument receives are not recoverable.  This port therefore
    sends only ``:SOUR:LFO:FUNC:SHAP SINE`` and records the rest as unresolved.

    The DLL also configures the voltmeter — ``AC VOLTS`` (1000:1710),
    ``NPLC`` (1000:1730) and ``AUTO`` (1000:188a) — but those go to the meter,
    not the DUT, so they are not emitted here.
    """

    name = "ALFOUT"
    title = "RE - LF Output Calibration"
    datapack_name = "alfout.000"
    required_ete = ("DIGITAL VOLT METER", "AUDIO ANALYZER")
    DISPATCH_SOURCE = "ALFOUT.DLL 0001:1b7b (var 0x6c8e)"

    ACTION_ENUM = {"LF_OUTPUT_HKUP": 1, "LF_OUTPUT_CAL": 2, "STORE": 3}
    ENUM_KIND = {1: Kind.SETUP, 2: Kind.DAC, 3: Kind.SETUP}

    LFO_SHAPE_SOURCE = "ALFOUT.DLL 1000:17d1"
    UNRESOLVED = (
        "ALFOUT.DLL 1000:180c  sprintf(<relocated fmt>, \"ON\")",
        "ALFOUT.DLL 1000:182a  sprintf(<relocated fmt>, \"LFO:FUNC:FREQ 1 KHZ\")",
        "ALFOUT.DLL 1000:1845  sprintf(<relocated fmt>, \"LFO:AMPL 0\")",
    )

    def setup(self) -> None:
        super().setup()
        self.transport.write(":SOUR:LFO:FUNC:SHAP SINE", source=self.LFO_SHAPE_SOURCE)


# ---------------------------------------------------------------------------
# APKDET
# ---------------------------------------------------------------------------


class Apkdet(Adjustment):
    """SD - Ext Input Peak Det Cal — external input peak detector.

    Dispatch ladder: ``APKDET.DLL`` segment 3, code ``0x09c3``-``0x0a4b``,
    dispatch variable ``0x6f9e``.  Enums: ``EXT_INPUT_PK_DET_HKUP``=1,
    ``EXT1_PEAK_DET_CAL``=2, ``EXT2_PEAK_DET_CAL``=3, ``STORE``=4.

    Both calibration rows are DAC codes limited to 20-200 ``DAC #``.  The
    narrow range is deliberate: the peak detector's usable window is small and
    a code outside it saturates the detector.

    No DUT command beyond the shared preamble is provably complete.
    """

    name = "APKDET"
    title = "SD - Ext Input Peak Det Cal"
    datapack_name = "apkdet.000"
    required_ete = ("DIGITAL VOLT METER",)
    DISPATCH_SOURCE = "APKDET.DLL 0003:09c3 (var 0x6f9e)"

    ACTION_ENUM = {
        "EXT_INPUT_PK_DET_HKUP": 1,
        "EXT1_PEAK_DET_CAL": 2,
        "EXT2_PEAK_DET_CAL": 3,
        "STORE": 4,
    }
    ENUM_KIND = {1: Kind.SETUP, 2: Kind.DAC, 3: Kind.DAC, 4: Kind.SETUP}


# ---------------------------------------------------------------------------
# AAUDPTH
# ---------------------------------------------------------------------------


class Aaudpth(Adjustment):
    """RE AM Offset Cal — AM audio path offsets.

    Dispatch ladder: ``AAUDPTH.DLL`` segment 1, code ``0x1bc8``-``0x1c7e``,
    dispatch variable ``0x3de6``.  Enums: ``AM_AUD_PATH_HKUP``=1,
    ``LIN_AM_OFST``=2, ``LIN_BURST_OFST``=3, ``LOG_BURST_OFST``=4,
    ``STORE``=5.

    The three offset rows are signed DAC codes limited to -50..50 ``DAC #``.

    This is the one adjustment in the group whose DUT commands are fully
    recovered.  ``FUN_1000_112c`` sends a six-command burst block, and the
    block appears twice in the binary — once at ``0x160d``-``0x172a`` and again
    at ``0x18d7``-``0x1a14``.  Both copies are byte-identical in their command
    literals; they differ only in which branch reaches them.  The first copy is
    sent here, in address order, because it is the one on the path taken when
    the datapack's ACTION is 2, 3 or 4 (the branch at ``0x1699`` dispatches on
    the enum and all three fall through to the same block).

    The block is:

    1. ``DIAG:BLOCK:BURS:STAT OFF`` (1000:160d)
    2. ``SOUR:AM1:STAT ON`` (1000:16ae)
    3. ``DIAG:BLOC:BURST:SOUR EXT`` (1000:16ce)
    4. ``DIAG:BLOCK:BURST:STAT ON`` (1000:16ec)
    5. ``DIAG:BLOCK:BURST:SOUR INT`` (1000:170c)
    6. ``DIAG:BLOCK:BURST:STAT ON`` (1000:172a)

    Note the inconsistent spelling in the original: ``BURS`` in the first
    command, ``BURST`` in the rest, and ``BLOC`` in two of them.  That is
    reproduced verbatim — the instrument accepts the abbreviations, and
    "correcting" them would change the byte stream.

    The second copy is not emitted.  Its trigger is a branch whose condition is
    not recovered, and sending both copies would double the burst
    reconfiguration.
    """

    name = "AAUDPTH"
    title = "RE AM Offset Cal"
    datapack_name = "aaudpth.000"
    required_ete = ("DIGITAL VOLT METER",)
    DISPATCH_SOURCE = "AAUDPTH.DLL 0001:1bc8 (var 0x3de6)"

    ACTION_ENUM = {
        "AM_AUD_PATH_HKUP": 1,
        "LIN_AM_OFST": 2,
        "LIN_BURST_OFST": 3,
        "LOG_BURST_OFST": 4,
        "STORE": 5,
    }
    ENUM_KIND = {
        1: Kind.SETUP,
        2: Kind.DAC,
        3: Kind.DAC,
        4: Kind.DAC,
        5: Kind.SETUP,
    }

    #: The recovered burst block, in send order, with its code offsets.
    BURST_BLOCK: tuple[tuple[str, str], ...] = (
        ("DIAG:BLOCK:BURS:STAT OFF", "AAUDPTH.DLL 1000:160d"),
        ("SOUR:AM1:STAT ON", "AAUDPTH.DLL 1000:16ae"),
        ("DIAG:BLOC:BURST:SOUR EXT", "AAUDPTH.DLL 1000:16ce"),
        ("DIAG:BLOCK:BURST:STAT ON", "AAUDPTH.DLL 1000:16ec"),
        ("DIAG:BLOCK:BURST:SOUR INT", "AAUDPTH.DLL 1000:170c"),
        ("DIAG:BLOCK:BURST:STAT ON", "AAUDPTH.DLL 1000:172a"),
    )

    def setup(self) -> None:
        super().setup()
        for command, source in self.BURST_BLOCK:
            self.transport.write(command, source=source)


# ---------------------------------------------------------------------------
# ABRSTMD
# ---------------------------------------------------------------------------


class Abrstmd(Adjustment):
    """OB - Burst Modulator Cal — linear burst modulator.

    Dispatch ladder: ``ABRSTMD.DLL`` segment 4, code ``0x0d37``-``0x0d91``,
    dispatch variable ``0x6ebe``.  Enums: ``BURST_MOD_HKUP``=1,
    ``BURST_LIN_CAL``=2, ``STORE``=3.

    ``BURST_LIN_CAL`` is a pass/fail flag with a lower limit of 0.5 ``P/F``.

    Two DUT commands are provably complete, both from ``FUN_1004_0dce``:
    ``DIAG:BLOC:BURS:STAT ON`` (1000:1110) and ``DIAG:BLOC:BURS:SOUR INT``
    (1000:112b).  They are sent in that order.

    The DLL also builds ``CALE,%lf,DBM`` commands (segment 6 offsets 0x6a9b,
    0x6b01, 0x6b13, 0x6b29) — four of them, each with a level argument.  Those
    are ``sprintf``-built and their arguments are computed, so they are
    recorded as unresolved rather than emitted.
    """

    name = "ABRSTMD"
    title = "OB - Burst Modulator Cal"
    datapack_name = "abrstmd.000"
    required_ete = ("POWER METER", "OSCILLOSCOPE")
    DISPATCH_SOURCE = "ABRSTMD.DLL 0004:0d37 (var 0x6ebe)"

    ACTION_ENUM = {"BURST_MOD_HKUP": 1, "BURST_LIN_CAL": 2, "STORE": 3}
    ENUM_KIND = {1: Kind.SETUP, 2: Kind.FLAG, 3: Kind.SETUP}

    BURST_ON_SOURCE = "ABRSTMD.DLL 1018:1110"
    BURST_SOURCE_SOURCE = "ABRSTMD.DLL 1018:112b"
    UNRESOLVED = (
        "ABRSTMD.DLL 0006:6a9b  sprintf(\"CALE,%lf,DBM\", <computed level>)",
        "ABRSTMD.DLL 0006:6b01  sprintf(\"CALE,%lf,DBM\", <computed level>)",
        "ABRSTMD.DLL 0006:6b13  sprintf(\"CALE,%lf,DBM\", <computed level>)",
        "ABRSTMD.DLL 0006:6b29  sprintf(\"CALE,%lf,DBM\", <computed level>)",
    )

    def setup(self) -> None:
        super().setup()
        self.transport.write("DIAG:BLOC:BURS:STAT ON", source=self.BURST_ON_SOURCE)
        self.transport.write("DIAG:BLOC:BURS:SOUR INT", source=self.BURST_SOURCE_SOURCE)


# ---------------------------------------------------------------------------
# AVBLOMX
# ---------------------------------------------------------------------------


class Avblomx(Adjustment):
    """VBLO Mixer BIAS Calibration — 1 GHz LO mixer bias.

    Dispatch ladder: ``AVBLOMX.DLL`` segment 3, code ``0x0a66``-``0x0ac0``,
    dispatch variable ``0x6d8e``.  Enums: ``VBLO_BIAS_HKUP``=1,
    ``VBLO_MIXER_BIAS_CAL``=2, ``STORE``=3.

    ``avblomx.000`` carries no limits at all — every row is ``**``.  The
    adjustment is judged by the instrument's own indication, not by a numeric
    window, which is why the datapack is an ``ACTION;`` file with no
    measurement column.

    Two DUT commands are provably complete: ``DIAG:BLOC:ABUS OP_POW_REF_1``
    (1000:0378) and ``DIAG:BLOC:ABUS ABUS_DISABLE;`` (1000:096d).  The second
    one ends in a semicolon, which is part of the literal.

    The DLL refuses to run on some hardware.  Its own messages, verbatim:

    * ``"This adjusment does not support H10 option. The DUT has the H10 option present."``
      (segment 6 offset 0x01ef — the misspelling of "adjustment" is in the
      original)
    * ``"VBLO cal should not be performed on an option H99 rev B unit"``
      (segment 6 offset 0x315a)

    Both are recorded as :attr:`REFUSALS` so the runner can surface them; this
    port does not evaluate the option checks itself, because the option
    comparison lives in code that was not decompiled.
    """

    name = "AVBLOMX"
    title = "VBLO Mixer BIAS Calibration"
    datapack_name = "avblomx.000"
    required_ete = ("DIGITAL VOLT METER",)
    DISPATCH_SOURCE = "AVBLOMX.DLL 0003:0a66 (var 0x6d8e)"

    ACTION_ENUM = {"VBLO_BIAS_HKUP": 1, "VBLO_MIXER_BIAS_CAL": 2, "STORE": 3}
    ENUM_KIND = {1: Kind.SETUP, 2: Kind.DAC, 3: Kind.SETUP}

    ABUS_REF_SOURCE = "AVBLOMX.DLL 1010:0378"
    ABUS_DISABLE_SOURCE = "AVBLOMX.DLL 1010:096d"

    REFUSALS = (
        "This adjusment does not support H10 option. The DUT has the H10 option present.",
        "VBLO cal should not be performed on an option H99 rev B unit",
    )

    def setup(self) -> None:
        super().setup()
        self.transport.write("DIAG:BLOC:ABUS OP_POW_REF_1", source=self.ABUS_REF_SOURCE)
        self.transport.write("DIAG:BLOC:ABUS ABUS_DISABLE;", source=self.ABUS_DISABLE_SOURCE)


# ---------------------------------------------------------------------------
# AGAIN
# ---------------------------------------------------------------------------


class Again(Adjustment):
    """Gain Adjust Calibration — I/Q gain stage.

    Dispatch ladder: ``AGAIN.DLL`` segment 2, code ``0x1657``-``0x16b1``,
    dispatch variable ``0x6fd8``.  Enums: ``GAIN_ADJUST_HKUP``=1,
    ``GAIN_ADJUST_CAL``=2, ``STORE``=3.

    ``again.000`` has no limits; the adjustment is judged by the instrument.

    The DLL brackets its work with ``DIAG:BLOC:IQ:ATT:AUTO OFF`` (1000:091b)
    and ``DIAG:BLOC:IQ:ATT:AUTO ON`` (1000:146f), and in between writes
    ``DIAG:BLOC:I:ATTEN <n>`` (1000:096e) and ``DIAG:BLOC:Q:ATTEN <n>``
    (1000:09c5).  The two ``ATTEN`` commands are ``sprintf``-built with a
    computed attenuation, so their exact bytes are not recoverable.

    This port sends the bracket and records the two ``ATTEN`` writes as
    unresolved.  The bracket alone is a no-op — it disables and re-enables
    automatic I/Q attenuation without changing the attenuation in between —
    so the emitted sequence is a strict subset of the original, never a
    different sequence.
    """

    name = "AGAIN"
    title = "Gain Adjust Calibration"
    datapack_name = "again.000"
    required_ete = ("DIGITAL VOLT METER",)
    DISPATCH_SOURCE = "AGAIN.DLL 0002:1657 (var 0x6fd8)"

    ACTION_ENUM = {"GAIN_ADJUST_HKUP": 1, "GAIN_ADJUST_CAL": 2, "STORE": 3}
    ENUM_KIND = {1: Kind.SETUP, 2: Kind.DAC, 3: Kind.SETUP}

    IQ_AUTO_OFF_SOURCE = "AGAIN.DLL 1008:091b"
    IQ_AUTO_ON_SOURCE = "AGAIN.DLL 1008:146f"
    UNRESOLVED = (
        "AGAIN.DLL 1000:096e  sprintf(\"DIAG:BLOC:I:ATTEN %d\", <computed>)",
        "AGAIN.DLL 1000:09c5  sprintf(\"DIAG:BLOC:Q:ATTEN %d\", <computed>)",
    )

    def setup(self) -> None:
        super().setup()
        self.transport.write("DIAG:BLOC:IQ:ATT:AUTO OFF", source=self.IQ_AUTO_OFF_SOURCE)

    def teardown(self) -> None:
        self.transport.write("DIAG:BLOC:IQ:ATT:AUTO ON", source=self.IQ_AUTO_ON_SOURCE)
        super().teardown()


# ---------------------------------------------------------------------------
# ALNFGAIN
# ---------------------------------------------------------------------------


class Alnfgain(Adjustment):
    """LNF Gain Adjust Calibration — low-noise floor gain stage.

    Dispatch ladder: ``ALNFGAIN.DLL`` segment 2, code ``0x1255``-``0x12af``,
    dispatch variable ``0x6d50``.  Enums: ``HOOKUP``=1, ``GAIN_ADJUST``=2,
    ``STORE``=3.

    ``alnfgain.000`` has no limits, and unlike every other adjustment in this
    group its rows are ``PRT=ALL`` rather than ``PRT=NON`` — the original
    prints these datapoints.

    The DLL brackets its work with ``DIAG:BLOC:IQ:ATT:AUTO OFF`` (1000:0750)
    and ``DIAG:BLOC:IQ:ATT:AUTO ON`` (1000:10ed), writing
    ``DIAG:BLOC:I:ATT <n>`` (1000:079e) and ``DIAG:BLOC:Q:ATT <n>``
    (1000:07f5) in between.  Note the spelling difference from AGAIN: this DLL
    uses ``I:ATT`` and ``Q:ATT``, not ``I:ATTEN`` and ``Q:ATTEN``.  Both are
    ``sprintf``-built, so they are recorded as unresolved and not emitted.

    The DLL also reports ``"DAC Low end range at %lf Mhz"`` (segment 7 offset
    0x030d) when the gain search runs out of range at the low end.
    """

    name = "ALNFGAIN"
    title = "LNF Gain Adjust Calibration"
    datapack_name = "alnfgain.000"
    required_ete = ("POWER METER", "AUDIO ANALYZER")
    DISPATCH_SOURCE = "ALNFGAIN.DLL 0002:1255 (var 0x6d50)"

    ACTION_ENUM = {"HOOKUP": 1, "GAIN_ADJUST": 2, "STORE": 3}
    ENUM_KIND = {1: Kind.SETUP, 2: Kind.DAC, 3: Kind.SETUP}

    IQ_AUTO_OFF_SOURCE = "ALNFGAIN.DLL 1008:0750"
    IQ_AUTO_ON_SOURCE = "ALNFGAIN.DLL 1008:10ed"
    LOW_RANGE_MESSAGE = "DAC Low end range at %lf Mhz"
    UNRESOLVED = (
        "ALNFGAIN.DLL 1000:079e  sprintf(\"DIAG:BLOC:I:ATT %d\", <computed>)",
        "ALNFGAIN.DLL 1000:07f5  sprintf(\"DIAG:BLOC:Q:ATT %d\", <computed>)",
    )

    def setup(self) -> None:
        super().setup()
        self.transport.write("DIAG:BLOC:IQ:ATT:AUTO OFF", source=self.IQ_AUTO_OFF_SOURCE)

    def teardown(self) -> None:
        self.transport.write("DIAG:BLOC:IQ:ATT:AUTO ON", source=self.IQ_AUTO_ON_SOURCE)
        super().teardown()


# ---------------------------------------------------------------------------
# ALVLMTR
# ---------------------------------------------------------------------------


class Alvlmtr(Adjustment):
    """ET-199 Level Meter Calibration — the instrument's own level meter.

    Dispatch ladder: ``ALVLMTR.DLL`` segment 1, code ``0x15ba``-``0x1614``,
    dispatch variable ``0x3ba0``.  Enums: ``LVL_MTR_HKUP``=1,
    ``LEVEL_METER_CAL``=2, ``STORE``=3.

    ``alvlmtr.000`` has no limits.  The datapack's title names the ET-199
    level meter, which is the instrument's internal detector rather than an
    external instrument — so this adjustment needs no ETE at all in principle,
    but the original still declares a voltmeter because the operator reads the
    meter's DC output.

    No DUT command beyond the shared preamble is provably complete.
    """

    name = "ALVLMTR"
    title = "ET-199 Level Meter Calibration"
    datapack_name = "alvlmtr.000"
    required_ete = ("DIGITAL VOLT METER",)
    DISPATCH_SOURCE = "ALVLMTR.DLL 0001:15ba (var 0x3ba0)"

    ACTION_ENUM = {"LVL_MTR_HKUP": 1, "LEVEL_METER_CAL": 2, "STORE": 3}
    ENUM_KIND = {1: Kind.SETUP, 2: Kind.DAC, 3: Kind.SETUP}
