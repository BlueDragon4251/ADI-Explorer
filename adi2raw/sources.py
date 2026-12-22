from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .errors import CorruptAdiError


@dataclass(frozen=True)
class Extent:
    logical_start: int
    physical_start: int
    length: int

    @property
    def logical_end(self) -> int:
        return self.logical_start + self.length

    def contains(self, offset: int) -> bool:
        return self.logical_start <= offset < self.logical_end


@dataclass(frozen=True)
class ImageSetMember:
    logical_start: int
    physical_start: int
    data_length: int
    header_size: int = 0x65C
    path: Path | None = None

    @property
    def logical_end(self) -> int:
        return self.logical_start + self.data_length

    def contains(self, offset: int) -> bool:
        return self.logical_start <= offset < self.logical_end


class ExtentReader:
    def __init__(self, path: str | Path, size: int, extents: list[Extent] | tuple[Extent, ...]):
        self.path = Path(path)
        self.size = size
        self.extents = tuple(sorted(extents, key=lambda e: e.logical_start))
        self._validate()

    def _validate(self) -> None:
        if self.size < 0:
            raise ValueError("source size must be non-negative")
        expected = 0
        for extent in self.extents:
            if extent.length <= 0:
                raise ValueError("extent length must be positive")
            if extent.logical_start != expected:
                raise ValueError("extents must exactly cover the logical source")
            expected = extent.logical_end
        if expected != self.size:
            raise ValueError("extents do not cover the declared source size")

    @classmethod
    def contiguous(cls, path: str | Path, *, physical_start: int, size: int) -> ExtentReader:
        return cls(path, size, [Extent(logical_start=0, physical_start=physical_start, length=size)])

    def read_at(self, offset: int, size: int) -> bytes:
        if offset < 0 or size < 0:
            raise ValueError("offset and size must be non-negative")
        if offset + size > self.size:
            raise CorruptAdiError("read exceeds logical source size")
        if size == 0:
            return b""

        out = bytearray()
        remaining = size
        logical = offset
        with self.path.open("rb") as f:
            while remaining:
                extent = self._extent_for(logical)
                available = min(remaining, extent.logical_end - logical)
                physical = extent.physical_start + (logical - extent.logical_start)
                f.seek(physical)
                chunk = f.read(available)
                if len(chunk) != available:
                    raise CorruptAdiError("backing source ended during extent read")
                out.extend(chunk)
                logical += available
                remaining -= available
        return bytes(out)

    def iter_chunks(
        self,
        *,
        start: int = 0,
        length: int | None = None,
        chunk_size: int = 8 * 1024 * 1024,
        overlap: int = 0,
    ):
        if start < 0 or chunk_size <= 0 or overlap < 0:
            raise ValueError("invalid chunk parameters")
        end = self.size if length is None else start + length
        if end < start or end > self.size:
            raise CorruptAdiError("chunk range exceeds logical source size")

        logical = start
        previous_tail = b""
        while logical < end:
            read_len = min(chunk_size, end - logical)
            chunk = previous_tail + self.read_at(logical, read_len)
            yield logical - len(previous_tail), chunk
            if overlap:
                previous_tail = chunk[-overlap:]
            logical += read_len

    def _extent_for(self, offset: int) -> Extent:
        for extent in self.extents:
            if extent.contains(offset):
                return extent
        raise CorruptAdiError(f"logical offset 0x{offset:x} is not covered by any extent")


class ImageSetReader:
    """Read AOMEI image-set logical data from one or more ADI members."""

    def __init__(self, path: str | Path, members: list[ImageSetMember] | tuple[ImageSetMember, ...]):
        self.path = Path(path)
        self.members = tuple(sorted(members, key=lambda m: m.logical_start))
        if not self.members:
            raise ValueError("image set must contain at least one member")
        for member in self.members:
            if member.logical_start < 0 or member.physical_start < 0 or member.data_length <= 0 or member.header_size < 0:
                raise ValueError("invalid image-set member")

    @classmethod
    def single_member(
        cls,
        path: str | Path,
        *,
        physical_start: int,
        data_length: int,
        logical_start: int = 0,
        header_size: int = 0x65C,
    ) -> ImageSetReader:
        return cls(
            path,
            [
                ImageSetMember(
                    logical_start=logical_start,
                    physical_start=physical_start,
                    data_length=data_length,
                    header_size=header_size,
                )
            ],
        )

    def read_at(self, offset: int, size: int) -> bytes:
        if offset < 0 or size < 0:
            raise ValueError("offset and size must be non-negative")
        if size == 0:
            return b""

        out = bytearray()
        logical = offset
        remaining = size
        while remaining:
            member = self._member_for(logical)
            available = min(remaining, member.logical_end - logical)
            physical = member.physical_start + member.header_size + (logical - member.logical_start)
            with (member.path or self.path).open("rb") as f:
                f.seek(physical)
                chunk = f.read(available)
            if len(chunk) != available:
                raise CorruptAdiError("backing source ended during image-set read")
            out.extend(chunk)
            logical += available
            remaining -= available
        return bytes(out)

    def _member_for(self, offset: int) -> ImageSetMember:
        for member in self.members:
            if member.contains(offset):
                return member
        raise CorruptAdiError(f"image-set offset 0x{offset:x} is not covered by any member")

