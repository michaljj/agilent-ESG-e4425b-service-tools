"""Recover per-case command sequences from a 16-bit NE dispatch function.

The adjustment and test DLLs share one shape: a chain of

    CMP word [var], N
    JNE  next
    MOV  word [var], N        ; or the reverse order
    ...
    MOV  BX, [var]
    DEC  BX
    CMP  BX, count-1
    JBE  ok
    JMP  error
ok: ADD  BX, BX
    JMP  CS:[BX + table]

This module finds the ``JMP CS:[BX+disp16]`` (``2e ff a7``), reads the jump
table, and for each case lists the string pushes (``1e 68 imm16``) and far
calls (``9a``) in address order up to the next case target.

It is a locator, not a decompiler: it tells you which strings a case touches
and in what order.  Control flow inside a case (loops, conditionals) is not
recovered, so a case that pushes the same string twice in two branches will
show it twice.
"""

from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from ne import load  # noqa: E402

JUMP_TABLE_RE = re.compile(rb"\x2e\xff\xa7(..)", re.S)
PUSH_STR_RE = re.compile(rb"\x1e\x68(..)", re.S)
FAR_CALL_RE = re.compile(rb"\x9a(..)(..)", re.S)


def _cstr(data: bytes, offset: int) -> str:
    end = data.find(b"\x00", offset)
    if end < 0:
        end = len(data)
    return data[offset:end].decode("latin-1")


def find_jump_table(code: bytes, near: int, window: int = 0x400) -> int | None:
    """Return the jump-table offset of the dispatch nearest ``near``."""
    best = None
    for match in JUMP_TABLE_RE.finditer(code, max(0, near - window), near + window):
        best = int.from_bytes(match.group(1), "little")
    return best


def read_table(code: bytes, table: int, count: int) -> list[int]:
    targets = []
    for index in range(count):
        raw = code[table + index * 2 : table + index * 2 + 2]
        if len(raw) < 2:
            break
        targets.append(int.from_bytes(raw, "little"))
    return targets


def case_strings(
    code: bytes, data: bytes, start: int, end: int
) -> list[dict[str, object]]:
    """Ordered string pushes and far calls in ``code[start:end]``."""
    events: list[tuple[int, dict[str, object]]] = []
    for match in PUSH_STR_RE.finditer(code, start, end):
        offset = int.from_bytes(match.group(1), "little")
        events.append(
            (
                match.start(),
                {"kind": "push", "offset": offset, "text": _cstr(data, offset)},
            )
        )
    for match in FAR_CALL_RE.finditer(code, start, end):
        seg = int.from_bytes(match.group(2), "little")
        off = int.from_bytes(match.group(1), "little")
        events.append(
            (match.start(), {"kind": "call", "segment": seg, "offset": off})
        )
    events.sort(key=lambda item: item[0])
    return [event for _, event in events]


def recover(
    dll: str,
    code_seg: int,
    data_seg: int,
    near: int,
    count: int,
    names: dict[int, str] | None = None,
) -> dict[str, object]:
    image = load(dll)
    code = image.seg_bytes(code_seg)
    data = image.seg_bytes(data_seg)
    table = find_jump_table(code, near)
    if table is None:
        raise SystemExit(f"no JMP CS:[BX+disp16] found near 0x{near:04x}")
    targets = read_table(code, table, count)
    ordered = sorted(set(targets))
    cases = []
    for index, target in enumerate(targets):
        following = [t for t in ordered if t > target]
        end = following[0] if following else min(len(code), target + 0x800)
        cases.append(
            {
                "enum": index + 1,
                "name": (names or {}).get(index + 1),
                "target": target,
                "end": end,
                "events": case_strings(code, data, target, end),
            }
        )
    return {
        "dll": str(dll),
        "code_segment": code_seg,
        "data_segment": data_seg,
        "jump_table": table,
        "targets": targets,
        "cases": cases,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dll")
    parser.add_argument("--code-seg", type=int, required=True)
    parser.add_argument("--data-seg", type=int, required=True)
    parser.add_argument("--near", type=lambda s: int(s, 0), required=True)
    parser.add_argument("--count", type=int, required=True)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    result = recover(
        args.dll, args.code_seg, args.data_seg, args.near, args.count
    )
    if args.json:
        print(json.dumps(result, indent=2))
        return
    print(f"jump table at 0x{result['jump_table']:04x}")
    for case in result["cases"]:
        print(f"\n-- enum {case['enum']}  target 0x{case['target']:04x}")
        for event in case["events"]:
            if event["kind"] == "push":
                print(f"     push {event['text']!r}")
            else:
                print(f"     call {event['segment']:04x}:{event['offset']:04x}")


if __name__ == "__main__":
    main()
