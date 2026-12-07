"""ALC, AM-gain, IQ-attenuation and power-level adjustments (t15).

Five adjustments that calibrate the automatic level control loop, the AM
gain DACs, the IQ attenuator and the absolute power level:

===== ========== ==========================================================
key   datapack   title
===== ========== ==========================================================
AALCBIAS  aalcbias.000  ET-199 ALC Mod Driver Bias Calibration
AALCADJ   aalcadj.000   ALC Adjustments
APLA_VSA  apla_vsa.000  POWER LEVEL ACCURACCY (COMBINED)
AALCFLT   aalcflt.000   ET-199 ALC Mod Flatness Calibration
AAMGN     aamgn.000     ET-199 AM Gain Calibration
===== ========== ==========================================================

Dispatch tables
---------------

Recovered with ``tools/dispatch.py``; each class names its chain offset and
dispatch variable in ``DISPATCH_SOURCE``.

What is emitted, and what is not
--------------------------------

The complete-send inventory for these five DLLs was recovered with
``tools/sends.py``, which matches the ``PUSH DS / PUSH <literal> / PUSH DS /
PUSH <buffer> / CALL FAR <send helper>`` pattern.  A send counts as complete
only when the literal is pushed whole.  Sends whose text is assembled with
``sprintf``/``strcat`` push a *format* string and a separate value, so the
bytes the instrument finally receives cannot be read statically; those are
listed in ``UNRESOLVED`` and never emitted.

Two of the five (``AALCADJ``, ``AAMGN``) have no complete DUT send at all
beyond the shared preamble.  Their calibration work is done entirely through
the ``DIAG:LATCH:SEL`` / ``DIAG:LATCH:VAL`` DAC accessors, which
:class:`~esg_svc.driver.Driver` already models, plus ``sprintf``-built
commands that are not recoverable.

``APLA_VSA`` is the odd one out: most of its complete sends go to the *vector
signal analyser* (buffer ``0x638e``), not the DUT.  Only the two
``DIAG:BLOC:LNF:AUTO`` commands target the instrument under test.
"""

from __future__ import annotations

from .adjust import Adjustment, Kind

# ---------------------------------------------------------------------------
# AALCBIAS
# ---------------------------------------------------------------------------


