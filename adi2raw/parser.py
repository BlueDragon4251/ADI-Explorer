from __future__ import annotations

import os
import struct
import uuid
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

from .crc import br_crc32
from .errors import CorruptAdiError
from .model import (
    AdiContainer,
    AdiHeader,
    AdiTail,
    DataBlockIndex,
    DataBlockRef,
    DirectoryEntry,
    DirectoryIndex,
    ImageModeInfo,
    MarkerHit,
    StandardHeader,
    VdbEntry,
    VolumeRecordSet,
    VolumeMetadata,
    VolumeRegion,
)
from .sources import ExtentReader
from .sources import ImageSetMember, ImageSetReader

BIFH = b"BIFH"
BIFT = b"BIFT"
DEFAULT_MARKERS = (
    BIFH,
    BIFT,
    b"NTFS    ",
    b"FAT32   ",
    b"EXFAT   ",
    b"INDX",
    b"RSTR",
    b"SDI0001",
    b"IPART",
)
STANDARD_HEADER_SIZE = 0x10
IMAGE_FILE_TAIL_DATA_LENGTH_OFFSET = 0x620
IMAGE_FILE_TAIL_DATA_OFFSET_OFFSET = 0x628
INDEX_TYPE_ROOT = 0x200
INDEX_TYPE_VOLUME = 0x201
INDEX_TYPE_DATABLOCK = 0x202
RECORD_TYPE_VOLUME_METADATA = 0x102
RECORD_TYPE_IMAGE_COMPRESS = 0x105
RECORD_TYPE_IMAGE_ENCRYPT = 0x106
RECORD_TYPE_VOLUME_REGION = 0x109
VDB_ENTRY_SIZE = 0x20


def _u32(buf: bytes, offset: int) -> int:
    return struct.unpack_from("<I", buf, offset)[0]


def _u64(buf: bytes, offset: int) -> int:
    return struct.unpack_from("<Q", buf, offset)[0]


def _utf16z(buf: bytes) -> str | None:
    if not buf:
        return None
    text = buf.decode("utf-16le", "ignore").split("\0", 1)[0].strip()
    return text or None


def _guid_le_or_none(buf: bytes, offset: int) -> str | None:
    if offset + 16 > len(buf):
        return None
    value = buf[offset : offset + 16]
    if value == b"\0" * 16:
        return None
    return str(uuid.UUID(bytes_le=value))


def parse_container(path: str) -> AdiContainer:
    size = os.path.getsize(path)
    if size < 16:
        raise CorruptAdiError("file is too small to be an ADI container")

    with open(path, "rb") as f:
        head = f.read(0x800)
        f.seek(max(0, size - 0x2000))
        tail_base = f.tell()
        tail_window = f.read()

    if head[:4] != BIFH:
        raise CorruptAdiError(f"missing BIFH header at offset 0: {head[:4]!r}")

    header_size = _u32(head, 4)
    if header_size < 16 or header_size >= size:
        raise CorruptAdiError(f"invalid BIFH size: 0x{header_size:x}")

    header_crc32_valid = None
    if header_size <= len(head):
        header_record = bytearray(head[:header_size])
        header_record[8:12] = b"\0\0\0\0"
        header_crc32_valid = br_crc32(header_record) == _u32(head, 8)

    header = AdiHeader(
        size=header_size,
        crc32=_u32(head, 8),
        crc32_valid=header_crc32_valid,
        guid1=head[0x10:0x20],
        guid2=head[0x20:0x30],
        name=_utf16z(head[0x44:0x244]),
    )

    marker_pos = tail_window.rfind(BIFT)
    if marker_pos < 0:
        raise CorruptAdiError("missing BIFT tail marker near end of file")
    if marker_pos < 8:
        raise CorruptAdiError("BIFT marker does not have preceding size/crc fields")

    tail_size = _u32(tail_window, marker_pos - 4)
    tail_crc = _u32(tail_window, marker_pos - 8)
    tail_offset = tail_base + marker_pos + 4 - tail_size
    if tail_size < 12 or tail_offset < header_size or tail_offset + tail_size != size:
        raise CorruptAdiError(
            f"inconsistent BIFT tail: offset=0x{tail_offset:x} size=0x{tail_size:x} file=0x{size:x}"
        )

    with open(path, "rb") as f:
        f.seek(tail_offset)
        tail_buf = f.read(tail_size)

    tail_crc32_valid = None
    if len(tail_buf) == tail_size:
        tail_record = bytearray(tail_buf)
        tail_record[-12:-8] = b"\0\0\0\0"
        tail_crc32_valid = br_crc32(tail_record) == tail_crc

    data_length_in_set = None
    data_offset_in_set = None
    if tail_size >= IMAGE_FILE_TAIL_DATA_OFFSET_OFFSET + 8:
        data_length_in_set = _u64(tail_buf, IMAGE_FILE_TAIL_DATA_LENGTH_OFFSET)
        data_offset_in_set = _u64(tail_buf, IMAGE_FILE_TAIL_DATA_OFFSET_OFFSET)

    tail = AdiTail(
        offset=tail_offset,
        size=tail_size,
        crc32=tail_crc,
        crc32_valid=tail_crc32_valid,
        data_length_in_set=data_length_in_set,
        data_offset_in_set=data_offset_in_set,
        name=_utf16z(tail_buf[:0x400]),
    )
    return AdiContainer(path=path, size=size, header=header, tail=tail)


