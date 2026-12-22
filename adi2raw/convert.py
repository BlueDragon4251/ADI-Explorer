from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from collections.abc import Iterable
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
import binascii
from pathlib import Path
import struct
import uuid

from .blocks import decode_vdb_entry_to_container, decode_vdb_entry_to_extents, iter_logical_block_extents
from .errors import UnsupportedAdiError
from .model import (
    ConversionPlan,
    ConversionProgress,
    ConversionTarget,
    DecodeMethodCount,
    LogicalBlockExtent,
    VdbEntry,
    VerificationResult,
    VolumeRecordSet,
    VolumeRegion,
)
from .parser import (
    RECORD_TYPE_IMAGE_COMPRESS,
    RECORD_TYPE_IMAGE_ENCRYPT,
    find_volume_record_sets,
    image_set_reader_from_container,
    image_set_reader_from_paths,
    iter_standard_header_candidates_from_reader,
    parse_container,
    read_volume_record_set_from_offsets,
    read_image_mode_info_from_reader,
    read_vdb_entries_from_reader,
)
from .sources import ExtentReader, ImageSetReader


def plan_conversion(path: str, *, target_index: int | None = None) -> ConversionPlan:
    targets = discover_conversion_targets(path)
    if target_index is not None:
        try:
            target = _select_single_target(targets, target_index)
        except UnsupportedAdiError as exc:
            return ConversionPlan(
                source=path,
                output_size=0,
                block_count=0,
                verified=False,
                reason=str(exc),
            )
        return _plan_for_target(path, target, reason=f"target {target.index} is convertible")

    if len(targets) == 1:
        return _plan_for_target(path, targets[0], reason="single complete volume record set is convertible")

    reason = (
        "no complete volume record sets were discovered"
        if not targets
        else f"ambiguous conversion with {len(targets)} volume record sets; pass a target index"
    )
    return ConversionPlan(
        source=path,
        output_size=0,
        block_count=0,
        verified=False,
        reason=reason,
    )


def _plan_for_target(path: str, target: ConversionTarget, *, reason: str) -> ConversionPlan:
    try:
        _validate_supported_target(target)
    except UnsupportedAdiError as exc:
        return ConversionPlan(
            source=path,
            output_size=target.output_size,
            block_count=target.block_count,
            verified=False,
            reason=str(exc),
        )
    return ConversionPlan(
        source=path,
        output_size=target.output_size,
        block_count=target.block_count,
        verified=True,
        reason=reason,
    )


def discover_conversion_targets(path: str) -> list[ConversionTarget]:
    container = parse_container(path)
    source_reader = ExtentReader.contiguous(path, physical_start=0, size=container.size)
    image_set_reader_from_container(container)
    record_sets = find_volume_record_sets(source_reader, chunk_size=1024 * 1024)
    need_global_compress = any(record_set.compress_mode is None for record_set in record_sets)
    need_global_encrypt = any(record_set.encrypt_mode is None for record_set in record_sets)
    if need_global_compress or need_global_encrypt:
        global_compress_mode, global_encrypt_mode = _discover_global_modes(source_reader)
    else:
        global_compress_mode, global_encrypt_mode = None, None
    return [
        ConversionTarget(
            index=index,
            output_size=_record_set_output_size(record_set),
            block_count=record_set.data_block_index.entry_count,
            label=_record_set_label(record_set),
            description=_record_set_description(record_set),
            bytes_per_sector=_record_set_bytes_per_sector(record_set),
            partition_start_sector=_record_set_partition_start_sector(record_set),
            partition_total_sectors=_record_set_partition_total_sectors(record_set),
            partition_type_guid=_record_set_partition_type_guid(record_set),
            unique_partition_guid=_record_set_unique_partition_guid(record_set),
            compress_mode=record_set.compress_mode if record_set.compress_mode is not None else global_compress_mode,
            encrypt_mode=record_set.encrypt_mode if record_set.encrypt_mode is not None else global_encrypt_mode,
            volume_index_offset=record_set.volume_index.header.offset,
            data_block_index_offset=record_set.data_block_index.header.offset,
            region_count=len(record_set.regions),
            record_set=record_set,
        )
        for index, record_set in enumerate(record_sets)
    ]


