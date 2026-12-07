"""The ten modulation tests, one class each.

Every class here is a thin declaration over :class:`~.modtest.ModTest`.  The
behaviour lives in the base class because the ten DLLs share it; what differs
is the datapack, the title, the required test equipment, and — for ``PDCFM``
only — two extra DUT commands.

Evidence for each declaration is in the module docstring of
:mod:`esg_svc.procedures.modtest` and in ``docs/procedure_surface.md``.
"""

from __future__ import annotations

from .modtest import ModTest


class Pfmaccy(ModTest):
    """INTERNAL FM ACC. (``pfmaccy.000``, TEST03)."""

    name = "PFMACCY"
    title = "INTERNAL FM ACC."
    datapack_name = "pfmaccy.000"
    required_ete = ("POWER METER", "UNIVERSAL COUNTER")


class Pfmdist(ModTest):
    """INTERNAL FM DIST. (``pfmdist.017``, TEST03)."""

    name = "PFMDIST"
    title = "INTERNAL FM DIST."
    datapack_name = "pfmdist.017"
    required_ete = ("POWER METER", "AUDIO ANALYZER")


class Pamaccy(ModTest):
    """INTERNAL AM ACC. (``pamaccy.014``, TEST04)."""

    name = "PAMACCY"
    title = "INTERNAL AM ACC."
    datapack_name = "pamaccy.014"
    required_ete = ("POWER METER", "AUDIO ANALYZER")
    low_vernier_guard = True


class Pamdist(ModTest):
    """INTERNAL AM DIST. (``pamdist.014``, TEST04)."""

    name = "PAMDIST"
    title = "INTERNAL AM DIST."
    datapack_name = "pamdist.014"
    required_ete = ("POWER METER", "AUDIO ANALYZER")
    low_vernier_guard = True


class Ppmaccy(ModTest):
    """INTERNAL PM ACC. (``ppmaccy.000``, TEST09)."""

    name = "PPMACCY"
    title = "INTERNAL PM ACC."
    datapack_name = "ppmaccy.000"
    required_ete = ("POWER METER", "AUDIO ANALYZER")


class Ppmdis(ModTest):
    """INTERNAL PM DIST. (``ppmdis.017``, TEST09)."""

    name = "PPMDIS"
    title = "INTERNAL PM DIST."
    datapack_name = "ppmdis.017"
    required_ete = ("POWER METER", "AUDIO ANALYZER")


class Pfmfrsp(ModTest):
    """FM FLATNESS (``pfmfrsp.000``, TEST07)."""

    name = "PFMFRSP"
    title = "FM FLATNESS"
    datapack_name = "pfmfrsp.000"
    required_ete = ("POWER METER", "AUDIO ANALYZER")


class Pamfrsp(ModTest):
    """AM FLATNESS (``pamfrsp.014``, TEST08)."""

    name = "PAMFRSP"
    title = "AM FLATNESS"
    datapack_name = "pamfrsp.014"
    required_ete = ("POWER METER", "AUDIO ANALYZER")


class Ppmfrsp(ModTest):
    """EXTERNAL PM FLAT. (``ppmfrsp.000``, TEST11)."""

    name = "PPMFRSP"
    title = "EXTERNAL PM FLAT."
    datapack_name = "ppmfrsp.000"
    required_ete = ("POWER METER", "AUDIO ANALYZER")


class Pdcfm(ModTest):
    """DCFM FREQ OFFSET TEST (``pdcfm.014``, TEST90).

    The only modulation test that sends DUT commands beyond the shared
    preamble.  ``PDCFM.DLL`` segment 1 function ``0x1308`` pushes
    ``:FM:EXT:COUP DC`` at ``0x1664`` and ``:FM:STATE ON`` at ``0x1676``.
    """

    name = "PDCFM"
    title = "DCFM FREQ OFFSET TEST"
    datapack_name = "pdcfm.014"
    required_ete = ("POWER METER", "UNIVERSAL COUNTER")
    extra_setup = (
        (":FM:EXT:COUP DC", "PDCFM.DLL 0001:1664"),
        (":FM:STATE ON", "PDCFM.DLL 0001:1676"),
    )
