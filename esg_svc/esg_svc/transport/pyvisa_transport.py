"""pyvisa-backed transport for a real E4425B over GPIB or RS-232.

The original software talks to the instrument through HP SICL on an HP 82341C/D
card.  Modern adapters (e.g. a Prologix, NI GPIB-USB-HS, or a Keysight
82357B) present the same instrument as a VISA resource, so pyvisa is the
replacement path.

The instrument's rear RS-232 port answers the same SCPI and ``DIAG:`` grammar, so
an ``ASRL<n>::INSTR`` resource works too.  pyvisa defaults a serial resource to
9600 baud, which the instrument never uses, so a serial session must be given
``baud_rate`` explicitly; the E4425B front panel ships it at 38400 8N1 with the
line-feed terminator already used here.

Nothing here is imported at module load time: pyvisa is an optional dependency
so the rest of the package works without it.
"""

from __future__ import annotations

from .base import Transport, TransportError
from .trace import Clock


class PyVisaTransport(Transport):
    """Talk to an instrument through a VISA resource string."""

    def __init__(
        self,
        resource: str,
        *,
        timeout_ms: int = 10_000,
        read_termination: str = "\n",
        write_termination: str = "\n",
        clock: Clock | None = None,
        baud_rate: int | None = None,
        data_bits: int = 8,
        stop_bits: int = 1,
        parity: str = "N",
    ) -> None:
        super().__init__(clock=clock)
        try:
            import pyvisa
        except ImportError as exc:  # pragma: no cover - environment dependent
            raise TransportError(
                "pyvisa is required for a live session; install it with "
                "`pip install pyvisa pyvisa-py`"
            ) from exc

        is_serial = resource.upper().startswith("ASRL")
        if is_serial and baud_rate is None:
            raise TransportError(
                f"{resource!r} is a serial resource; pass baud_rate "
                "(the E4425B rear RS-232 port defaults to 38400)"
            )
        open_kwargs: dict[str, object] = {}
        if baud_rate is not None:
            open_kwargs = {
                "baud_rate": baud_rate,
                "data_bits": data_bits,
                "stop_bits": stop_bits,
                "parity": parity,
            }

        self._pyvisa = pyvisa
        self._manager = pyvisa.ResourceManager()
        try:
            self._instrument = self._manager.open_resource(resource, **open_kwargs)
        except Exception as exc:  # pragma: no cover - environment dependent
            raise TransportError(f"cannot open {resource!r}: {exc}") from exc

        self._instrument.timeout = timeout_ms
        self._instrument.read_termination = read_termination
        self._instrument.write_termination = write_termination
        self.resource = resource
        self.baud_rate = baud_rate

    def _write(self, text: str) -> None:
        try:
            self._instrument.write(text)
        except Exception as exc:  # pragma: no cover - environment dependent
            raise TransportError(f"write failed for {text!r}: {exc}") from exc

    def _query(self, text: str) -> str:
        try:
            return self._instrument.query(text)
        except Exception as exc:  # pragma: no cover - environment dependent
            raise TransportError(f"query failed for {text!r}: {exc}") from exc

    def _query_delayed(
        self,
        text: str,
        *,
        read_delay_s: float = 0.0,
        read_timeout_ms: int | None = None,
    ) -> str:
        try:
            self._instrument.write(text)
            if read_delay_s > 0:
                self.clock.sleep(read_delay_s)
            if read_timeout_ms is not None:
                self._instrument.timeout = read_timeout_ms
            return self._instrument.read()
        except Exception as exc:  # pragma: no cover - environment dependent
            raise TransportError(f"query failed for {text!r}: {exc}") from exc

    def get_timeout(self) -> int | None:
        return int(self._instrument.timeout)

    def set_timeout(self, timeout_ms: int) -> None:
        self._instrument.timeout = timeout_ms

    def identify(self) -> str:
        """Return the ``*IDN?`` response."""
        return self.query("*IDN?")

    def close(self) -> None:
        instrument = getattr(self, "_instrument", None)
        if instrument is not None:
            try:
                instrument.close()
            except Exception:  # pragma: no cover - best effort
                pass
            self._instrument = None
        manager = getattr(self, "_manager", None)
        if manager is not None:
            try:
                manager.close()
            except Exception:  # pragma: no cover - best effort
                pass
            self._manager = None