def discover_conversion_targets_from_offsets(
    path: str,
    target_offsets: Iterable[tuple[int, int, int]],
) -> list[ConversionTarget]:
    container = parse_container(path)
    source_reader = ExtentReader.contiguous(path, physical_start=0, size=container.size)
    record_sets = [
        (
            index,
            read_volume_record_set_from_offsets(
                source_reader,
                volume_index_offset=volume_index_offset,
                data_block_index_offset=data_block_index_offset,
            ),
        )
        for index, volume_index_offset, data_block_index_offset in target_offsets
    ]
    return [_conversion_target_from_record_set(index, record_set) for index, record_set in record_sets]


def _conversion_target_from_record_set(index: int, record_set: VolumeRecordSet) -> ConversionTarget:
    return ConversionTarget(
        index=index,
        output_size=_record_set_output_size(record_set),
        block_count=record_set.data_block_index.entry_count,
        label=_record_set_label(record_set),
        description=_record_set_description(record_set),
        bytes_per_sector=_record_set_bytes_per_sector(record_set),
        partition_start_sector=_record_set_partition_start_sector(record_set),
        partition_total_sectors=_record_set_partition_total_sectors(record_set),
        partition_type_guid=_record_set_partition_type_guid(record_set),
        unique_partition_guid=_record_set_unique_partition_guid(record_set),
        compress_mode=record_set.compress_mode,
        encrypt_mode=record_set.encrypt_mode,
        volume_index_offset=record_set.volume_index.header.offset,
        data_block_index_offset=record_set.data_block_index.header.offset,
        region_count=len(record_set.regions),
        record_set=record_set,
    )


ProgressCallback = Callable[[ConversionProgress], None]


def convert_to_raw(
    path: str,
    output: str,
    *,
    target_index: int | None = None,
    member_paths: Iterable[str] | None = None,
    progress: ProgressCallback | None = None,
    workers: int = 1,
    target_offsets: Iterable[tuple[int, int, int]] | None = None,
) -> None:
    container = parse_container(path)
    source_reader = ExtentReader.contiguous(path, physical_start=0, size=container.size)
    image_set = _image_set_for_conversion(path, container, member_paths)
    targets = (
        discover_conversion_targets(path)
        if target_offsets is None
        else discover_conversion_targets_from_offsets(path, target_offsets)
    )
    if target_index is None:
        if not targets:
            raise UnsupportedAdiError("no complete volume record sets were discovered")
        if len(targets) != 1:
            raise UnsupportedAdiError(f"refusing ambiguous conversion with {len(targets)} volume record sets; pass a target index")
        target = targets[0]
    else:
        if target_index < 0 or target_index >= len(targets):
            raise UnsupportedAdiError(f"target index {target_index} is outside discovered target range 0..{len(targets) - 1}")
        target = targets[target_index]
    _validate_supported_target(target)
    write_record_set_to_raw(
        output,
        source_reader=source_reader,
        image_set=image_set,
        record_set=target.record_set,
        compress_mode=target.compress_mode,
        encrypt_mode=target.encrypt_mode,
        target_index=target.index,
        progress=progress,
        workers=workers,
    )


def convert_to_disk(
    path: str,
    output: str,
    *,
    target_indexes: Iterable[int] | None = None,
    member_paths: Iterable[str] | None = None,
    synthesize_gpt: bool = False,
    progress: ProgressCallback | None = None,
    workers: int = 1,
    target_offsets: Iterable[tuple[int, int, int]] | None = None,
) -> int:
    container = parse_container(path)
    source_reader = ExtentReader.contiguous(path, physical_start=0, size=container.size)
    image_set = _image_set_for_conversion(path, container, member_paths)
    targets = (
        discover_conversion_targets(path)
        if target_offsets is None
        else discover_conversion_targets_from_offsets(path, target_offsets)
    )
    selected_targets = _select_targets(targets, target_indexes)
    for target in selected_targets:
        _validate_supported_target(target)
    return write_targets_to_disk(
        output,
        source_reader=source_reader,
        image_set=image_set,
        targets=selected_targets,
        synthesize_gpt=synthesize_gpt,
        progress=progress,
        workers=workers,
    )


