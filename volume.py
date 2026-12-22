"""Read-only, seekable view of an ADI volume."""
import io
from bisect import bisect_right
from functools import lru_cache

from adi2raw import convert as adi
from adi2raw.blocks import decode_vdb_entry_to_extents


def open_volume(path, target):
    adi._validate_supported_target(target)
    container = adi.parse_container(path)
    source = adi.ExtentReader.contiguous(path, physical_start=0, size=container.size)
    reader = adi._image_set_for_conversion(path, container, None)
    entries = adi._read_record_set_entries(source, target.record_set)
    return Volume(reader, target, entries)


class Volume(io.RawIOBase):
    def __init__(self, reader, target, entries):
        self.pos = 0
        self.size = target.output_size
        self.reader = reader
        self.target = target
        regions = {r.reg_no: r for r in target.record_set.regions}
        self.blocks = []
        for e in entries:
            r = regions[e.reg_no]
            width = r.clusters_per_block * r.sectors_per_cluster * r.bytes_per_sector
            if not 0 < width <= 8 << 20 or max(e.old_size, e.new_size) > 10 << 20:
                raise ValueError("Blockgröße nicht unterstützt")
            base = r.block_begin_sector * r.bytes_per_sector + e.block_no * width
            end = min(base + width, self.size,
                      (r.block_begin_sector + r.total_sectors) * r.bytes_per_sector)
            if base < 0 or end <= base:
                raise ValueError("Ungültige Blockposition")
            self.blocks.append((base, end, e, r))
        self.blocks.sort(key=lambda b: b[0])
        self.starts = [b[0] for b in self.blocks]
        if any(a[1] > b[0] for a, b in zip(self.blocks, self.blocks[1:])):
            raise ValueError("Überlappende Blöcke, kein eindeutiges Vollbackup")
        self.block = lru_cache(maxsize=16)(self._decode)

    def _decode(self, i):
        base, end, entry, region = self.blocks[i]
        buf = bytearray(end - base)
        for extent in decode_vdb_entry_to_extents(
            self.reader, entry, region, compress_mode=self.target.compress_mode,
            encrypt_mode=self.target.encrypt_mode
        ):
            offset = extent.sector * region.bytes_per_sector - base
            if offset < 0 or offset + len(extent.data) > len(buf):
                raise ValueError("Daten außerhalb des Blocks")
            buf[offset:offset+len(extent.data)] = extent.data
        return bytes(buf)

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        if whence not in (0, 1, 2):
            raise ValueError("whence")
        pos = (0, self.pos, self.size)[whence] + offset
        if pos < 0:
            raise ValueError("Negative Position")
        self.pos = pos
        return pos

    def readinto(self, buf):
        n = max(0, min(len(buf), self.size - self.pos))
        stop = self.pos + n
        buf[:n] = bytes(n)
        i = max(0, bisect_right(self.starts, self.pos) - 1)
        while i < len(self.blocks) and self.starts[i] < stop:
            start, end = self.blocks[i][:2]
            left, right = max(start, self.pos), min(stop, end)
            if right > left:
                buf[left-self.pos:right-self.pos] = self.block(i)[left-start:right-start]
            i += 1
        self.pos = stop
        return n
