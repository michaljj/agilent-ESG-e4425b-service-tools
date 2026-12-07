"""Sequencing for a full run.

Reproduces what ``testexec.exe`` does between loading a model and writing the
log:

* read the model's procedure lists from ``Test.ini`` and ``Adjust.ini``;
* resolve each name to a datapack in ``DataPackPath``;
* run the procedures **in the ini order** — the original never re-sorts;
* stop after the first failure when ``StopOnError`` is set;
* write the report in the format rebuilt in :mod:`esg_svc.report`.

The order matters and is taken as authoritative.  For E4425B ``Test.ini``
gives 18 names and ``Adjust.ini`` 28; both lists are read from disk rather
than hard-coded so a different model's ini file works unchanged.
"""

from __future__ import annotations

import configparser
import datetime as _dt
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from .datapacks.parser import Datapack, load as load_datapack
from .procedures import REGISTRY
from .procedures.base import Outcome, Procedure, ProcedureResult, is_setup_row
from .providers.base import MeasurementAborted, MeasurementProvider
from .report import Report, RunHeader, TestBlockReport
from .transport.base import Transport


def read_section(path: str | Path, section: str) -> dict[str, str]:
    """Read one ini section as a flat dict.

    The shipped files are Windows ini files with ``;`` comments and duplicate
    keys are not expected, so ``configparser`` with strict=False and
    interpolation disabled gives exactly the raw values.
    """
    parser = configparser.ConfigParser(
        strict=False, interpolation=None, delimiters=("=",)
    )
    parser.optionxform = str  # keep key case: "PFMACCY datapack" matters
    parser.read(path, encoding="latin-1")
    if not parser.has_section(section):
        raise KeyError(f"{path}: no section {section!r}")
    return dict(parser.items(section))


def procedure_names(section: dict[str, str]) -> list[str]:
    """Extract the ordered procedure list.

    ``Test.ini`` carries a ``Tests=`` key whose comma-separated value is the
    run order.  ``Adjust.ini`` has no such key, so its names come from the
    ``<NAME> datapack`` keys in file order — which is the same order the
    adjustment dialog presents.
    """
    if "Tests" in section:
        return [n.strip() for n in section["Tests"].split(",") if n.strip()]
    names: list[str] = []
    for key in section:
        if not key.endswith(" datapack"):
            continue
        name = key[: -len(" datapack")].strip()
        if name and name not in names:
            names.append(name)
    return names


def datapacks_for(section: dict[str, str]) -> dict[str, str]:
    """Map procedure name to its datapack filename."""
    result: dict[str, str] = {}
    for key, value in section.items():
        if key.endswith(" datapack"):
            result[key[: -len(" datapack")].strip()] = value.strip()
    return result


def descriptions_for(section: dict[str, str]) -> dict[str, str]:
    """Map procedure name to its ini description text."""
    result: dict[str, str] = {}
    for key, value in section.items():
        if key.endswith(" description"):
            result[key[: -len(" description")].strip()] = value.strip()
    return result


@dataclass
class RunItem:
    """One scheduled procedure."""

    name: str
    datapack_name: str
    description: str


@dataclass
class RunResult:
    """Everything one session produced."""

    report: Report
    results: list[ProcedureResult] = field(default_factory=list)
    aborted: bool = False
    #: Name of the procedure a ``StopOnError`` stop happened after.
    stopped_after: str | None = None

    @property
    def passed(self) -> bool:
        return not self.aborted and all(r.passed for r in self.results)


def plan(
    ini_path: str | Path,
    section: str,
    *,
    only: Iterable[str] | None = None,
) -> list[RunItem]:
    """Build the ordered run list for one model and one ini file."""
    section_map = read_section(ini_path, section)
    names = procedure_names(section_map)
    datapacks = datapacks_for(section_map)
    descriptions = descriptions_for(section_map)
    wanted = None if only is None else {n.upper() for n in only}
    items: list[RunItem] = []
    for name in names:
        if wanted is not None and name.upper() not in wanted:
            continue
        items.append(
            RunItem(
                name=name,
                datapack_name=datapacks.get(name, ""),
                description=descriptions.get(name, ""),
            )
        )
    return items


def build(
    item: RunItem,
    datapack_dir: str | Path,
    transport: Transport,
    provider: MeasurementProvider | None = None,
    *,
    counter_transport: Transport | None = None,
) -> Procedure:
    """Instantiate the registered procedure for one scheduled item."""
    cls = REGISTRY.get(item.name.upper())
    if cls is None:
        raise KeyError(f"no ported procedure registered for {item.name!r}")
    path = Path(datapack_dir) / item.datapack_name
    datapack: Datapack = load_datapack(path)
    if issubclass(cls, Procedure) and hasattr(cls, "__init__"):
        if counter_transport is not None:
            try:
                return cls(
                    datapack,
                    transport,
                    provider,
                    counter_transport=counter_transport,
                )  # type: ignore[call-arg]
            except TypeError:
                pass
        try:
            return cls(datapack, transport, provider)  # type: ignore[call-arg]
        except TypeError:
            pass
    return cls(datapack, transport)  # type: ignore[call-arg]