def verify_target_blocks(
    path: str,
    *,
    target_index: int | None = None,
    limit: int | None = None,
    member_paths: Iterable[str] | None = None,
    progress: ProgressCallback | None = None,
) -> VerificationResult:
    if limit is not None and limit < 0:
        raise ValueError("limit must be non-negative")

    container = parse_container(path)
    source_reader = ExtentReader.contiguous(path, physical_start=0, size=container.size)
    image_set = _image_set_for_conversion(path, container, member_paths)
    target = _select_single_target(discover_conversion_targets(path), target_index)
    _validate_supported_target(target)

    entries = _read_record_set_entries(source_reader, target.record_set)
    region_by_reg_no = {region.reg_no: region for region in target.record_set.regions}
    total_entries = len(entries)
    entries_to_check = total_entries if limit is None else min(limit, total_entries)
    extents_decoded = 0
    method_counts: Counter[str] = Counter()

    for entries_processed, entry in enumerate(entries[:entries_to_check], start=1):
        region = region_by_reg_no.get(entry.reg_no)
        if region is None:
            _emit_progress(
                progress,
                target_index=target.index,
                entries_processed=entries_processed,
                total_entries=total_entries,
                extents_written=extents_decoded,
            )
            continue
        container = decode_vdb_entry_to_container(
            image_set,
            entry,
            region,
            compress_mode=target.compress_mode,
            encrypt_mode=target.encrypt_mode,
        )
        method_counts[container.decoded.method] += 1
        extents = iter_logical_block_extents(container)
        for extent in extents:
            _validate_extent_within_target(target, extent)
        extents_decoded += len(extents)
        _emit_progress(
            progress,
            target_index=target.index,
            entries_processed=entries_processed,
            total_entries=total_entries,
            extents_written=extents_decoded,
        )

    return VerificationResult(
        target_index=target.index,
        entries_checked=entries_to_check,
        total_entries=total_entries,
        extents_decoded=extents_decoded,
        method_counts=tuple(
            DecodeMethodCount(method=method, count=count)
            for method, count in sorted(method_counts.items())
        ),
        limited=entries_to_check < total_entries,
    )


def _record_set_output_size(record_set: VolumeRecordSet) -> int:
    return max((region.block_begin_sector + region.total_sectors) * region.bytes_per_sector for region in record_set.regions)


def _image_set_for_conversion(path: str, container, member_paths: Iterable[str] | None) -> ImageSetReader:
    if member_paths is None:
        return image_set_reader_from_container(container)
    paths = [path]
    for member_path in member_paths:
        if member_path not in paths:
            paths.append(member_path)
    return image_set_reader_from_paths(paths)


def _record_set_label(record_set: VolumeRecordSet) -> str | None:
    for metadata in record_set.metadata:
        if metadata.first_label:
            return metadata.first_label
    return None


def _record_set_description(record_set: VolumeRecordSet) -> str | None:
    for metadata in record_set.metadata:
        if metadata.description:
            return metadata.description
    return None


def _record_set_bytes_per_sector(record_set: VolumeRecordSet) -> int | None:
    for metadata in record_set.metadata:
        if metadata.bytes_per_sector > 0:
            return metadata.bytes_per_sector
    return None


def _record_set_partition_start_sector(record_set: VolumeRecordSet) -> int | None:
    for metadata in record_set.metadata:
        if metadata.bytes_per_sector > 0 and metadata.partition_total_sectors > 0:
            return metadata.partition_start_sector
    return None


def _record_set_partition_total_sectors(record_set: VolumeRecordSet) -> int | None:
    for metadata in record_set.metadata:
        if metadata.partition_total_sectors > 0:
            return metadata.partition_total_sectors
    return None


def _record_set_partition_type_guid(record_set: VolumeRecordSet) -> str | None:
    for metadata in record_set.metadata:
        if metadata.partition_type_guid:
            return metadata.partition_type_guid
    return None


def _record_set_unique_partition_guid(record_set: VolumeRecordSet) -> str | None:
    for metadata in record_set.metadata:
        if metadata.unique_partition_guid:
            return metadata.unique_partition_guid
    return None


