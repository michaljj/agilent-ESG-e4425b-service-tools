"""Recover complete SCPI sends from a 16-bit NE DLL.

A *complete* send is one where the DLL pushes a whole literal into the
``test_lib.dll`` send helper.  Borland C++ emits that as::

    1e 68 <str_off>        PUSH DS ; PUSH <literal offset>
    1e 68 <buf_off>        PUSH DS ; PUSH <buffer offset>
    9a <off> <seg>         CALL FAR <send helper>

Anything built with ``sprintf`` pushes a *format* string instead, and the
value is a separate argument, so the bytes the instrument finally receives
cannot be read statically.  This tool only reports the first kind.

Usage::

    python tools/sends.py AALCBIAS.DLL --code-seg 1 --data-seg 7
    python tools/sends.py AALCBIAS.DLL --code-seg 1 --data-seg 7 --json

The output is ordered by code offset, which is the order the DLL reaches the
sends in a straight-line block.  It is *not* a control-flow trace: a send that
sits in a branch the datapack never takes still appears here.  Treat the list
as the candidate set and confirm the branch with the decompiler.
"""

from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from ne import load  # noqa: E402

#: PUSH DS / PUSH imm16, twice, then CALL FAR.
SEND_RE = re.compile(rb"\x1e\x68(..)\x1e\x68(..)\x9a(..)(..)", re.S)

#: Borland far prologue: INC BP / PUSH BP / MOV BP,SP.
PROLOGUE = b"\x45\x55\x8b\xec"


def cstring(data: bytes, offset: int, limit: int = 200) -> str:
    """Read a NUL-terminated string, stopping at the first non-printable."""
    if offset < 0 or offset >= len(data):
        return ""
    end = data.find(b"\x00", offset, min(len(data), offset + limit))
    if end < 0:
        end = min(len(data), offset + limit)
    raw = data[offset:end]
    return raw.decode("latin-1")


def enclosing_function(code: bytes, offset: int, window: int = 0x2000) -> int | None:
    """Walk backwards to the nearest Borland far prologue."""
    start = max(0, offset - window)
    found = None
    pos = start
    while True:
        pos = code.find(PROLOGUE, pos, offset)
        if pos < 0:
            return found
        found = pos
        pos += 1


def recover(dll: str | Path, code_seg: int, data_seg: int) -> list[dict]:
    """Return every complete send in one code segment, ordered by offset."""
    img = load(dll)
    code = img.segment(code_seg).data
    data = img.segment(data_seg).data

    sends = []
    for match in SEND_RE.finditer(code):
        str_off = struct.unpack("<H", match.group(1))[0]
        buf_off = struct.unpack("<H", match.group(2))[0]
        call_off = struct.unpack("<H", match.group(3))[0]
        call_seg = struct.unpack("<H", match.group(4))[0]
        text = cstring(data, str_off)
        if not text:
            continue
        sends.append(
            {
                "code_offset": match.start(),
                "function_offset": enclosing_function(code, match.start()),
                "text": text,
                "string_offset": str_off,
                "buffer_offset": buf_off,
                "call": f"{call_seg:04x}:{call_off:04x}",
            }
        )
    return sends


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dll")
    parser.add_argument("--code-seg", type=int, required=True)
    parser.add_argument("--data-seg", type=int, required=True)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    sends = recover(args.dll, args.code_seg, args.data_seg)
    if args.json:
        print(json.dumps(sends, indent=2))
        return 0

    name = Path(args.dll).name
    for send in sends:
        fn = send["function_offset"]
        fn_text = f"{fn:04x}" if fn is not None else "????"
        print(
            f"{name} {args.code_seg:04d}:{send['code_offset']:04x}  "
            f"fn {fn_text}  buf {send['buffer_offset']:04x}  "
            f"{send['text']!r}"
        )
    print(f"-- {len(sends)} complete sends", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
