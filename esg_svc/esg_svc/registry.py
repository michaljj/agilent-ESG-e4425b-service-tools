"""The E4425B procedure inventory.

Transcribed from the shipped configuration files, not inferred:

* ``HP_SVC/ESG_APDP/Test.ini``   -> ``[E4425B]`` section, 18 performance tests
* ``HP_SVC/ESG_APDP/Adjust.ini`` -> ``[E4425B]`` section, 28 adjustments
* ``HP_SVC/ESG_APDP/Dut.txt``    -> model -> datapack extension mapping
* ``HP_SVC/ESG_APDP/devices.ini``-> model -> driver DLL and default HP-IB address

Each entry records the datapack file the original software loads for this
model.  The datapack is the authority for datapoints and limits; this module
only records *which* file and *in what order*.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

MODEL = "E4425B"

#: ``Dut.txt``: E4425B appears in three model groups.  The group that contains
#: E4425B alone is extension 3; the group with E4436B is 14; the five-model
#: group is 17.  A datapack is looked up by trying the model's own extension
#: first and falling back to the shared ``.000`` file.
DATAPACK_EXTENSIONS = ("003", "014", "017", "000")

#: ``devices.ini``: ``E4425B=19,DRV4400B.dll``
DEFAULT_HPIB_ADDRESS = 19
DRIVER_DLL = "DRV4400B.dll"


class Kind(str, Enum):
    """Which configuration file a procedure came from."""

    TEST = "test"
    ADJUSTMENT = "adjustment"


@dataclass(frozen=True)
class ProcedureSpec:
    """One row of ``Test.ini`` or ``Adjust.ini``."""

    name: str
    kind: Kind
    datapack: str
    #: 1-based position in the original file, so reports can be ordered the
    #: same way the original software ordered them.
    order: int
    #: ``description=`` value from the ini file, verbatim.
    description: str = ""

    @property
    def key(self) -> str:
        return f"{self.kind.value}:{self.name}"


#: ``Test.ini`` ``[E4425B]``, in file order.  The datapack column is the value
#: the original software passes to the test DLL for this model.
TESTS: tuple[ProcedureSpec, ...] = (
    ProcedureSpec("PFMACCY", Kind.TEST, "pfmaccy.000", 1, "INTERNAL FM ACCURACY"),
    ProcedureSpec("PFMDIST", Kind.TEST, "pfmdist.017", 2, "INTERNAL FM DISTORTION"),
    ProcedureSpec("PAMACCY", Kind.TEST, "pamaccy.014", 3, "INTERNAL AM ACCURACY"),
    ProcedureSpec("PAMDIST", Kind.TEST, "pamdist.014", 4, "INTERNAL AM DISTORTION"),
    ProcedureSpec("PPMACCY", Kind.TEST, "ppmaccy.000", 5, "PHASE MODULATION ACCURACY"),
    ProcedureSpec("PPMDIS", Kind.TEST, "ppmdis.017", 6, "PHASE MODULATION DISTORTION"),
    ProcedureSpec("PFMFRSP", Kind.TEST, "pfmfrsp.000", 7, "FM FREQUENCY RESPONSE"),
    ProcedureSpec("PAMFRSP", Kind.TEST, "pamfrsp.014", 8, "AM FREQUENCY RESPONSE"),
    ProcedureSpec("PPMFRSP", Kind.TEST, "ppmfrsp.000", 9, "PM FREQUENCY RESPONSE"),
    ProcedureSpec("PDCFM", Kind.TEST, "pdcfm.014", 10, "DCFM FREQUENCY OFFSET"),
    ProcedureSpec("PHAR", Kind.TEST, "phar.014", 11, "HARMONICS"),
    ProcedureSpec("PNHAR", Kind.TEST, "pnhar.014", 12, "NONHARMONICS"),
    ProcedureSpec("PPLA_VSA", Kind.TEST, "ppla_vsa.014", 13, "POWER LEVEL ACCURACY"),
    ProcedureSpec("PPLS", Kind.TEST, "ppls.003", 14, "PULSE ON/OFF RATIO"),
    ProcedureSpec("PRSEFALL", Kind.TEST, "prsefall.003", 15, "PULSE RISE/FALL TIME (1E6)"),
    ProcedureSpec("PSAMYO", Kind.TEST, "psamyo.000", 16, "SAMPLER/YO DRIVER BOARDS CHECK"),
    ProcedureSpec("PFRACN", Kind.TEST, "pfracn.000", 17, "FRAC N BOARD CHECK"),
    ProcedureSpec("UABUS", Kind.TEST, "uabus.000", 18, "ANALOG BUS UTILITY"),
)

#: ``Adjust.ini`` ``[E4425B]``, in file order.  Every adjustment uses the
#: ``.000`` datapack.
ADJUSTMENTS: tuple[ProcedureSpec, ...] = (
    ProcedureSpec("AABUSCAL", Kind.ADJUSTMENT, "aabuscal.000", 1, "ANALOG BUS ADC"),
    ProcedureSpec("APRETUNE", Kind.ADJUSTMENT, "apretune.000", 2, "PRETUNE CAL."),
    ProcedureSpec("AVCOBIAS", Kind.ADJUSTMENT, "avcobias.000", 3, "VCO BIAS POT ADJ."),
    ProcedureSpec("AINTSRC", Kind.ADJUSTMENT, "aintsrc.000", 4, "INTERNAL SOURCE CAL."),
    ProcedureSpec("AKVFRQ", Kind.ADJUSTMENT, "akvfrq.000", 5, "KV VS FREQUENCY CAL."),
    ProcedureSpec("ATBASE", Kind.ADJUSTMENT, "atbase.000", 6, "TIME BASE DAC CAL."),
    ProcedureSpec("AFMOFS", Kind.ADJUSTMENT, "afmofs.000", 7, "FM SCALE DAC OFFSET CAL."),
    ProcedureSpec("AFMPATH", Kind.ADJUSTMENT, "afmpath.000", 8, "FM PATH OFFSET CAL."),
    ProcedureSpec("AFMBNDOF", Kind.ADJUSTMENT, "afmbndof.000", 9, "FM IN-BAND DAC OFFSET CAL."),
    ProcedureSpec("AFMINV", Kind.ADJUSTMENT, "afminv.000", 10, "FM INVERTING AMP OFFSET CAL."),
    ProcedureSpec("AFMRTO", Kind.ADJUSTMENT, "afmrto.000", 11, "FM1/2 PATH RATIO GAIN CAL."),
    ProcedureSpec("AMDSRCGN", Kind.ADJUSTMENT, "amdsrcgn.000", 12, "MOD SOURCE RELATIVE GAIN CAL."),
    ProcedureSpec("AFMLORTE", Kind.ADJUSTMENT, "afmlorte.000", 13, "FM/PM OB CAL."),
    ProcedureSpec("AYOFREQ", Kind.ADJUSTMENT, "ayofreq.000", 14, "FM/PM YO FREQUENCY COMP CAL."),
    ProcedureSpec("ADCFM", Kind.ADJUSTMENT, "adcfm.000", 15, "DCFM CAL."),
    ProcedureSpec("ALFOUT", Kind.ADJUSTMENT, "alfout.000", 16, "LF OUTPUT CAL."),
    ProcedureSpec("APKDET", Kind.ADJUSTMENT, "apkdet.000", 17, "EXTERNAL INPUT PEAK DETECTOR CAL."),
    ProcedureSpec("AAUDPTH", Kind.ADJUSTMENT, "aaudpth.000", 18, "AM AUDIO PATH OFFSET CAL."),
    ProcedureSpec("ABRSTMD", Kind.ADJUSTMENT, "abrstmd.000", 19, "BURST MODULATOR CAL."),
    ProcedureSpec("AVBLOMX", Kind.ADJUSTMENT, "avblomx.000", 20, "VBLO MIXER BIAS CAL."),
    ProcedureSpec("AGAIN", Kind.ADJUSTMENT, "again.000", 21, "GAIN ADJUST CAL."),
    ProcedureSpec("ALNFGAIN", Kind.ADJUSTMENT, "alnfgain.000", 22, "LNF GAIN ADJUST."),
    ProcedureSpec("AALCBIAS", Kind.ADJUSTMENT, "aalcbias.000", 23, "ALC MOD DRIVER BIAS CAL."),
    ProcedureSpec("AALCADJ", Kind.ADJUSTMENT, "aalcadj.000", 24, "ALC CAL."),
    ProcedureSpec("APLA_VSA", Kind.ADJUSTMENT, "apla_vsa.000", 25, "POWER LEVEL ACCURACY CAL."),
    ProcedureSpec("ALVLMTR", Kind.ADJUSTMENT, "alvlmtr.000", 26, "LEVEL METER CAL"),
    ProcedureSpec("AALCFLT", Kind.ADJUSTMENT, "aalcflt.000", 27, "ALC MOD FLATNESS CAL."),
    ProcedureSpec("AAMGN", Kind.ADJUSTMENT, "aamgn.000", 28, "AM GAIN CAL."),
)

ALL: tuple[ProcedureSpec, ...] = TESTS + ADJUSTMENTS

_BY_NAME = {spec.name.upper(): spec for spec in ALL}


def find(name: str) -> ProcedureSpec:
    """Look up a procedure by name, case-insensitively."""
    try:
        return _BY_NAME[name.upper()]
    except KeyError:
        raise KeyError(f"unknown E4425B procedure: {name!r}") from None


def names() -> tuple[str, ...]:
    return tuple(spec.name for spec in ALL)