def _validate_supported_target(target: ConversionTarget) -> None:
    if target.compress_mode not in (None, 0, 1):
        raise UnsupportedAdiError(f"target {target.index} uses unsupported compression mode {target.compress_mode}")
    if target.encrypt_mode not in (None, 0):
        raise UnsupportedAdiError(f"target {target.index} uses unsupported encryption mode {target.encrypt_mode}")


def _discover_global_modes(source_reader: ExtentReader) -> tuple[int | None, int | None]:
    compress_mode = _discover_first_mode(source_reader, RECORD_TYPE_IMAGE_COMPRESS)
    encrypt_mode = _discover_first_mode(source_reader, RECORD_TYPE_IMAGE_ENCRYPT)
    return compress_mode, encrypt_mode


def _discover_first_mode(source_reader: ExtentReader, record_type: int) -> int | None:
    headers = iter_standard_header_candidates_from_reader(
        source_reader,
        record_type=record_type,
        max_size=0x100,
        chunk_size=1024 * 1024,
    )
    for header in headers:
        if header.crc32_valid is not True:
            continue
        return read_image_mode_info_from_reader(source_reader, header.offset).mode
    return None


def write_sparse_extents(
    output: str | Path,
    extents: Iterable[LogicalBlockExtent],
    *,
    total_size: int,
    bytes_per_sector: int,
) -> None:
    if total_size < 0:
        raise ValueError("total_size must be non-negative")
    if bytes_per_sector <= 0:
        raise ValueError("bytes_per_sector must be positive")

    with Path(output).open("wb") as f:
        f.truncate(total_size)
        for extent in extents:
            if extent.sector < 0:
                raise ValueError("extent sector must be non-negative")
            offset = extent.sector * bytes_per_sector
            end = offset + len(extent.data)
            if end > total_size:
                raise UnsupportedAdiError("logical extent exceeds output size")
            f.seek(offset)
            f.write(extent.data)


def write_volume_from_vdb_entries(
    output: str | Path,
    *,
    image_set: ImageSetReader,
    region: VolumeRegion,
    entries: Iterable[VdbEntry],
    compress_mode: int | None = None,
    encrypt_mode: int | None = None,
    progress: ProgressCallback | None = None,
) -> int:
    total_size = region.total_sectors * region.bytes_per_sector
    entry_list = list(entries)
    written_extents = 0

    if region.total_sectors < 0 or region.bytes_per_sector <= 0:
        raise ValueError("invalid volume region size")

    with Path(output).open("wb") as f:
        f.truncate(total_size)
        for entries_processed, entry in enumerate(entry_list, start=1):
            if entry.reg_no != region.reg_no:
                _emit_progress(
                    progress,
                    target_index=None,
                    entries_processed=entries_processed,
                    total_entries=len(entry_list),
                    extents_written=written_extents,
                )
                continue
            for extent in decode_vdb_entry_to_extents(
                image_set,
                entry,
                region,
                compress_mode=compress_mode,
                encrypt_mode=encrypt_mode,
            ):
                relative_sector = extent.sector - region.block_begin_sector
                if relative_sector < 0:
                    raise UnsupportedAdiError("logical extent precedes volume region")
                offset = relative_sector * region.bytes_per_sector
                end = offset + len(extent.data)
                if end > total_size:
                    raise UnsupportedAdiError("logical extent exceeds output size")
                f.seek(offset)
                f.write(extent.data)
                written_extents += 1
            _emit_progress(
                progress,
                target_index=None,
                entries_processed=entries_processed,
                total_entries=len(entry_list),
                extents_written=written_extents,
            )

    return written_extents


