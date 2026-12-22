from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AdiHeader:
    size: int
    crc32: int
    crc32_valid: bool | None
    guid1: bytes
    guid2: bytes
    name: str | None


@dataclass(frozen=True)
class AdiTail:
    offset: int
    size: int
    crc32: int
    crc32_valid: bool | None
    data_length_in_set: int | None
    data_offset_in_set: int | None
    name: str | None


@dataclass(frozen=True)
class MarkerHit:
    marker: bytes
    offset: int


@dataclass(frozen=True)
class StandardHeader:
    offset: int
    record_type: int
    size: int
    crc32: int
    flags_or_reserved: int
    crc32_valid: bool | None


@dataclass(frozen=True)
class DataBlockRef:
    data_offset: int
    data_size: int
    entry_count: int


@dataclass(frozen=True)
class DataBlockIndex:
    header: StandardHeader
    block_refs: tuple[DataBlockRef, ...]
    entry_count: int
    entry_size: int


@dataclass(frozen=True)
class DirectoryEntry:
    record_type: int
    size: int
    offset: int


@dataclass(frozen=True)
class DirectoryIndex:
    header: StandardHeader
    entries: tuple[DirectoryEntry, ...]


@dataclass(frozen=True)
class VolumeRecordSet:
    volume_index: DirectoryIndex
    data_block_entry: DirectoryEntry
    data_block_index: DataBlockIndex
    offset_delta: int
    metadata: tuple["VolumeMetadata", ...]
    regions: tuple["VolumeRegion", ...]
    compress_mode: int | None
    encrypt_mode: int | None


@dataclass(frozen=True)
class VolumeMetadata:
    header: StandardHeader
    raw: bytes
    bytes_per_sector: int
    partition_start_sector: int
    partition_total_sectors: int
    partition_type_guid: str | None
    unique_partition_guid: str | None
    first_label: str | None
    description: str | None


@dataclass(frozen=True)
class VolumeRegion:
    header: StandardHeader
    raw: bytes
    values: tuple[int, ...]
    reg_no: int
    block_begin_sector: int
    total_sectors: int
    clusters_per_block: int
    sectors_per_cluster: int
    bytes_per_sector: int


@dataclass(frozen=True)
class ImageModeInfo:
    header: StandardHeader
    raw: bytes
    mode: int


@dataclass(frozen=True)
class VdbEntry:
    raw: bytes
    reg_no: int
    block_no: int
    img_offset: int
    old_size: int
    new_size: int
    crc32: int


@dataclass(frozen=True)
class StoredBlock:
    entry: VdbEntry
    stored_offset: int
    stored: bytes


@dataclass(frozen=True)
class DecodedBlock:
    entry: VdbEntry
    data: bytes
    method: str
    crc32_valid: bool


@dataclass(frozen=True)
class DecodedBlockContainer:
    decoded: DecodedBlock
    region: VolumeRegion
    bitmap: bytes
    data: bytes

    @property
    def block_data_size(self) -> int:
        return len(self.data)


@dataclass(frozen=True)
class LogicalBlockExtent:
    sector: int
    data: bytes


@dataclass(frozen=True)
class AdiContainer:
    path: str
    size: int
    header: AdiHeader
    tail: AdiTail


@dataclass(frozen=True)
class ConversionPlan:
    source: str
    output_size: int
    block_count: int
    verified: bool
    reason: str


@dataclass(frozen=True)
class ConversionTarget:
    index: int
    output_size: int
    block_count: int
    label: str | None
    description: str | None
    bytes_per_sector: int | None
    partition_start_sector: int | None
    partition_total_sectors: int | None
    partition_type_guid: str | None
    unique_partition_guid: str | None
    compress_mode: int | None
    encrypt_mode: int | None
    volume_index_offset: int
    data_block_index_offset: int
    region_count: int
    record_set: VolumeRecordSet


@dataclass(frozen=True)
class ConversionProgress:
    target_index: int | None
    entries_processed: int
    total_entries: int | None
    extents_written: int


@dataclass(frozen=True)
class DecodeMethodCount:
    method: str
    count: int


@dataclass(frozen=True)
class VerificationResult:
    target_index: int
    entries_checked: int
    total_entries: int
    extents_decoded: int
    method_counts: tuple[DecodeMethodCount, ...]
    limited: bool

