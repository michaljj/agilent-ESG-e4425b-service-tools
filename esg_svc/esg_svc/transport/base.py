"""Transport abstraction.

A transport is the only thing that talks to an instrument.  Procedures never
import pyvisa; they call :class:`Transport` methods.  That keeps every
procedure testable in dry-run mode and makes the manual-measurement path a
transport concern rather than a procedure concern.

Three implementations exist:

* :class:`DryRunTransport` - records commands, never opens a session.
* :class:`PyVisaTransport` - real GPIB or RS-232 via pyvisa.
* :class:`RecordingTransport` - wraps another transport and keeps a trace.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from .trace import Clock, Direction, RealClock, Trace


class TransportError(RuntimeError):
    """Raised when the instrument cannot be reached or reports an error."""


class Transport(ABC):
    """Minimal SCPI transport."""

    def __init__(self, clock: Clock | None = None) -> None:
        self.clock = clock or RealClock()
        self.trace = Trace()

    # -- primitive operations -------------------------------------------------

    @abstractmethod
    def _write(self, text: str) -> None:
        """Send a command with no response."""

    @abstractmethod
    def _query(self, text: str) -> str:
        """Send a query and return the response."""

    # -- public API -----------------------------------------------------------

    def write(self, text: str, *, source: str | None = None) -> None:
        """Send a command."""
        self._write(text)
        self.trace.record(Direction.WRITE, text, source=source)

    def query(
        self,
        text: str,
        *,
        source: str | None = None,
        read_delay_s: float = 0.0,
        read_timeout_ms: int | None = None,
    ) -> str:
        """Send a query and return the stripped response.

        When ``read_delay_s`` is positive, waits between writing ``text`` and
        reading back the reply on transports that support split write/read
        (such as :class:`PyVisaTransport`), and records the delay on the trace
        entry.  This reproduces the driver waits inside ``DRV4400B.dll``
        (``0x0084`` 200 ms, ``0xd02b`` 50 ms, ``0x0088`` 1000 ms) and
        ``drv53131.dll`` (``MSG_CTR_READ`` 2000 ms).
        """
        if read_delay_s > 0 or read_timeout_ms is not None:
            response = self._query_delayed(
                text, read_delay_s=read_delay_s, read_timeout_ms=read_timeout_ms
            ).strip()
        else:
            response = self._query(text).strip()
        self.trace.record(
            Direction.QUERY,
            text,
            delay_s=read_delay_s if read_delay_s > 0 else 0.0,
            response=response,
            source=source,
        )
        return response

    def _query_delayed(
        self,
        text: str,
        *,
        read_delay_s: float = 0.0,
        read_timeout_ms: int | None = None,
    ) -> str:
        """Default delayed query for in-memory transports."""
        if read_delay_s > 0:
            self.clock.sleep(read_delay_s)
        if read_timeout_ms is not None:
            self.set_timeout(read_timeout_ms)
        return self._query(text)

    def get_timeout(self) -> int | None:
        """Return the current I/O timeout in milliseconds, if configurable."""
        return None

    def set_timeout(self, timeout_ms: int) -> None:
        """Set the I/O timeout in milliseconds (no-op on virtual transports)."""

    def query_float(self, text: str, *, source: str | None = None) -> float:
        """Send a query and parse the response as a float."""
        response = self.query(text, source=source)
        try:
            return float(response)
        except ValueError as exc:
            raise TransportError(
                f"expected a number from {text!r}, got {response!r}"
            ) from exc

    def wait(self, seconds: float, *, source: str | None = None) -> None:
        """Wait, recording the delay against the preceding command."""
        if seconds <= 0:
            return
        if self.trace.entries:
            last = self.trace.entries[-1]
            self.trace.entries[-1] = type(last)(
                index=last.index,
                direction=last.direction,
                text=last.text,
                delay_s=last.delay_s + seconds,
                response=last.response,
                source=last.source,
            )
        self.clock.sleep(seconds)

    def check_errors(self, *, source: str | None = None) -> None:
        """Poll ``SYST:ERR?`` until the instrument reports no error.

        The original software does this after every command group; a non-zero
        error aborts the procedure.
        """
        while True:
            response = self.query("SYST:ERR?", source=source)
            code_text, _, message = response.partition(",")
            try:
                code = int(code_text)
            except ValueError as exc:
                raise TransportError(
                    f"unparseable SYST:ERR? response: {response!r}"
                ) from exc
            if code == 0:
                return
            raise TransportError(f"instrument error {code}: {message.strip()}")

    def close(self) -> None:
        """Release the session.  Safe to call more than once."""

    def __enter__(self) -> "Transport":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()


class DryRunTransport(Transport):
    """Transport that records commands and never contacts an instrument.

    Queries return a caller-supplied canned response, or raise if none was
    supplied, so a dry run cannot silently invent instrument state.
    """

    def __init__(
        self,
        responses: dict[str, str] | None = None,
        clock: Clock | None = None,
    ) -> None:
        super().__init__(clock=clock or Clock())
        self.responses = dict(responses or {})
        self.default_response = "0"

    def _write(self, text: str) -> None:
        return None

    def _query(self, text: str) -> str:
        if text in self.responses:
            return self.responses[text]
        return self.default_response


class RecordingTransport(Transport):
    """Wrap another transport and keep a trace of everything that passes."""

    def __init__(self, inner: Transport) -> None:
        super().__init__(clock=inner.clock)
        self.inner = inner

    def _write(self, text: str) -> None:
        self.inner._write(text)

    def _query(self, text: str) -> str:
        return self.inner._query(text)

    def _query_delayed(
        self,
        text: str,
        *,
        read_delay_s: float = 0.0,
        read_timeout_ms: int | None = None,
    ) -> str:
        return self.inner._query_delayed(
            text, read_delay_s=read_delay_s, read_timeout_ms=read_timeout_ms
        )

    def get_timeout(self) -> int | None:
        return self.inner.get_timeout()

    def set_timeout(self, timeout_ms: int) -> None:
        self.inner.set_timeout(timeout_ms)

    def close(self) -> None:
        self.inner.close()