class Aalcbias(Adjustment):
    """ET-199 ALC Mod Driver Bias Calibration — ALC modulator driver bias.

    Dispatch ladder: ``AALCBIAS.DLL`` segment 1, code ``0x1bfa``-``0x1c54``,
    dispatch variable ``0x6d40``.  Enums: ``ALC_DRVR_BIAS_HKUP``=1,
    ``ALC_MOD_DRIVER_BIAS_CAL``=2, ``STORE``=3.

    ``aalcbias.000`` carries no limits — every row is ``**`` with
    ``PRT=NON``.  The adjustment is judged by the instrument's own indication.

    The calibration body is ``FUN_1000_12b4`` (2244 bytes, prologue at
    ``0x12b4``).  It allocates two 200-byte arrays, runs a 25-iteration
    (``0x19``) search over doubles, clamps each candidate, and writes the
    result through ``FUN_1010_4312`` / ``FUN_1020_0a3e``.  The decompiler
    reports ``Control flow encountered bad instruction data`` and
    ``Exceeded maximum restarts with more pending`` on the switch at
    ``0x16af``, so the search algorithm is **not** recovered.  This port
    therefore asks the operator for the resulting DAC code instead of
    computing it.

    Complete DUT sends, in code order, all to buffer ``0x6d42``:

    1. ``DIAG:BLOC:LNF:AUTO OFF`` (``0x1454``) — gated on
       ``1.0 == *(double *)0x1bc``; the constant is a relocated double that
       cannot be read statically, so the gate is treated as taken.
    2. ``DIAG:BLOC:ABUS OP_LOOP_INT;`` (``0x164f``)
    3. ``DIAG:BLOC:IQ:ATTEN:AUTO OFF;`` (``0x1687``)
    4. ``DIAG:BLOC:ABUS OP_POW_REF_1;`` (``0x18ab``)

    and on the way out:

    5. ``DIAG:BLOC:IQ:ATT:AUTO ON;`` (``0x1a95``)
    6. ``DIAG:BLOC:ABUS ABUS_DISABLE;`` (``0x1ab0``)

    Note the spelling inconsistency in the original: ``IQ:ATTEN:AUTO`` (with
    ``EN``) when switching off, ``IQ:ATT:AUTO`` (without) when switching on.
    Both are reproduced verbatim.

    ``DIAG:BLOC:I:ATTEN <n>`` (``0x16e2``) and ``DIAG:BLOC:Q:ATTEN <n>``
    (``0x1724``) are three-argument sends: the literal is copied into a
    buffer, an ``itoa``-formatted value is appended, and the buffer is sent.
    The value comes from a jump table at ``0x1be0`` indexed by
    ``[BP-0x56] - 7``, and ``[BP-0x56]`` is never assigned in this function —
    it stays at its initialiser ``0``.  So the table is unreachable from this
    datapack and the attenuation value is not recoverable.  Both are recorded
    as unresolved.
    """

    name = "AALCBIAS"
    title = "ET-199 ALC Mod Driver Bias Calibration"
    datapack_name = "aalcbias.000"
    required_ete = ("DIGITAL VOLT METER",)
    DISPATCH_SOURCE = "AALCBIAS.DLL 0001:1bfa (var 0x6d40)"

    ACTION_ENUM = {
        "ALC_DRVR_BIAS_HKUP": 1,
        "ALC_MOD_DRIVER_BIAS_CAL": 2,
        "STORE": 3,
    }
    ENUM_KIND = {1: Kind.SETUP, 2: Kind.DAC, 3: Kind.SETUP}

    #: Sent in ``setup()``, in code order.
    SETUP_COMMANDS: tuple[tuple[str, str], ...] = (
        ("DIAG:BLOC:LNF:AUTO OFF", "AALCBIAS.DLL 1000:1454"),
        ("DIAG:BLOC:ABUS OP_LOOP_INT;", "AALCBIAS.DLL 1000:164f"),
        ("DIAG:BLOC:IQ:ATTEN:AUTO OFF;", "AALCBIAS.DLL 1000:1687"),
        ("DIAG:BLOC:ABUS OP_POW_REF_1;", "AALCBIAS.DLL 1000:18ab"),
    )

    #: Sent in ``teardown()``, in code order.
    TEARDOWN_COMMANDS: tuple[tuple[str, str], ...] = (
        ("DIAG:BLOC:IQ:ATT:AUTO ON;", "AALCBIAS.DLL 1000:1a95"),
        ("DIAG:BLOC:ABUS ABUS_DISABLE;", "AALCBIAS.DLL 1000:1ab0"),
    )

    UNRESOLVED = (
        "AALCBIAS.DLL 1000:16e2  strcat(\"DIAG:BLOC:I:ATTEN \", itoa(<jump-table value>))",
        "AALCBIAS.DLL 1000:1724  strcat(\"DIAG:BLOC:Q:ATTEN \", itoa(<jump-table value>))",
        "AALCBIAS.DLL 1000:12b4  25-iteration bias search (decompiler failed on the switch at 0x16af)",
    )

    def setup(self) -> None:
        super().setup()
        for command, source in self.SETUP_COMMANDS:
            self.transport.write(command, source=source)

    def teardown(self) -> None:
        for command, source in self.TEARDOWN_COMMANDS:
            self.transport.write(command, source=source)
        super().teardown()


# ---------------------------------------------------------------------------
# AALCADJ
# ---------------------------------------------------------------------------


