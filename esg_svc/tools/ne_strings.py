"""Map NE data-segment offsets to strings, and resolve PUSH operands.

The 16-bit NE binaries in HP_SVC push a *segment-relative* offset when passing
a string to a function.  Ghidra shows that operand as a bare number such as
``0x150f``, which is meaningless without knowing which segment the callee
expects.  In practice every string push in these DLLs targets the module's
single data segment, so ``0x150f`` means "data segment, offset 0x150f".

This tool:

* parses the NE header to find the data segment's file offset,
* reads the NUL-terminated string at a given data offset,
* given a list of ``(address, function, operand)`` triples from Ghidra, emits
  the resolved string for each.

Usage::

    python tools/ne_strings.py PHAR.DLL 150f 152d 153a
    python tools/ne_strings.py PHAR.DLL --pushes pushes.json
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path


class NEError(ValueError):
    """Raised when a file is not a parseable NE module."""


class NEModule:
    """Minimal NE (New Executable) reader."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.data = self.path.read_bytes()
        if self.data[:2] != b"MZ":
            raise NEError(f"{self.path}: not an MZ file")
        self.lfanew = struct.unpack_from("<I", self.data, 0x3C)[0]
        if self.data[self.lfanew : self.lfanew + 2] != b"NE":
            raise NEError(f"{self.path}: no NE signature at 0x{self.lfanew:x}")
        self.ne = self.lfanew
        self.shift = struct.unpack_from("<H", self.data, self.ne + 0x32)[0]
        self.segment_count = struct.unpack_from("<H", self.data, self.ne + 0x1C)[0]
        self.segment_table = self.ne + struct.unpack_from(
            "<H", self.data, self.ne + 0x22
        )[0]
        self._segments = self._read_segments()

    def _read_segments(self) -> list[dict]:
        segments = []
        for i in range(self.segment_count):
            base = self.segment_table + i * 8
            sector = struct.unpack_from("<H", self.data, base)[0]
            length = struct.unpack_from("<H", self.data, base + 2)[0]
            flags = struct.unpack_from("<H", self.data, base + 4)[0]
            segments.append(
                {
                    "number": i + 1,
                    "file_offset": sector << self.shift if sector else 0,
                    "length": length,
                    "flags": flags,
                    "is_data": bool(flags & 0x0001),
                }
            )
        return segments

    @property
    def segments(self) -> list[dict]:
        return list(self._segments)

    @property
    def data_segment(self) -> dict:
        """The single data segment, or the largest one if several exist."""
        data = [s for s in self._segments if s["is_data"]]
        if not data:
            raise NEError(f"{self.path}: no data segment")
        return max(data, key=lambda s: s["length"])

    def string_at(self, offset: int, *, max_length: int = 512) -> str | None:
        """Read a NUL-terminated string at a data-segment offset."""
        seg = self.data_segment
        if offset < 0 or offset >= seg["length"]:
            return None
        start = seg["file_offset"] + offset
        end = min(start + max_length, seg["file_offset"] + seg["length"])
        raw = self.data[start:end]
        nul = raw.find(b"\x00")
        if nul < 0:
            return None
        if nul == 0:
            return ""
        try:
            return raw[:nul].decode("latin-1")
        except UnicodeDecodeError:
            return None

    def is_printable_at(self, offset: int) -> bool:
        """True when the bytes at ``offset`` look like a printable string."""
        text = self.string_at(offset)
        if not text:
            return False
        return all(32 <= ord(ch) < 127 or ch in "\t\r\n" for ch in text)


def resolve_pushes(module: NEModule, pushes: list[dict]) -> list[dict]:
    """Attach the resolved string to each Ghidra PUSH record."""
    out = []
    for item in pushes:
        operand = item.get("operands", "")
        resolved = None
        if operand.startswith("0x"):
            try:
                offset = int(operand, 16)
            except ValueError:
                offset = -1
            if 0 <= offset < module.data_segment["length"]:
                resolved = module.string_at(offset)
        out.append({**item, "string": resolved})
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("module", help="path to the NE binary")
    parser.add_argument("offsets", nargs="*", help="data-segment offsets in hex")
    parser.add_argument(
        "--pushes",
        help="JSON file with Ghidra PUSH records ({address, function, operands})",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON")
    args = parser.parse_args(argv)

    module = NEModule(args.module)
    seg = module.data_segment
    if not args.json:
        print(
            f"{module.path.name}: data segment {seg['number']} "
            f"file_offset=0x{seg['file_offset']:x} length=0x{seg['length']:x}",
            file=sys.stderr,
        )

    if args.pushes:
        pushes = json.loads(Path(args.pushes).read_text(encoding="utf-8"))
        resolved = resolve_pushes(module, pushes)
        if args.json:
            print(json.dumps(resolved, indent=2))
        else:
            for item in resolved:
                text = item["string"]
                shown = repr(text) if text is not None else "<not a string>"
                print(f"{item['address']:>12s}  {item['function']:<24s} {shown}")
        return 0

    results = []
    for raw in args.offsets:
        offset = int(raw, 16)
        text = module.string_at(offset)
        results.append({"offset": f"0x{offset:04x}", "string": text})
        if not args.json:
            shown = repr(text) if text is not None else "<not a string>"
            print(f"0x{offset:04x}  {shown}")
    if args.json:
        print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