def write_regions_from_vdb_entries(
    output: str | Path,
    *,
    image_set: ImageSetReader,
    regions: Iterable[VolumeRegion],
    entries: Iterable[VdbEntry],
    compress_mode: int | None = None,
    encrypt_mode: int | None = None,
    target_index: int | None = None,
    progress: ProgressCallback | None = None,
    workers: int = 1,
) -> int:
    region_by_reg_no = {region.reg_no: region for region in regions}
    entry_list = list(entries)
    if not region_by_reg_no:
        raise ValueError("at least one volume region is required")
    byte_sizes = {region.bytes_per_sector for region in region_by_reg_no.values()}
    if len(byte_sizes) != 1:
        raise UnsupportedAdiError("regions use mixed bytes-per-sector values")
    bytes_per_sector = byte_sizes.pop()
    if bytes_per_sector <= 0:
        raise ValueError("invalid bytes-per-sector value")

    total_size = max(
        (region.block_begin_sector + region.total_sectors) * bytes_per_sector
        for region in region_by_reg_no.values()
    )
    written_extents = 0

    with Path(output).open("wb") as f:
        f.truncate(total_size)
        decoded_entries = _iter_decoded_entry_extents(
            image_set=image_set,
            entries=entry_list,
            region_by_reg_no=region_by_reg_no,
            compress_mode=compress_mode,
            encrypt_mode=encrypt_mode,
            workers=workers,
        )
        for entries_processed, (_entry, region, extents) in enumerate(decoded_entries, start=1):
            if region is None:
                _emit_progress(progress, target_index=target_index, entries_processed=entries_processed, total_entries=len(entry_list), extents_written=written_extents)
                continue
            for extent in extents:
                if extent.sector < 0:
                    raise UnsupportedAdiError("logical extent has negative sector")
                offset = extent.sector * bytes_per_sector
                end = offset + len(extent.data)
                if end > total_size:
                    raise UnsupportedAdiError("logical extent exceeds output size")
                f.seek(offset)
                f.write(extent.data)
                written_extents += 1
            _emit_progress(
                progress,
                target_index=target_index,
                entries_processed=entries_processed,
                total_entries=len(entry_list),
                extents_written=written_extents,
            )

    return written_extents


def write_record_set_to_raw(
    output: str | Path,
    *,
    source_reader: ExtentReader,
    image_set: ImageSetReader,
    record_set: VolumeRecordSet,
    compress_mode: int | None = None,
    encrypt_mode: int | None = None,
    target_index: int | None = None,
    progress: ProgressCallback | None = None,
    workers: int = 1,
) -> int:
    entries = _read_record_set_entries(source_reader, record_set)
    return write_regions_from_vdb_entries(
        output,
        image_set=image_set,
        regions=record_set.regions,
        entries=entries,
        compress_mode=record_set.compress_mode if compress_mode is None else compress_mode,
        encrypt_mode=record_set.encrypt_mode if encrypt_mode is None else encrypt_mode,
        target_index=target_index,
        progress=progress,
        workers=workers,
    )


def write_targets_to_disk(
    output: str | Path,
    *,
    source_reader: ExtentReader,
    image_set: ImageSetReader,
    targets: Iterable[ConversionTarget],
    synthesize_gpt: bool = False,
    progress: ProgressCallback | None = None,
    workers: int = 1,
) -> int:
    target_list = list(targets)
    if not target_list:
        raise UnsupportedAdiError("no conversion targets were selected")

    bytes_per_sector = _target_bytes_per_sector(target_list)
    data_end_sector = max(
        target.partition_start_sector + target.partition_total_sectors
        for target in target_list
        if target.partition_start_sector is not None and target.partition_total_sectors is not None
    )
    total_sectors = data_end_sector + (33 if synthesize_gpt else 0)
    total_size = total_sectors * bytes_per_sector
    written_extents = 0

    with Path(output).open("wb") as f:
        f.truncate(total_size)
        if synthesize_gpt:
            _write_gpt(f, target_list, bytes_per_sector=bytes_per_sector, total_size=total_size)
        for target in target_list:
            _validate_supported_target(target)
            if target.partition_start_sector is None or target.partition_total_sectors is None:
                raise UnsupportedAdiError(f"target {target.index} does not have partition placement metadata")
            entries = _read_record_set_entries(source_reader, target.record_set)
            region_by_reg_no = {region.reg_no: region for region in target.record_set.regions}
            decoded_entries = _iter_decoded_entry_extents(
                image_set=image_set,
                entries=entries,
                region_by_reg_no=region_by_reg_no,
                compress_mode=target.compress_mode,
                encrypt_mode=target.encrypt_mode,
                workers=workers,
            )
            for entries_processed, (_entry, region, extents) in enumerate(decoded_entries, start=1):
                if region is None:
                    _emit_progress(
                        progress,
                        target_index=target.index,
                        entries_processed=entries_processed,
                        total_entries=len(entries),
                        extents_written=written_extents,
                    )
                    continue
                for extent in extents:
                    if extent.sector < 0 or extent.sector >= target.partition_total_sectors:
                        raise UnsupportedAdiError("logical extent exceeds target partition sector range")
                    disk_sector = target.partition_start_sector + extent.sector
                    offset = disk_sector * bytes_per_sector
                    end = offset + len(extent.data)
                    if end > total_size:
                        raise UnsupportedAdiError("logical extent exceeds assembled disk size")
                    f.seek(offset)
                    f.write(extent.data)
                    written_extents += 1
                _emit_progress(
                    progress,
                    target_index=target.index,
                    entries_processed=entries_processed,
                    total_entries=len(entries),
                    extents_written=written_extents,
                )

    return written_extents