class Aalcadj(Adjustment):
    """ALC Adjustments — ALC detector sensitivity.

    Dispatch ladder: ``AALCADJ.DLL`` segment 4, code ``0x1a38``-``0x1a92``,
    dispatch variable ``0x72c4``.  Enums: ``ALC_HKUP``=1,
    ``ALC_CALIBRATION``=2, ``STORE``=3.

    ``aalcadj.000`` carries no limits.

    ``tools/sends.py`` finds exactly one complete send in the whole DLL —
    the prompt literal ``CAL`` at ``0004:0df6`` — so this adjustment has no
    recoverable DUT command beyond the shared preamble.  Its calibration work
    goes through ``ALC_DET,%10.10lf`` (segment 8 offsets ``0x34dc`` and
    ``0x34ff``), which is ``sprintf``-built, and through the DAC accessors.

    The DLL's own out-of-spec message, verbatim (segment 8 offset ``0x36a1``)::

        ALC Reference Dac Sensitivity is out-of-spec! Gain: '%lf', I = '%d'

    and its progress labels: ``ALC CIRCUIT LINEAR POWER CAL`` (``0x3383``),
    ``POWER CAL`` (``0x3396``), ``CALIBRATION`` (``0x3711``).
    """

    name = "AALCADJ"
    title = "ALC Adjustments"
    datapack_name = "aalcadj.000"
    required_ete = ("POWER METER", "SPECTRUM ANALYZER")
    DISPATCH_SOURCE = "AALCADJ.DLL 0004:1a38 (var 0x72c4)"

    ACTION_ENUM = {"ALC_HKUP": 1, "ALC_CALIBRATION": 2, "STORE": 3}
    ENUM_KIND = {1: Kind.SETUP, 2: Kind.DAC, 3: Kind.SETUP}

    OUT_OF_SPEC_MESSAGE = (
        "ALC Reference Dac Sensitivity is out-of-spec! Gain: '%lf', I = '%d' "
    )
    UNRESOLVED = (
        "AALCADJ.DLL 0008:34dc  sprintf(\"ALC_DET,%10.10lf\", <computed>)",
        "AALCADJ.DLL 0008:34ff  sprintf(\"ALC_DET,%10.10lf\", <computed>)",
    )


# ---------------------------------------------------------------------------
# APLA_VSA
# ---------------------------------------------------------------------------


