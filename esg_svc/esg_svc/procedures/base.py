"""Procedure framework.

A *procedure* is one entry from ``Test.ini`` or ``Adjust.ini``: a performance
test (``PFMACCY``, ``PHAR``, ...) or an adjustment (``APRETUNE``, ``AALCADJ``,
...).  Each procedure:

1. reads its datapack to get the datapoints and limits,
2. drives the instrument through a fixed SCPI sequence,
3. obtains a measurement for each datapoint (from the instrument, from a
   power meter, or from the operator),
4. compares the measurement against the datapack limits,
5. records PASS/FAIL per datapoint.

The original software implements this in 16-bit DLLs with a shared harness
(``TSMEASURE`` in each test DLL) plus per-test logic.  This module reproduces
the harness contract; each concrete procedure supplies the SCPI sequence and
the measurement interpretation.

Design rules that come from the original:

* A procedure never invents a command.  Every ``write``/``query`` carries a
  ``source`` naming the disassembly address that justifies it.
* Limits come only from the datapack.  A procedure may not hard-code a limit.
* A datapoint whose ``PRT`` is ``NON`` is measured but not printed; ``ALL`` is
  measured and printed.  A row whose limits are both absent is a setup step:
  the datapack says so structurally, because every measured row in every
  shipped file carries at least one limit.  :data:`SETUP_ROWS` additionally
  names the setup rows by name for the procedures whose DLL confirms them, so
  a setup row can never be mistaken for an unmeasured-but-expected value.
* A datapoint whose ``OPTION`` tag is not enabled on the instrument is skipped.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum

from ..datapacks.parser import Datapack, Datapoint, TestBlock
from ..transport.base import Transport


#: Datapoint names that are always a setup or bookkeeping step.
SETUP_ROWS: frozenset[str] = frozenset({"STORE", "ERROR CHECK"})

#: Suffix and exact name that mark a hookup row.  The datapacks spell it both
#: ways: ``HOOKUP`` alone, and ``<something>_HKUP``.
HOOKUP_SUFFIX = "_HKUP"
HOOKUP_NAME = "HOOKUP"


def is_setup_row(datapoint: Datapoint) -> bool:
    """True when a datapoint is a setup step rather than a measurement.

    The name decides, NOT the absence of limits.  An adjustment's calibration
    rows carry no limits because there is nothing to compare against -- the
    value *is* the answer to be written into the instrument -- so treating "no
    limits" as "setup" silently discarded 40 real calibration datapoints,
    including ``PRETUNE_CAL``, ``YO_GAIN``, ``ALC_CALIBRATION``, ``ALC_CAL`` and
    ``LNF_CAL``.  A procedure whose entire purpose was those rows then reported
    ``PASSED`` having done nothing at all.

    A setup row is one the original also did not print: ``HOOKUP``, any
    ``*_HKUP`` warm-up step, ``STORE`` and ``ERROR CHECK``.  Everything else is
    measured, with or without limits.
    """
    name = datapoint.name.strip().upper()
    if name in SETUP_ROWS or name == HOOKUP_NAME:
        return True
    return name.endswith(HOOKUP_SUFFIX)


class Outcome(str, Enum):
    """Result of one datapoint."""

    PASS = "PASS"
    FAIL = "FAIL"
    SKIPPED = "SKIPPED"
    ERROR = "ERROR"


@dataclass
class DatapointResult:
    """The measured outcome for one datapoint."""

    datapoint: Datapoint
    outcome: Outcome
    measured: float | None = None
    units: str | None = None
    note: str | None = None

    def render(self) -> str:
        value = "-" if self.measured is None else f"{self.measured:g}"
        units = self.units or ""
        limits = []
        if self.datapoint.ll is not None:
            limits.append(f">={self.datapoint.ll:g}")
        if self.datapoint.ul is not None:
            limits.append(f"<={self.datapoint.ul:g}")
        limit_text = " ".join(limits) or "no limits"
        note = f"  ({self.note})" if self.note else ""
        return (
            f"{self.datapoint.index:3d}  {self.datapoint.name:<24s} "
            f"{value:>12s} {units:<6s} {limit_text:<20s} {self.outcome.value}{note}"
        )


@dataclass
class ProcedureResult:
    """Result of running one procedure."""

    name: str
    title: str
    results: list[DatapointResult] = field(default_factory=list)
    error: str | None = None

    @property
    def passed(self) -> bool:
        """True only when the procedure ran and every *measurable* row passed.

        A skipped measurement is NOT a pass.  Skipping means the value was never
        obtained, so the procedure's correctness is unknown; on an adjustment a
        skipped datapoint means the values written afterwards were computed
        without it.

        Setup rows are skipped by design and do not count: UABUS has nothing but
        setup rows and therefore passes, while PSAMYO with no provider skips its
        measurements and does not.
        """
        return self.error is None and not self.failed_count and not self.skipped_count

    @property
    def skipped_count(self) -> int:
        """Skipped rows that were supposed to be measured."""
        return sum(
            1
            for r in self.results
            if r.outcome is Outcome.SKIPPED and not is_setup_row(r.datapoint)
        )

    @property
    def failed_count(self) -> int:
        return sum(1 for r in self.results if r.outcome is Outcome.FAIL)

    @property
    def passed_count(self) -> int:
        return sum(1 for r in self.results if r.outcome is Outcome.PASS)

    def render(self) -> str:
        lines = [f"=== {self.name}: {self.title} ==="]
        if self.error:
            lines.append(f"  ERROR: {self.error}")
        lines.extend("  " + r.render() for r in self.results)
        verdict = "PASSED" if self.passed else "FAILED"
        lines.append(
            f"  {verdict}: {self.passed_count} passed, {self.failed_count} failed"
        )
        return "\n".join(lines)


class Procedure(ABC):
    """Base class for one performance test or adjustment."""

    #: ``Test.ini`` / ``Adjust.ini`` key, e.g. ``"PHAR"``.
    name: str = ""
    #: Human-readable title, taken from the datapack block title.
    title: str = ""
    #: Datapack filename, e.g. ``"phar.014"``.
    datapack_name: str = ""
    #: Option tags this procedure requires on the instrument.
    required_options: tuple[str, ...] = ()

    def __init__(self, datapack: Datapack, transport: Transport) -> None:
        self.datapack = datapack
        self.transport = transport
        self.block: TestBlock = datapack.block
        if not self.title:
            self.title = self.block.title

    # -- hooks ----------------------------------------------------------------

    @abstractmethod
    def run(self) -> ProcedureResult:
        """Execute the procedure and return per-datapoint results."""

    # -- helpers --------------------------------------------------------------

    def result(self) -> ProcedureResult:
        return ProcedureResult(name=self.name, title=self.title)

    def measure(self, datapoint: Datapoint) -> float:
        """Obtain the measurement for one datapoint.

        Concrete procedures override this when the measurement comes from a
        specific instrument or from the operator.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not implement measure()"
        )

    def evaluate(
        self, datapoint: Datapoint, measured: float | None
    ) -> DatapointResult:
        """Compare a measurement against the datapack limits."""
        if datapoint.option == "**" or datapoint.prt == "**":
            return DatapointResult(
                datapoint=datapoint,
                outcome=Outcome.SKIPPED,
                measured=measured,
                units=datapoint.units,
                note="setup step",
            )
        if measured is None:
            return DatapointResult(
                datapoint=datapoint,
                outcome=Outcome.SKIPPED,
                units=datapoint.units,
                note="no measurement",
            )
        outcome = Outcome.PASS if datapoint.in_limits(measured) else Outcome.FAIL
        return DatapointResult(
            datapoint=datapoint,
            outcome=outcome,
            measured=measured,
            units=datapoint.units,
        )

    def setup(self) -> None:
        """Put the instrument into a known state before the procedure runs."""

    def teardown(self) -> None:
        """Restore instrument state after the procedure runs."""

    def execute(self) -> ProcedureResult:
        """Run setup, the procedure body, and teardown, capturing errors.

        An operator abort is not an error: it propagates so the runner can
        stop the whole session instead of recording a partial result as if the
        procedure had finished.
        """
        from ..providers.base import MeasurementAborted

        try:
            self.setup()
            result = self.run()
        except MeasurementAborted:
            raise
        except Exception as exc:  # noqa: BLE001 - reported, not swallowed
            result = self.result()
            result.error = f"{type(exc).__name__}: {exc}"
        finally:
            try:
                self.teardown()
            except Exception:  # noqa: BLE001 - teardown must not mask the result
                pass
        return result