def _iter_decoded_entry_extents(
    *,
    image_set: ImageSetReader,
    entries: list[VdbEntry],
    region_by_reg_no: dict[int, VolumeRegion],
    compress_mode: int | None,
    encrypt_mode: int | None,
    workers: int,
):
    if workers < 1:
        raise ValueError("workers must be positive")
    tasks = (
        (image_set, entry, region_by_reg_no.get(entry.reg_no), compress_mode, encrypt_mode)
        for entry in entries
    )
    if workers == 1:
        for task in tasks:
            yield _decode_entry_extents_task(task)
        return
    with ProcessPoolExecutor(max_workers=workers) as executor:
        task_iter = iter(tasks)
        pending = set()
        max_pending = max(workers * 2, 1)
        for _ in range(max_pending):
            try:
                pending.add(executor.submit(_decode_entry_extents_task, next(task_iter)))
            except StopIteration:
                break
        while pending:
            done, pending = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                yield future.result()
                try:
                    pending.add(executor.submit(_decode_entry_extents_task, next(task_iter)))
                except StopIteration:
                    pass


def _decode_entry_extents_task(task):
    image_set, entry, region, compress_mode, encrypt_mode = task
    if region is None:
        return entry, None, []
    extents = decode_vdb_entry_to_extents(
        image_set,
        entry,
        region,
        compress_mode=compress_mode,
        encrypt_mode=encrypt_mode,
    )
    return (
        entry,
        region,
        _coalesce_extents(extents, bytes_per_sector=region.bytes_per_sector),
    )


def _coalesce_extents(extents: Iterable[LogicalBlockExtent], *, bytes_per_sector: int) -> list[LogicalBlockExtent]:
    if bytes_per_sector <= 0:
        raise ValueError("bytes_per_sector must be positive")
    merged: list[LogicalBlockExtent] = []
    for extent in extents:
        if merged:
            previous = merged[-1]
            previous_sectors = len(previous.data) // bytes_per_sector
            if len(previous.data) % bytes_per_sector == 0 and previous.sector + previous_sectors == extent.sector:
                merged[-1] = LogicalBlockExtent(sector=previous.sector, data=previous.data + extent.data)
                continue
        merged.append(extent)
    return merged