class AplaVsa(Adjustment):
    """POWER LEVEL ACCURACCY (COMBINED) — absolute power level.

    Dispatch ladder: ``APLA_VSA.DLL`` segment 2, code ``0x0ba2``-``0x0bfc``,
    dispatch variable ``0x6354``.  Enums: ``HOOKUP``=1, ``MEASPWR``=2,
    ``STORE``=8.

    The enum for ``STORE`` is **8**, not 3.  The ladder assigns 1, 2 and then
    8; enums 3-7 are never assigned by this DLL.  A port that assumed a
    contiguous 1-2-3 table would silently mis-dispatch the store step.

    ``apla_vsa.000`` has three rows, all with ``ll=0.5``, ``ul=1.0`` and
    ``units=**`` — a pass/fail ratio, not a physical quantity.

    Most of this DLL's complete sends go to the *vector signal analyser*
    (buffer ``0x638e``): ``INSTRUMENT MODE=SCALAR``, ``RECEIVER TYPE=HIGH``,
    ``RECEIVER TYPE=LOW``, ``FFT WINDOW TYPE=FLATTOP``, ``RBW=AUTO OFF``,
    ``ARB RBW=ON``, ``AVG=ON``, ``AVERAGE TYPE=POWER``,
    ``AVERAGE ACTION=NORMAL``, ``FAST AVERAGE=ON``,
    ``TRACE 1 MARKER OFFSET=OFF``, ``MARKER Y``,
    ``MARKER TO REFERENCE=TRACE 1``, ``TRACE 1 MARKER OFFSET=ON``,
    ``TRACE 1 MARKER OFFSET=ZERO``, ``CALC1:MARK:MAX:TRAC ON``.
    Those are recorded in :attr:`ANALYSER_COMMANDS` for provenance but are not
    emitted, because this port drives the DUT only.

    Only two complete sends target the DUT, both in ``FUN_1003_0207``:
    ``DIAG:BLOC:LNF:AUTO OFF`` (``0003:043f``) and
    ``DIAG:BLOC:LNF:AUTO ON`` (``0003:0472``).
    """

    name = "APLA_VSA"
    title = "POWER LEVEL ACCURACCY (COMBINED)"
    datapack_name = "apla_vsa.000"
    required_ete = ("POWER METER", "VEC. SIG. ANALYZER")
    DISPATCH_SOURCE = "APLA_VSA.DLL 0002:0ba2 (var 0x6354)"

    ACTION_ENUM = {"HOOKUP": 1, "MEASPWR": 2, "STORE": 8}
    ENUM_KIND = {1: Kind.SETUP, 2: Kind.POWER, 8: Kind.SETUP}

    #: Enums the ladder never assigns; recorded so a reviewer can see the gap.
    UNUSED_ENUMS = (3, 4, 5, 6, 7)

    LNF_OFF_SOURCE = "APLA_VSA.DLL 0003:043f"
    LNF_ON_SOURCE = "APLA_VSA.DLL 0003:0472"

    #: Analyser commands, recovered but not emitted (they go to the VSA).
    ANALYSER_COMMANDS: tuple[tuple[str, str], ...] = (
        ("INSTRUMENT MODE=SCALAR", "APLA_VSA.DLL 0002:10bb"),
        ("RECEIVER TYPE=HIGH", "APLA_VSA.DLL 0002:10f7"),
        ("RECEIVER TYPE=LOW", "APLA_VSA.DLL 0002:1120"),
        ("FFT WINDOW TYPE=FLATTOP", "APLA_VSA.DLL 0002:1221"),
        ("RBW=AUTO OFF", "APLA_VSA.DLL 0002:1248"),
        ("ARB RBW=ON", "APLA_VSA.DLL 0002:126f"),
        ("AVG=ON", "APLA_VSA.DLL 0002:133d"),
        ("AVERAGE TYPE=POWER", "APLA_VSA.DLL 0002:1364"),
        ("AVERAGE ACTION=NORMAL", "APLA_VSA.DLL 0002:1382"),
        ("FAST AVERAGE=ON", "APLA_VSA.DLL 0002:13b2"),
        ("TRACE 1 MARKER OFFSET=OFF", "APLA_VSA.DLL 0002:1778"),
        ("MARKER Y", "APLA_VSA.DLL 0002:188c"),
        ("MARKER TO REFERENCE=TRACE 1", "APLA_VSA.DLL 0002:1931"),
        ("TRACE 1 MARKER OFFSET=ON", "APLA_VSA.DLL 0002:1957"),
        ("TRACE 1 MARKER OFFSET=ZERO", "APLA_VSA.DLL 0002:197d"),
        ("CALC1:MARK:MAX:TRAC ON", "APLA_VSA.DLL 0002:143e"),
    )

    def setup(self) -> None:
        super().setup()
        self.transport.write("DIAG:BLOC:LNF:AUTO OFF", source=self.LNF_OFF_SOURCE)

    def teardown(self) -> None:
        self.transport.write("DIAG:BLOC:LNF:AUTO ON", source=self.LNF_ON_SOURCE)
        super().teardown()


# ---------------------------------------------------------------------------
# AALCFLT
# ---------------------------------------------------------------------------


