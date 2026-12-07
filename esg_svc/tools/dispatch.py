"""Recover an ACTION dispatch chain from a 16-bit NE test/adjustment DLL.

The original DLLs assign their dispatch enum with a chain of the form::

    1e 68 <str_off>          PUSH DS
    68 <str_off>             PUSH <string offset in the data segment>
    c4 5e 06                 LES BX,[BP+6]
    26 c4 1f a1 b6 00        LES BX,ES:[BX+0xb6]      ; datapack row
    c1 e0 02                 SHL AX,2
    03 d8                    ADD BX,AX
    26 ff 77 02              PUSH ES:[BX+2]
    26 ff 37                 PUSH ES:[BX]
    9a ff ff 00 00           CALL FAR <imported strcmp>
    83 c4 08                 ADD SP,8
    0b c0                    OR AX,AX
    75 09                    JNZ next
    c7 06 <var> <enum>       MOV word [var],<enum>
    e9 <rel16>               JMP done

So the enum is the immediate of ``MOV word [var],imm16`` and the ACTION name is
the string pushed immediately before the comparison.  This module finds those
pairs without a disassembler.

It is a heuristic: it reports what the bytes say, and a caller must sanity-check
the result (contiguous enum range, names that appear in the datapack).  It never
invents a mapping.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from ne import load  # noqa: E402

#: ``MOV word [imm16], imm16`` — the enum store.
STORE_RE = re.compile(rb"\xc7\x06(..)(..)", re.S)

#: ``PUSH DS`` + ``PUSH imm16`` — the string push that precedes a comparison.
PUSH_RE = re.compile(rb"\x1e\x68(..)", re.S)


def cstring(data: bytes, offset: int) -> str | None:
    if offset >= len(data):
        return None
    end = data.find(b"\x00", offset)
    if end < 0:
        return None
    raw = data[offset:end]
    if not raw or any(b < 0x20 or b > 0x7E for b in raw):
        return None
    return raw.decode("latin-1")


def recover(dll: Path, code_seg: int, data_seg: int, var: int) -> list[dict]:
    """Return the dispatch chain for ``var`` in ``code_seg``.

    ``var`` is the data-segment offset of the dispatch variable.
    """
    img = load(dll)
    code = img.seg_bytes(code_seg)
    data = img.seg_bytes(data_seg)

    pushes = [(m.start(), int.from_bytes(m.group(1), "little")) for m in PUSH_RE.finditer(code)]

    rows = []
    for m in STORE_RE.finditer(code):
        target = int.from_bytes(m.group(1), "little")
        if target != var:
            continue
        enum = int.from_bytes(m.group(2), "little")
        # Nearest preceding string push within a plausible window.
        prior = [p for p in pushes if p[0] < m.start() and m.start() - p[0] < 0x60]
        name = cstring(data, prior[-1][1]) if prior else None
        rows.append(
            {
                "code_offset": m.start(),
                "enum": enum,
                "name": name,
                "string_offset": prior[-1][1] if prior else None,
            }
        )
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("dll")
    ap.add_argument("--code-seg", type=int, required=True)
    ap.add_argument("--data-seg", type=int, required=True)
    ap.add_argument("--var", required=True, help="dispatch variable offset, e.g. 0x8aee")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    rows = recover(Path(args.dll), args.code_seg, args.data_seg, int(args.var, 0))
    if args.json:
        print(json.dumps(rows, indent=1))
        return 0
    for row in rows:
        print(f"{row['code_offset']:04x}  enum={row['enum']:3d}  {row['name']!r}")
    enums = sorted(r["enum"] for r in rows)
    print(f"\n{len(rows)} assignments, enums {enums}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