def _write_gpt(f, targets: list[ConversionTarget], *, bytes_per_sector: int, total_size: int) -> None:
    if bytes_per_sector != 512:
        raise UnsupportedAdiError("GPT synthesis currently requires 512-byte sectors")
    total_sectors = total_size // bytes_per_sector
    if total_size % bytes_per_sector != 0 or total_sectors < 34:
        raise UnsupportedAdiError("disk image is too small or unaligned for GPT synthesis")
    if len(targets) > 128:
        raise UnsupportedAdiError("GPT synthesis supports up to 128 partition entries")

    first_usable = 34
    last_usable = total_sectors - 34
    _validate_gpt_partition_ranges(targets, first_usable_lba=first_usable, last_usable_lba=last_usable)
    disk_guid = _stable_disk_guid(targets)
    entries = bytearray(128 * 128)
    for index, target in enumerate(targets):
        if target.partition_start_sector is None or target.partition_total_sectors is None:
            raise UnsupportedAdiError(f"target {target.index} does not have partition placement metadata")
        if target.partition_type_guid is None:
            raise UnsupportedAdiError(f"target {target.index} does not have a GPT partition type GUID")
        first_lba = target.partition_start_sector
        last_lba = first_lba + target.partition_total_sectors - 1
        entry_offset = index * 128
        entries[entry_offset : entry_offset + 16] = uuid.UUID(target.partition_type_guid).bytes_le
        unique_guid = uuid.UUID(target.unique_partition_guid).bytes_le if target.unique_partition_guid else uuid.uuid5(
            disk_guid, f"partition-{target.index}-{first_lba}-{last_lba}"
        ).bytes_le
        entries[entry_offset + 16 : entry_offset + 32] = unique_guid
        entries[entry_offset + 32 : entry_offset + 40] = first_lba.to_bytes(8, "little")
        entries[entry_offset + 40 : entry_offset + 48] = last_lba.to_bytes(8, "little")
        label = target.label or target.description or f"target-{target.index}"
        entries[entry_offset + 56 : entry_offset + 128] = _gpt_name(label)

    entries_crc = binascii.crc32(entries) & 0xFFFFFFFF
    backup_entries_lba = total_sectors - 33

    f.seek(0)
    f.write(_protective_mbr(total_sectors))
    f.seek(bytes_per_sector * 2)
    f.write(entries)
    f.seek(bytes_per_sector)
    f.write(
        _gpt_header(
            current_lba=1,
            backup_lba=total_sectors - 1,
            first_usable_lba=first_usable,
            last_usable_lba=last_usable,
            disk_guid=disk_guid,
            partition_entries_lba=2,
            partition_entries_crc32=entries_crc,
        )
    )

    f.seek(bytes_per_sector * backup_entries_lba)
    f.write(entries)
    f.seek(bytes_per_sector * (total_sectors - 1))
    f.write(
        _gpt_header(
            current_lba=total_sectors - 1,
            backup_lba=1,
            first_usable_lba=first_usable,
            last_usable_lba=last_usable,
            disk_guid=disk_guid,
            partition_entries_lba=backup_entries_lba,
            partition_entries_crc32=entries_crc,
        )
    )


def _validate_gpt_partition_ranges(
    targets: list[ConversionTarget],
    *,
    first_usable_lba: int,
    last_usable_lba: int,
) -> None:
    ranges: list[tuple[int, int, int]] = []
    for target in targets:
        if target.partition_start_sector is None or target.partition_total_sectors is None:
            raise UnsupportedAdiError(f"target {target.index} does not have partition placement metadata")
        if target.partition_total_sectors <= 0:
            raise UnsupportedAdiError(f"target {target.index} has invalid partition size")
        first_lba = target.partition_start_sector
        last_lba = first_lba + target.partition_total_sectors - 1
        if first_lba < first_usable_lba or last_lba > last_usable_lba:
            raise UnsupportedAdiError(f"target {target.index} partition range is outside GPT usable sectors")
        ranges.append((first_lba, last_lba, target.index))

    ranges.sort()
    previous_first, previous_last, previous_index = ranges[0]
    for first_lba, last_lba, target_index in ranges[1:]:
        if first_lba <= previous_last:
            raise UnsupportedAdiError(f"target {target_index} partition range overlaps target {previous_index}")
        previous_first, previous_last, previous_index = first_lba, last_lba, target_index


def _protective_mbr(total_sectors: int) -> bytes:
    mbr = bytearray(512)
    mbr[0x1BE + 4] = 0xEE
    mbr[0x1BE + 8 : 0x1BE + 12] = (1).to_bytes(4, "little")
    mbr[0x1BE + 12 : 0x1BE + 16] = min(total_sectors - 1, 0xFFFFFFFF).to_bytes(4, "little")
    mbr[510:512] = b"\x55\xaa"
    return bytes(mbr)