def image_set_reader_from_container(container: AdiContainer) -> ImageSetReader:
    if container.tail.data_length_in_set is None or container.tail.data_offset_in_set is None:
        raise CorruptAdiError("ADI tail does not contain image-set member offsets")
    if container.header.size + container.tail.data_length_in_set + container.tail.size > container.size:
        raise CorruptAdiError("image-set member length exceeds ADI file size")
    return ImageSetReader.single_member(
        container.path,
        physical_start=0,
        data_length=container.tail.data_length_in_set,
        logical_start=container.tail.data_offset_in_set,
        header_size=container.header.size,
    )


def image_set_members_from_containers(containers: Iterable[AdiContainer]) -> tuple[ImageSetMember, ...]:
    container_list = list(containers)
    if not container_list:
        raise CorruptAdiError("image set requires at least one ADI member")

    members: list[ImageSetMember] = []
    for container in container_list:
        if container.tail.data_length_in_set is None or container.tail.data_offset_in_set is None:
            raise CorruptAdiError("ADI tail does not contain image-set member offsets")
        if container.header.size + container.tail.data_length_in_set + container.tail.size > container.size:
            raise CorruptAdiError("image-set member length exceeds ADI file size")
        members.append(
            ImageSetMember(
                logical_start=container.tail.data_offset_in_set,
                physical_start=0,
                data_length=container.tail.data_length_in_set,
                header_size=container.header.size,
                path=Path(container.path),
            )
        )

    return tuple(sorted(members, key=lambda member: member.logical_start))


def image_set_reader_from_containers(containers: Iterable[AdiContainer]) -> ImageSetReader:
    container_list = list(containers)
    members = image_set_members_from_containers(container_list)
    expected = 0
    for member in members:
        if member.logical_start != expected:
            raise CorruptAdiError("image-set member ranges are not contiguous")
        expected = member.logical_end

    return ImageSetReader(members[0].path or container_list[0].path, members)


def image_set_reader_from_paths(paths: Iterable[str]) -> ImageSetReader:
    return image_set_reader_from_containers(parse_container(path) for path in paths)


