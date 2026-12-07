"""Command line runner.

Shape follows what the original offers, not what a modern tool would prefer:

``tests``/``adjustments`` list what is available, ``plan`` shows the order the
original would use, ``trace`` prints the SCPI a procedure would send, ``run``
runs a selection and writes the log, and ``datapoints`` prints one procedure's
datapack so an operator can see what will be asked for before starting.

Every command works with no instrument attached.  ``run`` needs
``--resource`` only when the operator actually wants SCPI sent.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import runner as runner_mod
from .datapacks.parser import load as load_datapack
from .procedures import REGISTRY
from .providers.manual import ManualProvider
from .report import RunHeader
from .transport.base import DryRunTransport, RecordingTransport, Transport

#: Where the shipped software keeps its ini files and datapacks, relative to a
#: checkout that sits beside ``HP_SVC``.
DEFAULT_HP_SVC = Path(__file__).resolve().parents[2] / "HP_SVC"
DEFAULT_ESG_APDP = DEFAULT_HP_SVC / "ESG_APDP"

#: Exit codes.  ``EXIT_NOT_VERIFIED`` deliberately covers BOTH a failure and a
#: run where datapoints were skipped: a skipped datapoint means the instrument's
#: behaviour was not checked, which is not a success.  A caller that only cares
#: about failures must read `` FAILED: `` in the log rather than the exit code.
EXIT_OK = 0
EXIT_NOT_VERIFIED = 1
EXIT_USAGE = 2

#: Printed when a live resource cannot be opened.  Kept as separate lines rather
#: than one wrapped paragraph because the operator reads this in a terminal.
HINT_NO_INSTRUMENT = (
    "",
    "Check that a GPIB interface is installed and configured, and that the address",
    "matches devices.ini (E4425B = 19).  Omit --resource to run without an",
    "instrument: every measurement is then skipped.",
)


def _add_paths(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--esg-apdp",
        type=Path,
        default=DEFAULT_ESG_APDP,
        help=f"directory holding Test.ini and Adjust.ini (default: {DEFAULT_ESG_APDP})",
    )
    parser.add_argument(
        "--datapacks",
        type=Path,
        default=None,
        help="datapack directory (default: <esg-apdp>/DP)",
    )


def _datapack_dir(args: argparse.Namespace) -> Path:
    return args.datapacks if args.datapacks is not None else args.esg_apdp / "DP"


def _ini(args: argparse.Namespace, kind: str) -> Path:
    return args.esg_apdp / ("Test.ini" if kind == "tests" else "Adjust.ini")


def _section(args: argparse.Namespace) -> str:
    return args.model


def default_shaped_transport(
    overrides: list[str] | None = None,
) -> "ShapedTransport":
    """Dry-run transport with realistic Midgen E4425B query answers.

    A status register that reads back non-zero makes ``check_unlock`` raise,
    ``SYST:ERR?`` must return Agilent's ``+0,"No error"`` so driver pre-drain
    and lock polling exit cleanly, ``SERV:PRODUCTION:CAL? 165,20`` returns
    ``1`` for Midgen E4425B, and ``DIAG:BLOC:ABUS:AVER? 1024,20`` returns
    ``10.0`` first (passing the ``CPU_P10V_REF`` ``[9.97, 10.03]`` V gate) and
    ``1.0`` thereafter (keeping ``F/2`` inside ``(2.6, 4.0)`` V corrected so
    the trace does not loop through 200 E-pot pulses, locking ``MODE_A`` on
    iteration 1, and keeping ``FM_ATTEN`` away from ``log10(0)``).
    """
    from .transport.record import ShapedResponse, ShapedTransport

    shapes = [
        ShapedResponse("STAT:QUES:FREQ:EVENT?", ["0"]),
        ShapedResponse("SYST:ERR?", ['+0,"No error"']),
        ShapedResponse("*IDN?", ["Agilent Technologies,E4425B,0,B.03.86"]),
        ShapedResponse("SERV:PRODUCTION:CAL? 165,20", ["1"]),
        ShapedResponse("DIAG:INFO:OPT:DET?", [""]),
        ShapedResponse(
            'SERV:PROD:CARD:DATA? "MG SYNTH BD"',
            ["E4400-60001,0,0,A0111"],
        ),
        ShapedResponse("DIAG:LATCH:VAL?", ["2048"]),
        ShapedResponse("DIAG:SAMP:IF?", ["10000000"]),
        ShapedResponse("DIAG:BLOC:ABUS:AVER? 1024,20", ["10.0", "1.0"]),
    ]
    for spec in overrides or []:
        if "=" not in spec:
            raise SystemExit(f"--answer needs PATTERN=VALUE, got {spec!r}")
        pattern, value = spec.split("=", 1)
        shapes.insert(0, ShapedResponse(pattern, [value]))
    return ShapedTransport(responses=shapes)


def _shaped_transport(args: argparse.Namespace) -> "ShapedTransport":
    """Dry-run transport whose query answers make the check paths run."""
    return default_shaped_transport(args.answer)


def _open_visa(
    resource: str, *, timeout_ms: int, baud_rate: int | None = None
) -> Transport | None:
    """Open one live PyVISA session, reporting operator-fixable errors cleanly."""
    from .transport.base import TransportError
    from .transport.pyvisa_transport import PyVisaTransport

    try:
        instrument = PyVisaTransport(
            resource,
            timeout_ms=timeout_ms,
            baud_rate=baud_rate,
        )
    except TransportError as exc:
        print(f"cannot open {resource}:", file=sys.stderr)
        for line in str(exc).splitlines():
            print(f"  {line}", file=sys.stderr)
        for hint in HINT_NO_INSTRUMENT:
            print(hint, file=sys.stderr)
        return None
    return RecordingTransport(instrument)


def _transport(args: argparse.Namespace) -> Transport | None:
    """The transport for a live run, or ``None`` when the resource cannot be opened.

    A missing GPIB interface is an operator-fixable condition -- no card, no VISA
    runtime, wrong interface number -- not a crash.  Reporting it as a traceback
    would bury the one line that says what to fix, and a half-opened session must
    not be left behind, so the failure is returned as ``None`` after printing the
    cause and the hint that a dry run needs no ``--resource`` at all.
    """
    if not args.resource:
        return DryRunTransport()
    return _open_visa(
        args.resource,
        timeout_ms=args.timeout_ms,
        baud_rate=getattr(args, "baud", None),
    )


def cmd_list(args: argparse.Namespace) -> int:
    kind = "tests" if args.what == "tests" else "adjustments"
    items = runner_mod.plan(_ini(args, kind), _section(args))
    width = max(len(i.name) for i in items) if items else 0
    for item in items:
        ported = "ported" if item.name.upper() in REGISTRY else "MISSING"
        print(f"{item.name:<{width}}  {item.datapack_name:<16}  {ported:<8}  {item.description}")
    print(f"\n{len(items)} {kind} for {args.model}")
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    kind = "tests" if args.what == "tests" else "adjustments"
    items = runner_mod.plan(_ini(args, kind), _section(args))
    for number, item in enumerate(items, 1):
        print(f"{number:2d}. {item.name}  ({item.datapack_name})")
    return 0


def cmd_datapoints(args: argparse.Namespace) -> int:
    kind = "tests" if args.procedure.upper() in _test_names() else "adjustments"
    items = {
        i.name.upper(): i for i in runner_mod.plan(_ini(args, kind), _section(args))
    }
    item = items.get(args.procedure.upper())
    if item is None:
        print(f"no procedure named {args.procedure!r} for {args.model}", file=sys.stderr)
        return EXIT_USAGE
    datapack = load_datapack(_datapack_dir(args) / item.datapack_name)
    block = datapack.block
    print(f"{item.name}: {block.title}")
    print(f"datapack: {item.datapack_name}")
    print("columns: " + ";".join(c.name for c in block.columns))
    print()
    for point in block.datapoints:
        limits = f"{point.ll if point.ll is not None else '**'} .. {point.ul if point.ul is not None else '**'}"
        flags = "/".join(
            f"{label}={value}"
            for label, value in (
                ("units", point.units),
                ("prt", point.prt),
                ("rdc", point.rdc),
                ("option", point.option),
            )
            if value is not None
        )
        print(f"{point.index:3d}  {point.name:<24} {limits:<28} {flags}")
        if point.args:
            print(f"     {';'.join(point.args)}")
    return 0


def _test_names() -> set[str]:
    try:
        items = runner_mod.plan(
            DEFAULT_ESG_APDP / "Test.ini", "E4425B"
        )
    except Exception:  # noqa: BLE001 - only used to pick a default ini file
        return set()
    return {i.name.upper() for i in items}


def cmd_trace(args: argparse.Namespace) -> int:
    """Print the exact SCPI a procedure emits, with the source of each command."""
    kind = "tests" if args.procedure.upper() in _test_names() else "adjustments"
    items = {
        i.name.upper(): i for i in runner_mod.plan(_ini(args, kind), _section(args))
    }
    item = items.get(args.procedure.upper())
    if item is None:
        print(f"no procedure named {args.procedure!r} for {args.model}", file=sys.stderr)
        return EXIT_USAGE
    transport = _shaped_transport(args)
    try:
        procedure = runner_mod.build(item, _datapack_dir(args), transport)
    except KeyError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_USAGE
    procedure.setup()
    status = EXIT_OK
    if args.body:
        result = procedure.run()
        if result.error:
            print(f"body error: {result.error}", file=sys.stderr)
            # A trace that shows the commands is still useful after a body error,
            # so the trace is printed -- but the exit status must say the run did
            # not complete, or a script would treat a broken procedure as fine.
            status = EXIT_NOT_VERIFIED
    procedure.teardown()
    print(transport.trace.render())
    return status


def cmd_run(args: argparse.Namespace) -> int:
    kind = "tests" if args.what == "tests" else "adjustments"
    items = runner_mod.plan(
        _ini(args, kind), _section(args), only=args.only or None
    )
    if not items:
        print("nothing selected", file=sys.stderr)
        return EXIT_USAGE
    if args.list_only:
        for item in items:
            print(item.name)
        return 0

    transport = _transport(args)
    if transport is None:
        return EXIT_NOT_VERIFIED
    counter_transport: Transport | None = None
    counter_resource = getattr(args, "counter_resource", None)
    if counter_resource:
        counter_transport = _open_visa(
            counter_resource, timeout_ms=args.timeout_ms
        )
        if counter_transport is None:
            if not isinstance(transport, DryRunTransport):
                transport.close()
            return EXIT_NOT_VERIFIED
    provider = None
    if not args.no_manual:
        provider = ManualProvider()
    elif args.resource:
        # A real instrument with no provider means every measurement is
        # skipped: say so rather than letting the run look like a pass.
        print(
            "note: --no-manual with a live resource skips every measurement",
            file=sys.stderr,
        )

    report = runner_mod.Runner(
        transport,
        datapack_dir=_datapack_dir(args),
        provider=provider,
        counter_transport=counter_transport,
        stop_on_error=args.stop_on_error,
    )
    header = RunHeader(args.model_number or args.model, args.serial or "")
    try:
        outcome = report.run(items, header=header)
    except KeyboardInterrupt:
        print("\naborted by operator", file=sys.stderr)
        return 130
    finally:
        if counter_transport is not None:
            counter_transport.close()
        if transport is not None and not isinstance(transport, DryRunTransport):
            transport.close()

    print(outcome.report.render(), end="")
    if args.log:
        outcome.report.write(args.log)
        print(f"\nlog written to {args.log}", file=sys.stderr)
    return EXIT_OK if outcome.passed else EXIT_NOT_VERIFIED


def cmd_trace_all(args: argparse.Namespace) -> int:
    """Emit the expected trace for every ported procedure as JSON."""
    import json

    payload: dict[str, list[dict[str, object]]] = {}
    for ini_name in ("Test.ini", "Adjust.ini"):
        for item in runner_mod.plan(args.esg_apdp / ini_name, _section(args)):
            if item.name.upper() not in REGISTRY:
                continue
            transport = _shaped_transport(args)
            try:
                procedure = runner_mod.build(item, _datapack_dir(args), transport)
                procedure.setup()
                procedure.run()
                procedure.teardown()
            except Exception as exc:  # noqa: BLE001 - recorded, not swallowed
                payload[item.name] = [{"error": f"{type(exc).__name__}: {exc}"}]
                continue
            payload[item.name] = [
                {
                    "index": entry.index,
                    "direction": entry.direction,
                    "text": entry.text,
                    "delay_s": entry.delay_s,
                    "source": entry.source,
                }
                for entry in transport.trace
            ]
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
        print(f"wrote {args.out} ({len(payload)} procedures)", file=sys.stderr)
    else:
        print(text)
    return 0


def _add_shared(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--model", default="E4425B", help="instrument model (default: E4425B)"
    )
    _add_paths(parser)


def build_parser() -> argparse.ArgumentParser:
    # The path options live on a parent parser AND on the top-level parser.  On
    # the top level they accept the documented ``esg-svc --datapacks X trace P``
    # order; on every subparser they accept the order an operator actually types,
    # ``esg-svc trace P --datapacks X``, which argparse otherwise rejects as an
    # unrecognised argument.  The subparser copy defaults to SUPPRESS so it does
    # not overwrite a value given before the verb.
    shared = argparse.ArgumentParser(add_help=False)
    _add_shared(shared)
    for action in shared._actions:
        action.default = argparse.SUPPRESS

    parser = argparse.ArgumentParser(
        prog="esg-svc",
        description="E4425B service software port (ESG_AP/DP 7.00)",
    )
    _add_shared(parser)
    sub = parser.add_subparsers(dest="command", required=True)

    def sub_parser(name: str, **kwargs) -> argparse.ArgumentParser:
        return sub.add_parser(name, parents=[shared], **kwargs)

    p = sub_parser("tests", help="list the performance tests")
    p.set_defaults(what="tests", func=cmd_list)
    p = sub_parser("adjustments", help="list the adjustments")
    p.set_defaults(what="adjustments", func=cmd_list)

    p = sub_parser("plan-tests", help="show the test run order")
    p.set_defaults(what="tests", func=cmd_plan)
    p = sub_parser("plan-adjustments", help="show the adjustment run order")
    p.set_defaults(what="adjustments", func=cmd_plan)

    p = sub_parser("datapoints", help="show one procedure's datapack")
    p.add_argument("procedure")
    p.set_defaults(func=cmd_datapoints)

    p = sub_parser("trace", help="print the SCPI one procedure emits")
    p.add_argument("procedure")
    p.add_argument(
        "--body",
        action="store_true",
        help="also run the procedure body (without a provider nothing is measured)",
    )
    p.add_argument(
        "--answer",
        action="append",
        metavar="PATTERN=VALUE",
        help="answer a query in the dry run, e.g. --answer 'STAT:QUES:FREQ:EVENT?=5'",
    )
    p.set_defaults(func=cmd_trace)

    p = sub_parser("trace-all", help="emit every ported procedure's trace as JSON")
    p.add_argument("--out", help="write to this file instead of stdout")
    p.add_argument(
        "--answer",
        action="append",
        metavar="PATTERN=VALUE",
        help="override a query answer, e.g. --answer 'STAT:QUES:FREQ:EVENT?=5'",
    )
    p.set_defaults(func=cmd_trace_all)

    p = sub_parser("run", help="run a selection and write the log")
    p.add_argument("what", choices=("tests", "adjustments"))
    p.add_argument("--only", nargs="+", default=[], help="procedure names to run")
    p.add_argument("--resource", help='pyvisa resource, e.g. "GPIB0::19::INSTR"')
    p.add_argument(
        "--counter-resource",
        help='optional HP 53131A/53132A pyvisa resource for APRETUNE, e.g. "GPIB0::3::INSTR"',
    )
    p.add_argument(
        "--baud",
        type=int,
        help="baud rate for an ASRL resource, e.g. 38400; required for RS-232",
    )
    p.add_argument("--timeout-ms", type=int, default=10_000)
    p.add_argument("--log", help="write the report to this file")
    p.add_argument("--serial", help="DUT serial number for the report header")
    p.add_argument("--model-number", help="DUT model number for the report header")
    p.add_argument("--stop-on-error", action="store_true")
    p.add_argument(
        "--no-manual",
        action="store_true",
        help="do not prompt for measurements (every measurement is skipped)",
    )
    p.add_argument(
        "--list-only", action="store_true", help="print the selection and stop"
    )
    p.set_defaults(func=cmd_run)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
