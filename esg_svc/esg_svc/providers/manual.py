"""Manual measurement provider.

Prompts the operator for each datapoint.  This is the path the user needs: no
automated instruments, only a spectrum analyzer and a pair of hands.

Behaviour that matters for safety on an expensive instrument:

* The prompt always shows the datapoint name, the units, and the datapack
  limits, so the operator can see whether the reading is plausible before
  typing it.
* An empty line means "cannot measure" and skips the datapoint.  It never
  means zero.
* A non-numeric line is rejected and re-prompted; it is never coerced.
* ``q`` aborts the whole run.
* A value outside the limits is accepted but flagged, because a genuine
  failure must be recorded as a failure, not hidden.
"""

from __future__ import annotations

import sys
from typing import Callable, TextIO

from .base import (
    MeasurementAborted,
    MeasurementProvider,
    MeasurementRequest,
    MeasurementUnavailable,
)


class ManualProvider(MeasurementProvider):
    """Ask the operator to type each measurement."""

    name = "manual"

    def __init__(
        self,
        *,
        stdin: TextIO | None = None,
        stdout: TextIO | None = None,
        prompt: Callable[[str], str] | None = None,
        echo: bool = True,
    ) -> None:
        self.stdin = stdin or sys.stdin
        self.stdout = stdout or sys.stdout
        self.echo = echo
        self._prompt = prompt or self._default_prompt
        self.recorded: list[tuple[MeasurementRequest, float | None]] = []

    # -- prompt rendering -----------------------------------------------------

    def _default_prompt(self, text: str) -> str:
        self.stdout.write(text)
        self.stdout.flush()
        return self.stdin.readline()

    def render_prompt(self, request: MeasurementRequest) -> str:
        """Build the operator-facing prompt text."""
        lines = [
            "",
            f"--- {request.procedure} / {request.datapoint.name} ---",
        ]
        if request.instruction:
            lines.append(f"  {request.instruction}")
        for key, value in request.setup.items():
            lines.append(f"  {key}: {value}")
        units = request.units or request.datapoint.units or ""
        unit_text = f" {units}" if units else ""
        lines.append(f"  Expected limits: {request.limits}{unit_text}")
        lines.append(
            f"  Enter measurement{unit_text} "
            f"[Enter=skip, q=abort]: "
        )
        return "\n".join(lines)

    # -- measurement ----------------------------------------------------------

    def measure(self, request: MeasurementRequest) -> float:
        while True:
            raw = self._prompt(self.render_prompt(request))
            if raw == "":
                # EOF or a closed stream: treat as abort, not as skip, so a
                # truncated session cannot silently pass.
                raise MeasurementAborted("input stream closed")
            text = raw.strip()
            if text.lower() in ("q", "quit", "abort"):
                self.recorded.append((request, None))
                raise MeasurementAborted("operator aborted")
            if text == "":
                self.recorded.append((request, None))
                raise MeasurementUnavailable(
                    f"operator skipped {request.datapoint.name}"
                )
            try:
                value = float(text)
            except ValueError:
                if self.echo:
                    self.stdout.write(
                        f"  not a number: {text!r} - try again\n"
                    )
                continue
            # An out-of-limit reading is the operator's answer, so it is accepted
            # and recorded.  It is echoed back as a warning because a mistyped
            # digit and a genuine failure look identical once written to the log,
            # and a failure recorded without comment invites the operator to
            # assume the number was right.
            limits = request.datapoint
            if not limits.in_limits(value) and self.echo:
                self.stdout.write(
                    f"  OUT OF LIMITS: {value:g} is not within {request.limits}"
                    f"{(' ' + limits.units) if limits.units else ''}"
                    " - recorded as a failure\n"
                )
            self.recorded.append((request, value))
            return value

    def describe(self) -> str:
        return "manual (operator-entered measurements)"