def scan_markers(path: str, markers: Iterable[bytes] = DEFAULT_MARKERS, chunk_size: int = 8 * 1024 * 1024) -> list[MarkerHit]:
    marker_list = tuple(markers)
    max_marker = max(len(m) for m in marker_list)
    hits: list[MarkerHit] = []
    overlap = b""
    base = 0
    with open(path, "rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            buf = overlap + chunk
            buf_base = base - len(overlap)
            searchable_len = len(buf) if len(chunk) < chunk_size else len(buf) - max_marker + 1
            for marker in marker_list:
                start = 0
                while True:
                    pos = buf.find(marker, start, searchable_len)
                    if pos < 0:
                        break
                    hits.append(MarkerHit(marker, buf_base + pos))
                    start = pos + 1
            overlap = buf[-(max_marker - 1) :] if max_marker > 1 else b""
            base += len(chunk)
    return sorted(set(hits), key=lambda h: (h.offset, h.marker))


def parse_standard_header(buf: bytes, offset: int, *, file_offset: int = 0) -> StandardHeader:
    if offset < 0 or offset + STANDARD_HEADER_SIZE > len(buf):
        raise CorruptAdiError("standard header is outside buffer")
    record_type = _u32(buf, offset)
    size = _u32(buf, offset + 4)
    crc32 = _u32(buf, offset + 8)
    flags_or_reserved = _u32(buf, offset + 12)
    crc32_valid: bool | None = None
    if STANDARD_HEADER_SIZE <= size <= len(buf) - offset:
        record = bytearray(buf[offset : offset + size])
        record[8:12] = b"\0\0\0\0"
        crc32_valid = br_crc32(record) == crc32
    return StandardHeader(
        offset=file_offset + offset,
        record_type=record_type,
        size=size,
        crc32=crc32,
        flags_or_reserved=flags_or_reserved,
        crc32_valid=crc32_valid,
    )


def iter_standard_header_candidates(
    path: str,
    *,
    record_type: int | None = None,
    min_size: int = STANDARD_HEADER_SIZE,
    max_size: int = 256 * 1024 * 1024,
    chunk_size: int = 8 * 1024 * 1024,
) -> list[StandardHeader]:
    file_size = os.path.getsize(path)
    candidates: list[StandardHeader] = []
    type_needle = struct.pack("<I", record_type) if record_type is not None else None
    overlap = b"\0" * (STANDARD_HEADER_SIZE - 1)
    base = 0
    with open(path, "rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            buf = overlap + chunk
            buf_base = base - len(overlap)
            limit = len(buf) - STANDARD_HEADER_SIZE + 1
            if type_needle is None:
                positions = range(0, limit)
            else:
                found: list[int] = []
                start = 0
                while True:
                    pos = buf.find(type_needle, start)
                    if pos < 0:
                        break
                    if pos + STANDARD_HEADER_SIZE <= len(buf):
                        found.append(pos)
                    start = pos + 1
                positions = found
            for pos in positions:
                abs_pos = buf_base + pos
                if abs_pos < 0:
                    continue
                if pos + STANDARD_HEADER_SIZE > len(buf):
                    continue
                size = _u32(buf, pos + 4)
                if size < min_size or size > max_size:
                    continue
                if abs_pos + size > file_size:
                    continue
                try:
                    header = parse_standard_header(buf, pos, file_offset=buf_base)
                except struct.error:
                    continue
                if record_type is not None and header.record_type != record_type:
                    continue
                candidates.append(header)
            overlap = buf[-(STANDARD_HEADER_SIZE - 1) :]
            base += len(chunk)
    return candidates


def iter_standard_header_candidates_from_reader(
    reader: ExtentReader,
    *,
    record_type: int | None = None,
    min_size: int = STANDARD_HEADER_SIZE,
    max_size: int = 256 * 1024 * 1024,
    start: int = 0,
    length: int | None = None,
    chunk_size: int = 8 * 1024 * 1024,
) -> list[StandardHeader]:
    candidates: list[StandardHeader] = []
    type_needle = struct.pack("<I", record_type) if record_type is not None else None
    for buf_base, buf in reader.iter_chunks(start=start, length=length, chunk_size=chunk_size, overlap=STANDARD_HEADER_SIZE - 1):
        limit = len(buf) - STANDARD_HEADER_SIZE + 1
        if limit <= 0:
            continue
        if type_needle is None:
            positions = range(0, limit)
        else:
            found: list[int] = []
            search_start = 0
            while True:
                pos = buf.find(type_needle, search_start)
                if pos < 0:
                    break
                if pos + STANDARD_HEADER_SIZE <= len(buf):
                    found.append(pos)
                search_start = pos + 1
            positions = found
        for pos in positions:
            abs_pos = buf_base + pos
            if abs_pos < start:
                continue
            if pos + STANDARD_HEADER_SIZE > len(buf):
                continue
            size = _u32(buf, pos + 4)
            if size < min_size or size > max_size:
                continue
            if abs_pos + size > reader.size:
                continue
            try:
                header = parse_standard_header(buf, pos, file_offset=buf_base)
            except struct.error:
                continue
            if record_type is not None and header.record_type != record_type:
                continue
            candidates.append(header)
    return candidates


def iter_standard_header_candidates_multi_from_reader(
    reader: ExtentReader,
    *,
    record_types: Iterable[int],
    min_size: int = STANDARD_HEADER_SIZE,
    max_size: int = 256 * 1024 * 1024,
    start: int = 0,
    length: int | None = None,
    chunk_size: int = 8 * 1024 * 1024,
) -> list[StandardHeader]:
    needles = {struct.pack("<I", record_type): record_type for record_type in record_types}
    candidates: list[StandardHeader] = []
    for buf_base, buf in reader.iter_chunks(start=start, length=length, chunk_size=chunk_size, overlap=STANDARD_HEADER_SIZE - 1):
        limit = len(buf) - STANDARD_HEADER_SIZE + 1
        if limit <= 0:
            continue
        found: set[int] = set()
        for needle in needles:
            search_start = 0
            while True:
                pos = buf.find(needle, search_start)
                if pos < 0:
                    break
                if pos + STANDARD_HEADER_SIZE <= len(buf):
                    found.add(pos)
                search_start = pos + 1
        for pos in sorted(found):
            abs_pos = buf_base + pos
            if abs_pos < start:
                continue
            if pos + STANDARD_HEADER_SIZE > len(buf):
                continue
            size = _u32(buf, pos + 4)
            if size < min_size or size > max_size:
                continue
            if abs_pos + size > reader.size:
                continue
            try:
                header = parse_standard_header(buf, pos, file_offset=buf_base)
            except struct.error:
                continue
            if header.record_type not in needles.values():
                continue
            candidates.append(header)
    return candidates


def parse_data_block_index(buf: bytes, offset: int = 0, *, file_offset: int = 0) -> DataBlockIndex:
    header = parse_standard_header(buf, offset, file_offset=file_offset)
    if header.record_type != INDEX_TYPE_DATABLOCK:
        raise CorruptAdiError(f"not a data block index: type=0x{header.record_type:x}")
    if header.size > len(buf) - offset:
        raise CorruptAdiError("data block index is truncated")
    if header.size < 0x24:
        raise CorruptAdiError(f"data block index is too small: 0x{header.size:x}")

    block_count = _u32(buf, offset + 0x10)
    entry_count = _u32(buf, offset + 0x14)
    entry_size = _u32(buf, offset + 0x18)
    if entry_size != VDB_ENTRY_SIZE:
        raise CorruptAdiError(f"unsupported VDB entry size: 0x{entry_size:x}")
    refs_start = offset + 0x24
    refs_end = refs_start + block_count * 0x10
    if refs_end > offset + header.size:
        raise CorruptAdiError("data block refs exceed index size")

    refs: list[DataBlockRef] = []
    total_entries = 0
    for ref_off in range(refs_start, refs_end, 0x10):
        data_offset = _u64(buf, ref_off)
        data_size = _u32(buf, ref_off + 8)
        ref_entry_count = _u32(buf, ref_off + 12)
        total_entries += ref_entry_count
        refs.append(DataBlockRef(data_offset=data_offset, data_size=data_size, entry_count=ref_entry_count))
    if total_entries > entry_count:
        raise CorruptAdiError("block refs contain more entries than declared")
    if total_entries * entry_size > entry_count * entry_size:
        raise CorruptAdiError("VDB entry byte count exceeds declared capacity")
    return DataBlockIndex(header=header, block_refs=tuple(refs), entry_count=entry_count, entry_size=entry_size)


def parse_directory_index(buf: bytes, offset: int = 0, *, file_offset: int = 0) -> DirectoryIndex:
    header = parse_standard_header(buf, offset, file_offset=file_offset)
    if header.record_type not in (INDEX_TYPE_ROOT, INDEX_TYPE_VOLUME):
        raise CorruptAdiError(f"not a directory index: type=0x{header.record_type:x}")
    if header.size > len(buf) - offset:
        raise CorruptAdiError("directory index is truncated")
    if header.size < 0x14:
        raise CorruptAdiError(f"directory index is too small: 0x{header.size:x}")

    entry_count = _u32(buf, offset + 0x10)
    entries_start = offset + 0x14
    entries_end = entries_start + entry_count * 0x10
    if entries_end > offset + header.size:
        raise CorruptAdiError("directory entries exceed index size")

    entries: list[DirectoryEntry] = []
    for entry_off in range(entries_start, entries_end, 0x10):
        entries.append(
            DirectoryEntry(
                record_type=_u32(buf, entry_off),
                size=_u32(buf, entry_off + 4),
                offset=_u64(buf, entry_off + 8),
            )
        )
    return DirectoryIndex(header=header, entries=tuple(entries))


def parse_volume_metadata(buf: bytes, offset: int = 0, *, file_offset: int = 0) -> VolumeMetadata:
    header = parse_standard_header(buf, offset, file_offset=file_offset)
    if header.record_type != RECORD_TYPE_VOLUME_METADATA:
        raise CorruptAdiError(f"not a volume metadata record: type=0x{header.record_type:x}")
    if header.size > len(buf) - offset:
        raise CorruptAdiError("volume metadata record is truncated")
    if header.size < 0x30:
        raise CorruptAdiError(f"volume metadata record is too small: 0x{header.size:x}")

    raw = bytes(buf[offset : offset + header.size])
    return VolumeMetadata(
        header=header,
        raw=raw,
        bytes_per_sector=_u32(raw, 0x14) if len(raw) >= 0x18 else 0,
        partition_start_sector=_u64(raw, 0x18) if len(raw) >= 0x20 else 0,
        partition_total_sectors=_u64(raw, 0x20) if len(raw) >= 0x28 else 0,
        partition_type_guid=_guid_le_or_none(raw, 0x172),
        unique_partition_guid=_guid_le_or_none(raw, 0x182),
        first_label=_utf16z(raw[0x34:0xB0]) if len(raw) >= 0x36 else None,
        description=_utf16z(raw[0x12A:0x170]) if len(raw) >= 0x12C else None,
    )


def parse_volume_region(buf: bytes, offset: int = 0, *, file_offset: int = 0) -> VolumeRegion:
    header = parse_standard_header(buf, offset, file_offset=file_offset)
    if header.record_type != RECORD_TYPE_VOLUME_REGION:
        raise CorruptAdiError(f"not a volume region record: type=0x{header.record_type:x}")
    if header.size > len(buf) - offset:
        raise CorruptAdiError("volume region record is truncated")
    if header.size != 0x30:
        raise CorruptAdiError(f"unsupported volume region size: 0x{header.size:x}")

    raw = bytes(buf[offset : offset + header.size])
    values = tuple(_u32(raw, value_off) for value_off in range(0x10, 0x30, 4))
    return VolumeRegion(
        header=header,
        raw=raw,
        values=values,
        reg_no=values[0],
        block_begin_sector=values[1] | (values[2] << 32),
        total_sectors=values[3] | (values[4] << 32),
        clusters_per_block=values[5],
        sectors_per_cluster=values[6],
        bytes_per_sector=values[7],
    )


def parse_image_mode_info(buf: bytes, offset: int = 0, *, file_offset: int = 0) -> ImageModeInfo:
    header = parse_standard_header(buf, offset, file_offset=file_offset)
    if header.record_type not in (RECORD_TYPE_IMAGE_COMPRESS, RECORD_TYPE_IMAGE_ENCRYPT):
        raise CorruptAdiError(f"not an image mode record: type=0x{header.record_type:x}")
    if header.size > len(buf) - offset:
        raise CorruptAdiError("image mode record is truncated")
    if header.size != 0x18:
        raise CorruptAdiError(f"unsupported image mode record size: 0x{header.size:x}")

    raw = bytes(buf[offset : offset + header.size])
    return ImageModeInfo(header=header, raw=raw, mode=_u32(raw, 0x14))


def read_image_mode_info_from_reader(reader: ExtentReader, offset: int) -> ImageModeInfo:
    head = reader.read_at(offset, STANDARD_HEADER_SIZE)
    header = parse_standard_header(head, 0, file_offset=offset)
    if header.size < STANDARD_HEADER_SIZE:
        raise CorruptAdiError(f"invalid record size: 0x{header.size:x}")
    record = reader.read_at(offset, header.size)
    return parse_image_mode_info(record, 0, file_offset=offset)


def read_volume_metadata_from_reader(reader: ExtentReader, offset: int) -> VolumeMetadata:
    head = reader.read_at(offset, STANDARD_HEADER_SIZE)
    header = parse_standard_header(head, 0, file_offset=offset)
    if header.size < STANDARD_HEADER_SIZE:
        raise CorruptAdiError(f"invalid record size: 0x{header.size:x}")
    record = reader.read_at(offset, header.size)
    return parse_volume_metadata(record, 0, file_offset=offset)


def read_volume_region_from_reader(reader: ExtentReader, offset: int) -> VolumeRegion:
    head = reader.read_at(offset, STANDARD_HEADER_SIZE)
    header = parse_standard_header(head, 0, file_offset=offset)
    if header.size < STANDARD_HEADER_SIZE:
        raise CorruptAdiError(f"invalid record size: 0x{header.size:x}")
    record = reader.read_at(offset, header.size)
    return parse_volume_region(record, 0, file_offset=offset)


def read_data_block_index(path: str, offset: int) -> DataBlockIndex:
    with open(path, "rb") as f:
        f.seek(offset)
        head = f.read(STANDARD_HEADER_SIZE)
        header = parse_standard_header(head, 0, file_offset=offset)
        if header.size < STANDARD_HEADER_SIZE:
            raise CorruptAdiError(f"invalid record size: 0x{header.size:x}")
        f.seek(offset)
        record = f.read(header.size)
    return parse_data_block_index(record, 0, file_offset=offset)


def read_data_block_index_from_reader(reader: ExtentReader, offset: int) -> DataBlockIndex:
    head = reader.read_at(offset, STANDARD_HEADER_SIZE)
    header = parse_standard_header(head, 0, file_offset=offset)
    if header.size < STANDARD_HEADER_SIZE:
        raise CorruptAdiError(f"invalid record size: 0x{header.size:x}")
    record = reader.read_at(offset, header.size)
    return parse_data_block_index(record, 0, file_offset=offset)


def find_data_block_indexes_for_payload_end(
    reader: ExtentReader,
    payload_end: int,
    *,
    start: int = 0,
    length: int | None = None,
    chunk_size: int = 8 * 1024 * 1024,
) -> list[DataBlockIndex]:
    """Find CRC-valid data-block indexes whose referenced payload ends here."""
    matches: list[DataBlockIndex] = []
    headers = iter_standard_header_candidates_from_reader(
        reader,
        record_type=INDEX_TYPE_DATABLOCK,
        start=start,
        length=length,
        chunk_size=chunk_size,
    )
    for header in headers:
        try:
            index = read_data_block_index_from_reader(reader, header.offset)
        except CorruptAdiError:
            continue
        if index.header.crc32_valid is not True:
            continue
        if any(ref.data_offset + ref.data_size == payload_end for ref in index.block_refs):
            matches.append(index)
    return matches


def find_volume_record_sets(
    reader: ExtentReader,
    *,
    start: int = 0,
    length: int | None = None,
    chunk_size: int = 8 * 1024 * 1024,
) -> list[VolumeRecordSet]:
    """Find CRC-valid volume indexes and resolve their VDB table plus regions."""
    record_sets: list[VolumeRecordSet] = []
    data_block_indexes_by_payload_end: dict[int, list[DataBlockIndex]] = defaultdict(list)
    headers = iter_standard_header_candidates_multi_from_reader(
        reader,
        record_types=(INDEX_TYPE_DATABLOCK, INDEX_TYPE_VOLUME),
        max_size=1024 * 1024,
        start=start,
        length=length,
        chunk_size=chunk_size,
    )
    data_block_headers = [header for header in headers if header.record_type == INDEX_TYPE_DATABLOCK]
    volume_headers = [header for header in headers if header.record_type == INDEX_TYPE_VOLUME]
    for data_block_header in data_block_headers:
        if data_block_header.crc32_valid is not True:
            continue
        try:
            data_block_index = read_data_block_index_from_reader(reader, data_block_header.offset)
        except CorruptAdiError:
            continue
        if data_block_index.header.crc32_valid is not True:
            continue
        for ref in data_block_index.block_refs:
            data_block_indexes_by_payload_end[ref.data_offset + ref.data_size].append(data_block_index)

    for volume_header in volume_headers:
        if volume_header.crc32_valid is not True:
            continue
        try:
            volume_index = read_directory_index_from_reader(reader, volume_header.offset)
        except CorruptAdiError:
            continue
        if volume_index.header.crc32_valid is not True:
            continue

        data_block_entries = [entry for entry in volume_index.entries if entry.record_type == INDEX_TYPE_DATABLOCK]
        if len(data_block_entries) != 1:
            continue
        data_block_entry = data_block_entries[0]
        matches = data_block_indexes_by_payload_end.get(data_block_entry.offset, ())

        for data_block_index in matches:
            offset_delta = data_block_index.header.offset - data_block_entry.offset
            metadata: list[VolumeMetadata] = []
            regions: list[VolumeRegion] = []
            compress_mode: int | None = None
            encrypt_mode: int | None = None
            valid_records = True
            for entry in volume_index.entries:
                try:
                    if entry.record_type == RECORD_TYPE_VOLUME_METADATA:
                        volume_metadata = read_volume_metadata_from_reader(reader, entry.offset + offset_delta)
                        if volume_metadata.header.crc32_valid is not True:
                            valid_records = False
                            break
                        metadata.append(volume_metadata)
                    elif entry.record_type == RECORD_TYPE_VOLUME_REGION:
                        region = read_volume_region_from_reader(reader, entry.offset + offset_delta)
                        if region.header.crc32_valid is not True:
                            valid_records = False
                            break
                        regions.append(region)
                    elif entry.record_type in (RECORD_TYPE_IMAGE_COMPRESS, RECORD_TYPE_IMAGE_ENCRYPT):
                        mode_info = read_image_mode_info_from_reader(reader, entry.offset + offset_delta)
                        if mode_info.header.crc32_valid is not True:
                            valid_records = False
                            break
                        if entry.record_type == RECORD_TYPE_IMAGE_COMPRESS:
                            compress_mode = mode_info.mode
                        else:
                            encrypt_mode = mode_info.mode
                except CorruptAdiError:
                    valid_records = False
                    break
            if not valid_records or not regions:
                continue
            record_sets.append(
                VolumeRecordSet(
                    volume_index=volume_index,
                    data_block_entry=data_block_entry,
                    data_block_index=data_block_index,
                    offset_delta=offset_delta,
                    metadata=tuple(metadata),
                    regions=tuple(regions),
                    compress_mode=compress_mode,
                    encrypt_mode=encrypt_mode,
                )
            )

    return record_sets


def read_volume_record_set_from_offsets(
    reader: ExtentReader,
    *,
    volume_index_offset: int,
    data_block_index_offset: int,
) -> VolumeRecordSet:
    """Resolve a volume record set when its two index offsets are already known."""
    volume_index = read_directory_index_from_reader(reader, volume_index_offset)
    data_block_index = read_data_block_index_from_reader(reader, data_block_index_offset)
    if volume_index.header.crc32_valid is not True:
        raise CorruptAdiError("volume index CRC is invalid")
    if data_block_index.header.crc32_valid is not True:
        raise CorruptAdiError("data block index CRC is invalid")

    data_block_entries = [entry for entry in volume_index.entries if entry.record_type == INDEX_TYPE_DATABLOCK]
    if len(data_block_entries) != 1:
        raise CorruptAdiError("volume index does not reference exactly one data-block index")
    data_block_entry = data_block_entries[0]
    offset_delta = data_block_index.header.offset - data_block_entry.offset

    metadata: list[VolumeMetadata] = []
    regions: list[VolumeRegion] = []
    compress_mode: int | None = None
    encrypt_mode: int | None = None
    for entry in volume_index.entries:
        if entry.record_type == RECORD_TYPE_VOLUME_METADATA:
            volume_metadata = read_volume_metadata_from_reader(reader, entry.offset + offset_delta)
            if volume_metadata.header.crc32_valid is not True:
                raise CorruptAdiError("volume metadata CRC is invalid")
            metadata.append(volume_metadata)
        elif entry.record_type == RECORD_TYPE_VOLUME_REGION:
            region = read_volume_region_from_reader(reader, entry.offset + offset_delta)
            if region.header.crc32_valid is not True:
                raise CorruptAdiError("volume region CRC is invalid")
            regions.append(region)
        elif entry.record_type in (RECORD_TYPE_IMAGE_COMPRESS, RECORD_TYPE_IMAGE_ENCRYPT):
            mode_info = read_image_mode_info_from_reader(reader, entry.offset + offset_delta)
            if mode_info.header.crc32_valid is not True:
                raise CorruptAdiError("image mode CRC is invalid")
            if entry.record_type == RECORD_TYPE_IMAGE_COMPRESS:
                compress_mode = mode_info.mode
            else:
                encrypt_mode = mode_info.mode
    if not regions:
        raise CorruptAdiError("volume record set has no regions")
    return VolumeRecordSet(
        volume_index=volume_index,
        data_block_entry=data_block_entry,
        data_block_index=data_block_index,
        offset_delta=offset_delta,
        metadata=tuple(metadata),
        regions=tuple(regions),
        compress_mode=compress_mode,
        encrypt_mode=encrypt_mode,
    )


def read_directory_index_from_reader(reader: ExtentReader, offset: int) -> DirectoryIndex:
    head = reader.read_at(offset, STANDARD_HEADER_SIZE)
    header = parse_standard_header(head, 0, file_offset=offset)
    if header.size < STANDARD_HEADER_SIZE:
        raise CorruptAdiError(f"invalid record size: 0x{header.size:x}")
    record = reader.read_at(offset, header.size)
    return parse_directory_index(record, 0, file_offset=offset)


def parse_vdb_entry(raw: bytes) -> VdbEntry:
    if len(raw) != VDB_ENTRY_SIZE:
        raise CorruptAdiError(f"VDB entry must be 0x{VDB_ENTRY_SIZE:x} bytes")
    return VdbEntry(
        raw=raw,
        reg_no=_u32(raw, 0x00),
        block_no=_u64(raw, 0x04),
        img_offset=_u64(raw, 0x0C),
        old_size=_u32(raw, 0x14),
        new_size=_u32(raw, 0x18),
        crc32=_u32(raw, 0x1C),
    )


def read_vdb_entries(path: str, ref: DataBlockRef, *, offset_delta: int = 0) -> list[VdbEntry]:
    if ref.data_size % VDB_ENTRY_SIZE:
        raise CorruptAdiError("VDB block data size is not aligned to entry size")
    if ref.entry_count * VDB_ENTRY_SIZE > ref.data_size:
        raise CorruptAdiError("VDB entry count exceeds block data size")
    with open(path, "rb") as f:
        f.seek(ref.data_offset + offset_delta)
        data = f.read(ref.data_size)
    if len(data) != ref.data_size:
        raise CorruptAdiError("truncated VDB block data")
    entries: list[VdbEntry] = []
    for pos in range(0, ref.entry_count * VDB_ENTRY_SIZE, VDB_ENTRY_SIZE):
        raw = data[pos : pos + VDB_ENTRY_SIZE]
        entries.append(parse_vdb_entry(raw))
    return entries


def read_vdb_entries_from_reader(reader: ExtentReader, ref: DataBlockRef, *, offset_delta: int = 0) -> list[VdbEntry]:
    if ref.data_size % VDB_ENTRY_SIZE:
        raise CorruptAdiError("VDB block data size is not aligned to entry size")
    if ref.entry_count * VDB_ENTRY_SIZE > ref.data_size:
        raise CorruptAdiError("VDB entry count exceeds block data size")
    data = reader.read_at(ref.data_offset + offset_delta, ref.data_size)
    entries: list[VdbEntry] = []
    for pos in range(0, ref.entry_count * VDB_ENTRY_SIZE, VDB_ENTRY_SIZE):
        raw = data[pos : pos + VDB_ENTRY_SIZE]
        entries.append(parse_vdb_entry(raw))
    return entries

