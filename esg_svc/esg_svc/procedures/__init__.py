"""E4425B procedures.

Each module ports one procedure from the original ESG_AP/DP package.  A module
exposes:

* ``ACTION_ENUM`` — the ACTION name to dispatch enum recovered from the DLL.
* ``ENUM_KIND`` — what each enum means (measurement, lock check, setup).
* ``<Name>`` — the ``Procedure`` subclass.

Only procedures whose dispatch table has been recovered from the binary are
registered here.  A procedure that is not registered is not ported, and the
runner will refuse to run it rather than guess.
"""

from __future__ import annotations

from .adj_alc import (
    Aalcbias,
    Aalcadj,
    Aalcflt,
    Aamgn,
    AplaVsa,
)
from .adj_audio import (
    Aaudpth,
    Abrstmd,
    Again,
    Alfout,
    Alnfgain,
    Alvlmtr,
    Apkdet,
    Avblomx,
)
from .adj_fm import (
    Adcfm,
    Afmbndof,
    Afminv,
    Afmlorte,
    Afmofs,
    Afmpath,
    Afmrto,
    Amdsrcgn,
    Ayofreq,
)
from .adj_source import (
    Aabuscal,
    Aintsrc,
    Akvfrq,
    Apretune,
    Atbase,
    Avcobias,
)
from .adjust import Adjustment, AdjustPoint, Kind as AdjustKind
from .base import (
    DatapointResult,
    Outcome,
    Procedure,
    ProcedureResult,
)
from .modtest import ModTest
from .modtests import (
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
from .phar import Phar, UnlockError
from .pfracn import Pfracn
from .pnhar import Pnhar
from .ppla_vsa import PplaVsa
from .ppls import Ppls
from .prsefall import Prsefall
from .psamyo import Psamyo
from .uabus import Uabus

#: Procedure name -> class, for every ported procedure.
#: The 18 performance tests, in ``Test.ini`` ``[E4425B] Tests=`` order.  This
#: order is authoritative: the original Test Executive runs the list as written
#: and never re-sorts it, so a report is only comparable if the order matches.
TESTS: tuple[str, ...] = (
    "PFMACCY",
    "PFMDIST",
    "PAMACCY",
    "PAMDIST",
    "PPMACCY",
    "PPMDIS",
    "PFMFRSP",
    "PAMFRSP",
    "PPMFRSP",
    "PDCFM",
    "PHAR",
    "PNHAR",
    "PPLA_VSA",
    "PPLS",
    "PRSEFALL",
    "PSAMYO",
    "PFRACN",
    "UABUS",
)

#: The 28 adjustments, in ``Adjust.ini`` ``[E4425B]`` key order.  That section has
#: no ``Tests=`` line, so file order is the only sequence the original had.
ADJUSTMENTS: tuple[str, ...] = (
    "AABUSCAL",
    "APRETUNE",
    "AVCOBIAS",
    "AINTSRC",
    "AKVFRQ",
    "ATBASE",
    "AFMOFS",
    "AFMPATH",
    "AFMBNDOF",
    "AFMINV",
    "AFMRTO",
    "AMDSRCGN",
    "AFMLORTE",
    "AYOFREQ",
    "ADCFM",
    "ALFOUT",
    "APKDET",
    "AAUDPTH",
    "ABRSTMD",
    "AVBLOMX",
    "AGAIN",
    "ALNFGAIN",
    "AALCBIAS",
    "AALCADJ",
    "APLA_VSA",
    "ALVLMTR",
    "AALCFLT",
    "AAMGN",
)

REGISTRY: dict[str, type[Procedure]] = {
    "AABUSCAL": Aabuscal,
    "AALCADJ": Aalcadj,
    "AALCBIAS": Aalcbias,
    "AALCFLT": Aalcflt,
    "AAMGN": Aamgn,
    "AAUDPTH": Aaudpth,
    "ABRSTMD": Abrstmd,
    "ADCFM": Adcfm,
    "AGAIN": Again,
    "AFMBNDOF": Afmbndof,
    "AFMINV": Afminv,
    "AFMLORTE": Afmlorte,
    "AFMOFS": Afmofs,
    "AFMPATH": Afmpath,
    "AFMRTO": Afmrto,
    "AINTSRC": Aintsrc,
    "ALFOUT": Alfout,
    "ALNFGAIN": Alnfgain,
    "ALVLMTR": Alvlmtr,
    "AMDSRCGN": Amdsrcgn,
    "APKDET": Apkdet,
    "APLA_VSA": AplaVsa,
    "AVBLOMX": Avblomx,
    "AYOFREQ": Ayofreq,
    "AKVFRQ": Akvfrq,
    "APRETUNE": Apretune,
    "ATBASE": Atbase,
    "AVCOBIAS": Avcobias,
    "PAMACCY": Pamaccy,
    "PAMDIST": Pamdist,
    "PAMFRSP": Pamfrsp,
    "PDCFM": Pdcfm,
    "PFMACCY": Pfmaccy,
    "PFMDIST": Pfmdist,
    "PFMFRSP": Pfmfrsp,
    "PFRACN": Pfracn,
    "PHAR": Phar,
    "PNHAR": Pnhar,
    "PPLA_VSA": PplaVsa,
    "PPLS": Ppls,
    "PPMACCY": Ppmaccy,
    "PPMDIS": Ppmdis,
    "PPMFRSP": Ppmfrsp,
    "PRSEFALL": Prsefall,
    "PSAMYO": Psamyo,
    "UABUS": Uabus,
}

__all__ = [
    "Aabuscal",
    "Aalcadj",
    "Aalcbias",
    "Aalcflt",
    "Aamgn",
    "Aaudpth",
    "Abrstmd",
    "Adcfm",
    "Again",
    "Alfout",
    "Alnfgain",
    "Alvlmtr",
    "Apkdet",
    "AplaVsa",
    "Avblomx",
    "Afmbndof",
    "Afminv",
    "Afmlorte",
    "Afmofs",
    "Afmpath",
    "Afmrto",
    "Amdsrcgn",
    "Ayofreq",
    "AdjustKind",
    "AdjustPoint",
    "Adjustment",
    "Aintsrc",
    "Akvfrq",
    "Apretune",
    "Atbase",
    "Avcobias",
    "DatapointResult",
    "Outcome",
    "Procedure",
    "ProcedureResult",
    "ModTest",
    "Pamaccy",
    "Pamdist",
    "Pamfrsp",
    "Pdcfm",
    "Pfmaccy",
    "Pfmdist",
    "Pfmfrsp",
    "Phar",
    "Pfracn",
    "Pnhar",
    "PplaVsa",
    "Ppls",
    "Ppmaccy",
    "Ppmdis",
    "Ppmfrsp",
    "Prsefall",
    "Psamyo",
    "Uabus",
    "UnlockError",
    "REGISTRY",
    "TESTS",
    "ADJUSTMENTS",
]