class Aalcflt(Adjustment):
    """ET-199 ALC Mod Flatness Calibration — ALC modulator flatness.

    Dispatch ladder: ``AALCFLT.DLL`` segment 2, code ``0x0cfd``-``0x0d57``,
    dispatch variable ``0x6ce4``.  Enums: ``HOOKUP``=1, ``ALC_CAL``=2,
    ``LNF_CAL``=3, ``STORE``=4.

    ``aalcflt.000`` carries no limits.

    All complete sends live in ``FUN_1002_00c4`` and go to buffer ``0x6ce6``.
    In code order:

    1. ``DIAG:BLOC:LNF:AUTO OFF`` (``0x040e``)
    2. ``DIAG:BLOC:LNF:AUTO ON`` (``0x04b1``)
    3. ``DIAG:BLOC:IQ:ATT:AUTO ON;`` (``0x050c``)
    4. ``DIAG:BLOC:LNF:AUTO ON`` (``0x053b``)
    5. ``DIAG:BLOC:IQ:ATTEN:AUTO OFF;`` (``0x0817``)

    ``LNF:AUTO ON`` appears twice.  That is not a transcription error — the
    DLL sends it at ``0x04b1`` and again at ``0x053b``, with the IQ
    attenuation re-enable between them.  Both are emitted, in order, because
    the instrument's state machine may depend on the repetition.

    ``DIAG:BLOC:I:ATTEN <n>`` (``0x0872``) and ``DIAG:BLOC:Q:ATTEN <n>``
    (``0x08b4``) are three-argument sends with a computed value, so they are
    recorded as unresolved.
    """

    name = "AALCFLT"
    title = "ET-199 ALC Mod Flatness Calibration"
    datapack_name = "aalcflt.000"
    required_ete = ("POWER METER", "SPECTRUM ANALYZER")
    DISPATCH_SOURCE = "AALCFLT.DLL 0002:0cfd (var 0x6ce4)"

    ACTION_ENUM = {"HOOKUP": 1, "ALC_CAL": 2, "LNF_CAL": 3, "STORE": 4}
    ENUM_KIND = {1: Kind.SETUP, 2: Kind.DAC, 3: Kind.DAC, 4: Kind.SETUP}

    #: Sent in ``setup()``, in code order.  ``LNF:AUTO ON`` really is sent twice.
    SETUP_COMMANDS: tuple[tuple[str, str], ...] = (
        ("DIAG:BLOC:LNF:AUTO OFF", "AALCFLT.DLL 0002:040e"),
        ("DIAG:BLOC:LNF:AUTO ON", "AALCFLT.DLL 0002:04b1"),
        ("DIAG:BLOC:IQ:ATT:AUTO ON;", "AALCFLT.DLL 0002:050c"),
        ("DIAG:BLOC:LNF:AUTO ON", "AALCFLT.DLL 0002:053b"),
        ("DIAG:BLOC:IQ:ATTEN:AUTO OFF;", "AALCFLT.DLL 0002:0817"),
    )

    UNRESOLVED = (
        "AALCFLT.DLL 0002:0872  strcat(\"DIAG:BLOC:I:ATTEN \", itoa(<computed>))",
        "AALCFLT.DLL 0002:08b4  strcat(\"DIAG:BLOC:Q:ATTEN \", itoa(<computed>))",
    )

    def setup(self) -> None:
        super().setup()
        for command, source in self.SETUP_COMMANDS:
            self.transport.write(command, source=source)


# ---------------------------------------------------------------------------
# AAMGN
# ---------------------------------------------------------------------------


class Aamgn(Adjustment):
    """ET-199 AM Gain Calibration — the two AM gain DACs.

    Dispatch ladder: ``AAMGN.DLL`` segment 2, code ``0x0e1f``-``0x0e79``,
    dispatch variable ``0x3dc0``.  Enums: ``AM_GAIN_HKUP``=1,
    ``AM_DAC_1_GAIN``=2, ``AM_DAC_2_GAIN``=3, ``STORE``=4.

    ``aamgn.000`` is the only adjustment in this group with real numeric
    limits: both gain rows are ``-10.1`` to ``-9.9`` ``DBM``, a ±0.1 dB window
    around -10 dBm.

    ``tools/sends.py`` finds only the prompt literal ``CAL`` (``0002:0300``
    and ``0002:043c``) and a path separator — no complete DUT command beyond
    the shared preamble.  The gain search writes through the DAC accessors and
    through ``sprintf``-built commands that are not recoverable.
    """

    name = "AAMGN"
    title = "ET-199 AM Gain Calibration"
    datapack_name = "aamgn.000"
    required_ete = ("DIGITAL VOLT METER",)
    DISPATCH_SOURCE = "AAMGN.DLL 0002:0e1f (var 0x3dc0)"

    ACTION_ENUM = {
        "AM_GAIN_HKUP": 1,
        "AM_DAC_1_GAIN": 2,
        "AM_DAC_2_GAIN": 3,
        "STORE": 4,
    }
    ENUM_KIND = {1: Kind.SETUP, 2: Kind.DAC, 3: Kind.DAC, 4: Kind.SETUP}
