"""DRV53131.dll — HP 53131A / 53132A Universal Counter driver.

Reproduces the exact SCPI sequences and settling loop used by ``APRETUNE.DLL``
when communicating with ETE type 500 (``UNIVERSAL COUNTER``) through
``DRV53131.dll`` and ``test_lib.dll`` (``libCounterRead``, token ``0x0710``).

Every citation points to a ``PUSH DS`` / ``PUSH imm16`` site verified in
``HP_SVC/DRIVERS/drv53131.dll`` (Ghidra segment coordinates: ``1008`` = NE
segment 2, ``1018`` = NE segment 4).
"""

from __future__ import annotations

import math

from .driver import DriverError, parse_c_double
from .transport.base import Transport

#: ``drv53131.dll`` 1018:1215 (`100.0f`) and 1018:1229 (`0.01`).
SETTLE_PERCENT_LIMIT = 0.01
#: ``drv53131.dll`` 1008:1856 / 1008:18a6 (`push 0x7d0` = 2000 ms).
SETTLE_DELAY_S = 2.0
#: ``drv53131.dll`` 1008:19d8 (`cmp di, 0x14; jle` -> error `0x0a11` on `di == 21`).
SETTLE_MAX_LOOP_INDEX = 20


class CounterDriver:
    """HP 53131A / 53132A counter driver matching ``DRV53131.dll`` 1-to-1."""

    def __init__(self, transport: Transport) -> None:
        self.transport = transport

    def reset(self) -> None:
        """``*RST`` — token ``0x0087``, ``drv53131.dll`` ``1008:1702``."""
        self.transport.write("*RST", source="drv53131.dll 1008:1702")

    def set_channel(self, channel: int) -> None:
        """``:FUNC 'FREQ %d'`` — token ``0xf00a``, ``drv53131.dll`` ``1008:1a3e``."""
        self.transport.write(
            f":FUNC 'FREQ {int(channel)}'",
            source="drv53131.dll 1008:1a3e",
        )

    def set_gate_time(self, gate_time: float, unit: str = "SEC") -> None:
        """Configure timed gate — token ``0xf009`` (``GATE TIME,<val>,<unit>``).

        Emits the three commands at ``drv53131.dll`` ``1008:1b44``,
        ``1008:1b5e``, and ``1008:1b8c`` using C ``%lf`` (6 decimal places).
        """
        self.transport.write(
            "FREQ:ARM:START:SOURCE IMMEDIATE",
            source="drv53131.dll 1008:1b44",
        )
        self.transport.write(
            "FREQ:ARM:STOP:SOUR TIM",
            source="drv53131.dll 1008:1b5e",
        )
        self.transport.write(
            f"FREQ:ARM:STOP:TIM {gate_time:.6f} {unit};",
            source="drv53131.dll 1008:1b8c",
        )

    def configure_spec(self, spec: str) -> None:
        """Parse a ``0xf009`` string such as ``'GATE TIME,.1,SEC'``."""
        parts = [p.strip() for p in spec.split(",")]
        if len(parts) == 3 and parts[0].upper() == "GATE TIME":
            self.set_gate_time(float(parts[1]), parts[2])
            return
        raise DriverError(0x0A0F, f"DRV53131: unsupported config spec {spec!r}")

    def read_frequency_hz(self) -> float:
        """Read a settled frequency in Hz — ``MSG_CTR_READ`` (``1008:17e0``).

        Exact loop recovered from ``drv53131.dll`` ``1008:1826``-``1008:1a13``:

        1. Send ``READ:FREQ?``, wait 2000 ms (``0x7d0``), read ``prev``.
        2. Initialise ``pct_diff = 100.0`` and ``di = 0``.
        3. While ``pct_diff > 0.01``:
           - wait 2000 ms (``0x7d0``);
           - send ``READ:FREQ?`` and read ``cur`` immediately (no inner sleep);
           - compute percent difference relative to ``prev`` (or ``cur`` if
             ``prev == 0.0``; ``0.0`` if equal);
           - set ``prev = cur``;
           - if ``di > 20`` (``0x14``), raise ``DriverError(0x0a11, 'Unsettled reading.')``;
           - increment ``di``.
        4. Return ``cur`` (in Hz).
        """
        pct_diff = 100.0
        raw = self.transport.query(
            "READ:FREQ?",
            source="drv53131.dll 1008:182f",
            read_delay_s=SETTLE_DELAY_S,
        )
        prev = parse_c_double(raw)
        cur = prev
        di = 0
        while pct_diff > SETTLE_PERCENT_LIMIT:
            self.transport.wait(SETTLE_DELAY_S)
            raw = self.transport.query(
                "READ:FREQ?",
                source="drv53131.dll 1008:18b4",
            )
            cur = parse_c_double(raw)
            if cur == prev:
                pct_diff = 0.0
            elif prev != 0.0:
                pct_diff = math.fabs(cur - prev) / prev * 100.0
            elif cur != 0.0:
                pct_diff = math.fabs(cur - prev) / cur * 100.0
            else:
                pct_diff = 0.0
            prev = cur
            if di > SETTLE_MAX_LOOP_INDEX:
                raise DriverError(0x0A11, "Unsettled reading.")
            di += 1
        return cur
