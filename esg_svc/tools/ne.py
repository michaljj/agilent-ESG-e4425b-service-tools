"""Minimal 16-bit New Executable (NE) reader.

Used to recover segment layout, resident/non-resident names, entry table and
raw segment bytes from the HP_SVC binaries. Read-only; never writes to the
source files.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Segment:
    index: int  # 1-based, as referenced by NE relocations
    sector: int
    length: int
    flags: int
    min_alloc: int
    file_offset: int | None
    data: bytes = b""

    # NE segment flags (bit 0 set == DATA segment)
    @property
    def is_data(self) -> bool:
        return bool(self.flags & 0x0001)

    @property
    def is_code(self) -> bool:
        return not self.is_data

    @property
    def is_discardable(self) -> bool:
        return bool(self.flags & 0x1000)

    @property
    def is_preload(self) -> bool:
        return bool(self.flags & 0x0040)

    @property
    def has_relocations(self) -> bool:
        return bool(self.flags & 0x0100)


@dataclass
class Entry:
    index: int
    segment: int
    offset: int
    flags: int
    name: str | None = None
    ordinal: int | None = None


@dataclass
class NEImage:
    path: Path
    raw: bytes
    ne_offset: int
    segment_shift: int
    segments: list[Segment] = field(default_factory=list)
    entries: list[Entry] = field(default_factory=list)
    resident_names: list[str] = field(default_factory=list)
    nonresident_names: list[str] = field(default_factory=list)
    module_name: str = ""
    target_os: int = 0
    flags: int = 0

    # ---- helpers -------------------------------------------------------
    def segment(self, index: int) -> Segment:
        return self.segments[index - 1]

    def seg_bytes(self, index: int) -> bytes:
        return self.segment(index).data

    def linear(self, seg: int, off: int) -> int:
        """Linear address used by Ghidra for this import.

        Ghidra's NE loader places segment N at paragraph ``0x1000 + (N-1)*8``,
        i.e. an 8-paragraph (128-byte) stride, not one paragraph per segment.
        """
        return ((0x1000 + (seg - 1) * 8) << 16) | off

    def describe(self) -> str:
        lines = [
            f"{self.path.name}: {len(self.raw)} bytes, NE@0x{self.ne_offset:x}, "
            f"shift={self.segment_shift}, {len(self.segments)} segments, "
            f"{len(self.entries)} entries",
        ]
        for s in self.segments:
            kind = "CODE" if s.is_code else "DATA"
            fo = f"0x{s.file_offset:x}" if s.file_offset is not None else "-"
            lines.append(
                f"  seg {s.index:2d} {kind} file={fo:>10s} len=0x{s.length:04x} "
                f"flags=0x{s.flags:04x}"
            )
        return "\n".join(lines)


def _read_cstr(buf: bytes, off: int) -> tuple[str, int]:
    end = buf.index(b"\x00", off)
    return buf[off:end].decode("latin-1"), end + 1


def load(path: str | Path) -> NEImage:
    path = Path(path)
    raw = path.read_bytes()
    if raw[:2] != b"MZ":
        raise ValueError(f"{path}: not an MZ image")
    ne_off = struct.unpack_from("<I", raw, 0x3C)[0]
    if raw[ne_off : ne_off + 2] != b"NE":
        raise ValueError(f"{path}: no NE signature at 0x{ne_off:x}")

    # NE header field offsets (all relative to the NE signature).
    (entry_table,) = struct.unpack_from("<H", raw, ne_off + 0x04)
    (entry_table_len,) = struct.unpack_from("<H", raw, ne_off + 0x06)
    (flags,) = struct.unpack_from("<H", raw, ne_off + 0x0C)
    (seg_count,) = struct.unpack_from("<H", raw, ne_off + 0x1C)
    (mod_ref_count,) = struct.unpack_from("<H", raw, ne_off + 0x1E)
    (seg_table,) = struct.unpack_from("<H", raw, ne_off + 0x22)
    (res_name_table,) = struct.unpack_from("<H", raw, ne_off + 0x26)
    (mod_ref_table,) = struct.unpack_from("<H", raw, ne_off + 0x28)
    (imp_name_table,) = struct.unpack_from("<H", raw, ne_off + 0x2A)
    (nonres_name_table,) = struct.unpack_from("<I", raw, ne_off + 0x2C)
    (target_os,) = struct.unpack_from("<B", raw, ne_off + 0x36)

    # Segment sector size: NE+0x32 holds a shift count, sector = 1 << shift
    # (9 => 512 bytes, the value every HP_SVC binary uses).
    (shift,) = struct.unpack_from("<H", raw, ne_off + 0x32)
    sector_size = 1 << shift

    img = NEImage(
        path=path,
        raw=raw,
        ne_offset=ne_off,
        segment_shift=shift,
        target_os=target_os,
        flags=flags,
    )

    # ---- segments ------------------------------------------------------
    for i in range(seg_count):
        base = ne_off + seg_table + i * 8
        sector, length, sflags, min_alloc = struct.unpack_from("<HHHH", raw, base)
        actual = 0x10000 if length == 0 else length
        file_off = sector * sector_size if sector else None
        seg = Segment(
            index=i + 1,
            sector=sector,
            length=actual,
            flags=sflags,
            min_alloc=min_alloc,
            file_offset=file_off,
        )
        if file_off is not None:
            seg.data = raw[file_off : file_off + actual]
        img.segments.append(seg)

    # ---- resident names ------------------------------------------------
    # Layout: module name (len-prefixed), then (len-prefixed name, ordinal)
    # pairs terminated by a zero length byte.
    if res_name_table:
        off = ne_off + res_name_table
        (nlen,) = struct.unpack_from("<B", raw, off)
        off += 1
        img.module_name = raw[off : off + nlen].decode("latin-1")
        off += nlen
        while True:
            (nlen,) = struct.unpack_from("<B", raw, off)
            off += 1
            if nlen == 0:
                break
            name = raw[off : off + nlen].decode("latin-1")
            off += nlen
            (ordinal,) = struct.unpack_from("<H", raw, off)
            off += 2
            img.resident_names.append(name)

    # ---- module reference names ---------------------------------------
    # The module reference table is an array of WORD offsets into the
    # imported-names table; each entry there is a length-prefixed name.
    if mod_ref_table and imp_name_table:
        for i in range(mod_ref_count):
            (name_off,) = struct.unpack_from("<H", raw, ne_off + mod_ref_table + i * 2)
            if not name_off:
                continue
            p = ne_off + imp_name_table + name_off
            (nlen,) = struct.unpack_from("<B", raw, p)
            img.nonresident_names.append(raw[p + 1 : p + 1 + nlen].decode("latin-1"))

    # ---- entry table ---------------------------------------------------
    # Bundle: count byte (0 = end, 0xFF = WORD count follows), then per entry
    # flags byte, [WORD ordinal | WORD name offset], WORD segment, WORD offset.
    if entry_table and entry_table_len:
        off = ne_off + entry_table
        end = off + entry_table_len
        idx = 1
        while off < end:
            (n,) = struct.unpack_from("<B", raw, off)
            off += 1
            if n == 0:
                break
            if n == 0xFF:
                (n,) = struct.unpack_from("<H", raw, off)
                off += 2
            for _ in range(n):
                (eflags,) = struct.unpack_from("<B", raw, off)
                off += 1
                name = None
                ordinal = None
                if eflags & 0x01:
                    (ordinal,) = struct.unpack_from("<H", raw, off)
                    off += 2
                else:
                    (name_off,) = struct.unpack_from("<H", raw, off)
                    off += 2
                    if res_name_table:
                        p = ne_off + res_name_table + name_off
                        (nlen,) = struct.unpack_from("<B", raw, p)
                        name = raw[p + 1 : p + 1 + nlen].decode("latin-1")
                (seg,) = struct.unpack_from("<H", raw, off)
                off += 2
                (eoff,) = struct.unpack_from("<H", raw, off)
                off += 2
                img.entries.append(
                    Entry(
                        index=idx,
                        segment=seg,
                        offset=eoff,
                        flags=eflags,
                        name=name,
                        ordinal=ordinal,
                    )
                )
                idx += 1

    return img


if __name__ == "__main__":
    import sys

    for p in sys.argv[1:]:
        print(load(p).describe())
        print()