def block_from_result(
    item: RunItem, result: ProcedureResult, elapsed_s: float
) -> TestBlockReport:
    """Convert one procedure result into the log's per-test block."""
    rows: list[
        tuple[int, str, float | None, str | None, float | None, float | None, str]
    ] = []
    verdict_of = {
        Outcome.PASS: "pass",
        Outcome.FAIL: "fail",
        Outcome.SKIPPED: "skip",
        Outcome.ERROR: "skip",
    }
    for datapoint_result in result.results:
        datapoint = datapoint_result.datapoint
        # A setup step is never printed by the original.  The datapack marks
        # one by giving it no limits at all; PRT is not the signal.  A
        # PRT="NON" row is measured but not printed by the original's own
        # report; it is printed here because the value is the evidence that
        # the procedure ran, and dropping it would hide a failing row.
        if is_setup_row(datapoint):
            continue
        rows.append(
            (
                datapoint.index,
                datapoint.name,
                datapoint_result.measured,
                datapoint_result.units or datapoint.units,
                datapoint.ll,
                datapoint.ul,
                verdict_of[datapoint_result.outcome],
            )
        )
    return TestBlockReport(
        name=item.name,
        description=item.description or result.title,
        rows=rows,
        passed=result.passed_count,
        failed=result.failed_count,
        # Only skipped *measurements* are counted.  Setup rows skip by design and
        # counting them would report 3 skips for AVCOBIAS, which has one
        # measurable datapoint.
        skipped=result.skipped_count,
        elapsed_s=elapsed_s,
        aborted=result.error is not None,
        incomplete=result.error is not None,
    )


class Runner:
    """Runs a planned list of procedures and accumulates one report."""

    def __init__(
        self,
        transport: Transport,
        *,
        datapack_dir: str | Path,
        provider: MeasurementProvider | None = None,
        counter_transport: Transport | None = None,
        stop_on_error: bool = False,
        clock: Callable[[], float] = time.monotonic,
        header: RunHeader | None = None,
    ) -> None:
        self.transport = transport
        self.datapack_dir = Path(datapack_dir)
        self.provider = provider
        self.counter_transport = counter_transport
        self.stop_on_error = stop_on_error
        self._clock = clock
        self._header = header
        self.results: list[ProcedureResult] = []

    def run(
        self,
        items: Iterable[RunItem],
        *,
        header: RunHeader | None = None,
        on_start: Callable[[RunItem], None] | None = None,
    ) -> RunResult:
        """Run every item in order and return one accumulated report.

        ``on_start`` is called before each item so a caller can show progress
        without the runner having to know about a UI.
        """
        report = Report(header=header or self._header or RunHeader("", ""))
        outcome = RunResult(report=report)
        for item in items:
            if on_start is not None:
                on_start(item)
            started = _dt.datetime.now()
            t0 = self._clock()
            try:
                procedure = build(
                    item,
                    self.datapack_dir,
                    self.transport,
                    self.provider,
                    counter_transport=self.counter_transport,
                )
                result = procedure.execute()
            except MeasurementAborted:
                # An operator abort ends the session, exactly as the original
                # does when the operator cancels a prompt (error 0x805).
                outcome.aborted = True
                report.blocks.append(
                    TestBlockReport(
                        name=item.name,
                        description=item.description,
                        started=started,
                        elapsed_s=self._clock() - t0,
                        aborted=True,
                        incomplete=True,
                    )
                )
                break
            except Exception as exc:  # noqa: BLE001 - reported as a failed test
                result = ProcedureResult(
                    name=item.name, title=item.description
                )
                result.error = f"{type(exc).__name__}: {exc}"
            elapsed = self._clock() - t0
            self.results.append(result)
            outcome.results.append(result)
            report.blocks.append(block_from_result(item, result, elapsed))
            if self.stop_on_error and not result.passed:
                outcome.stopped_after = item.name
                break
        return outcome


def dry_run(
    ini_path: str | Path,
    section: str,
    datapack_dir: str | Path,
    *,
    only: Iterable[str] | None = None,
    transport: Transport | None = None,
) -> RunResult:
    """Execute a plan with no instrument attached.

    Every procedure runs against a transport that answers every query without
    an instrument, so the emitted trace is the SCPI the procedure would send
    and every measurement is skipped because no provider is supplied.  This is
    the mode that proves a procedure's command sequence without hardware.

    Pass ``transport`` to control the answers, e.g. a
    :class:`~esg_svc.transport.record.ShapedTransport` so a status-register
    read comes back clean and a procedure's check path can run.
    """
    if transport is None:
        from .transport.base import DryRunTransport

        transport = DryRunTransport()
    runner = Runner(
        transport,
        datapack_dir=datapack_dir,
        stop_on_error=False,
    )
    return runner.run(plan(ini_path, section, only=only))