def _gpt_header(
    *,
    current_lba: int,
    backup_lba: int,
    first_usable_lba: int,
    last_usable_lba: int,
    disk_guid: uuid.UUID,
    partition_entries_lba: int,
    partition_entries_crc32: int,
) -> bytes:
    header = bytearray(512)
    header[0:8] = b"EFI PART"
    header[8:12] = (0x00010000).to_bytes(4, "little")
    header[12:16] = (92).to_bytes(4, "little")
    header[24:32] = current_lba.to_bytes(8, "little")
    header[32:40] = backup_lba.to_bytes(8, "little")
    header[40:48] = first_usable_lba.to_bytes(8, "little")
    header[48:56] = last_usable_lba.to_bytes(8, "little")
    header[56:72] = disk_guid.bytes_le
    header[72:80] = partition_entries_lba.to_bytes(8, "little")
    header[80:84] = (128).to_bytes(4, "little")
    header[84:88] = (128).to_bytes(4, "little")
    header[88:92] = partition_entries_crc32.to_bytes(4, "little")
    crc = binascii.crc32(header[:92]) & 0xFFFFFFFF
    header[16:20] = crc.to_bytes(4, "little")
    return bytes(header)


def _stable_disk_guid(targets: list[ConversionTarget]) -> uuid.UUID:
    seed = "|".join(
        f"{target.partition_type_guid}:{target.unique_partition_guid}:{target.partition_start_sector}:{target.partition_total_sectors}"
        for target in targets
    )
    return uuid.uuid5(uuid.NAMESPACE_URL, f"adi2raw:gpt:{seed}")


def _gpt_name(label: str) -> bytes:
    cleaned = label.lstrip("*")
    return cleaned.encode("utf-16le", "replace")[:72].ljust(72, b"\0")


def _read_record_set_entries(source_reader: ExtentReader, record_set: VolumeRecordSet) -> list[VdbEntry]:
    entries: list[VdbEntry] = []
    for ref in record_set.data_block_index.block_refs:
        entries.extend(read_vdb_entries_from_reader(source_reader, ref, offset_delta=record_set.offset_delta))
    return entries


def _validate_extent_within_target(target: ConversionTarget, extent: LogicalBlockExtent) -> None:
    if extent.sector < 0:
        raise UnsupportedAdiError("logical extent has negative sector")
    bytes_per_sector = target.bytes_per_sector
    if bytes_per_sector is None:
        bytes_per_sector = _target_bytes_per_sector([target])
    offset = extent.sector * bytes_per_sector
    end = offset + len(extent.data)
    if end > target.output_size:
        raise UnsupportedAdiError("logical extent exceeds target output size")


def _emit_progress(
    progress: ProgressCallback | None,
    *,
    target_index: int | None,
    entries_processed: int,
    total_entries: int | None,
    extents_written: int,
) -> None:
    if progress is None:
        return
    progress(
        ConversionProgress(
            target_index=target_index,
            entries_processed=entries_processed,
            total_entries=total_entries,
            extents_written=extents_written,
        )
    )


def _select_targets(targets: list[ConversionTarget], target_indexes: Iterable[int] | None) -> list[ConversionTarget]:
    if target_indexes is None:
        return targets
    selected: list[ConversionTarget] = []
    for target_index in target_indexes:
        if target_index < 0 or target_index >= len(targets):
            raise UnsupportedAdiError(f"target index {target_index} is outside discovered target range 0..{len(targets) - 1}")
        selected.append(targets[target_index])
    return selected


def _select_single_target(targets: list[ConversionTarget], target_index: int | None) -> ConversionTarget:
    if target_index is None:
        if not targets:
            raise UnsupportedAdiError("no complete volume record sets were discovered")
        if len(targets) != 1:
            raise UnsupportedAdiError(f"refusing ambiguous verification with {len(targets)} volume record sets; pass a target index")
        return targets[0]
    if target_index < 0 or target_index >= len(targets):
        raise UnsupportedAdiError(f"target index {target_index} is outside discovered target range 0..{len(targets) - 1}")
    return targets[target_index]


def _target_bytes_per_sector(targets: list[ConversionTarget]) -> int:
    sizes = {target.bytes_per_sector for target in targets if target.bytes_per_sector is not None}
    if len(sizes) != 1:
        raise UnsupportedAdiError("selected targets do not have one consistent bytes-per-sector value")
    bytes_per_sector = sizes.pop()
    if bytes_per_sector <= 0:
        raise UnsupportedAdiError("selected targets have invalid bytes-per-sector metadata")
    return bytes_per_sector

