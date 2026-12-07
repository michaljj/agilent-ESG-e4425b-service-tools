"""Synchronized recording transport used in dry runs.

A dry run has no instrument, so every query has to answer without one.  A plain
:class:`~esg_svc.transport.base.DryRunTransport` answers from a fixed table,
which is fine for a procedure that queries a single value but wrong for a
procedure that queries a status register and then decides what to do with the
answer: a fixed answer would let a procedure "succeed" at checking something it
never actually saw.

Shaped responses fix that by matching the query text and then walking a queue
of answers for that pattern.  The last answer repeats, so a loop that polls the
same register N times does not need N entries.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .base import DryRunTransport
from .trace import Clock


@dataclass
class ShapedResponse:
    """Answers for one query.

    ``pattern`` is matched as a LITERAL against the query text after stripping,
    case-insensitively, because a SCPI query is full of characters that are
    regular-expression operators: ``STAT:QUES:FREQ:EVENT?`` ends in a legal
    ``?`` quantifier, and matching it as a pattern would silently accept
    ``STAT:QUES:FREQ:EVEN``.  Set ``regex`` to opt into pattern matching.
    """

    pattern: str
    answers: list[str] = field(default_factory=list)
    regex: bool = False

    def matches(self, text: str) -> bool:
        text = text.strip()
        if self.regex:
            return re.fullmatch(self.pattern, text, re.IGNORECASE) is not None
        return text.lower() == self.pattern.strip().lower()


class ShapedTransport(DryRunTransport):
    """A dry-run transport whose query answers are chosen per pattern."""

    def __init__(
        self,
        responses: list[ShapedResponse] | None = None,
        *,
        default: str = "0",
        clock: Clock | None = None,
    ) -> None:
        super().__init__({"*": default}, clock=clock)
        self.shapes = list(responses or [])
        self.default = default
        self._cursors: dict[int, int] = {}
        #: Every answer handed out, in order, for assertions.
        self.answers: list[tuple[str, str]] = []

    def _query(self, text: str) -> str:
        for position, shape in enumerate(self.shapes):
            if not shape.matches(text):
                continue
            cursor = self._cursors.get(position, 0)
            if not shape.answers:
                answer = self.default
            else:
                answer = shape.answers[min(cursor, len(shape.answers) - 1)]
                self._cursors[position] = cursor + 1
            self.answers.append((text, answer))
            return answer
        self.answers.append((text, self.default))
        return self.default

    def reset_shapes(self) -> None:
        """Restart every answer queue, so one transport can serve two runs."""
        self._cursors.clear()
        self.answers.clear()
