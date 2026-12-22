from __future__ import annotations

import zlib

try:
    from lz4 import block as lz4_block
except ImportError:  # pragma: no cover - depends on optional native package
    lz4_block = None

from .crc import br_crc32
from .errors import CorruptAdiError, UnsupportedAdiError
from .model import DecodedBlock, DecodedBlockContainer, LogicalBlockExtent, StoredBlock, VdbEntry, VolumeRegion
from .sources import ExtentReader, ImageSetReader


def read_stored_block_from_reader(reader: ExtentReader, entry: VdbEntry, *, offset_delta: int = 0) -> StoredBlock:
    """Read the encoded/direct block payload addressed by a VDB entry."""
    if entry.new_size < 0:
        raise CorruptAdiError("negative stored block size")
    stored_offset = entry.img_offset + offset_delta
    return StoredBlock(
        entry=entry,
        stored_offset=stored_offset,
        stored=reader.read_at(stored_offset, entry.new_size),
    )


def read_stored_block_from_image_set(reader: ImageSetReader, entry: VdbEntry) -> StoredBlock:
    """Read a stored block through AOMEI image-set logical addressing."""
    if entry.new_size < 0:
        raise CorruptAdiError("negative stored block size")
    return StoredBlock(
        entry=entry,
        stored_offset=entry.img_offset,
        stored=reader.read_at(entry.img_offset, entry.new_size),
    )


def _decoded_if_valid(entry: VdbEntry, data: bytes, method: str) -> DecodedBlock | None:
    if len(data) != entry.old_size:
        return None
    crc32_valid = br_crc32(data) == entry.crc32
    if not crc32_valid:
        return None
    return DecodedBlock(entry=entry, data=data, method=method, crc32_valid=True)


def _decode_lz4_block(data: bytes, output_size: int) -> bytes:
    if lz4_block is not None:
        try:
            return lz4_block.decompress(data, uncompressed_size=output_size)
        except lz4_block.LZ4BlockError as exc:
            raise CorruptAdiError("native LZ4 decode failed") from exc

    output = bytearray()
    pos = 0
    data_len = len(data)

    while pos < data_len:
        token = data[pos]
        pos += 1

        literal_len = token >> 4
        if literal_len == 0x0F:
            while pos < data_len:
                extra = data[pos]
                pos += 1
                literal_len += extra
                if extra != 0xFF:
                    break

        literal_end = pos + literal_len
        if literal_end > data_len:
            raise CorruptAdiError("LZ4 literal run exceeds stored block")
        output.extend(data[pos:literal_end])
        pos = literal_end

        if pos == data_len:
            break
        if pos + 2 > data_len:
            raise CorruptAdiError("LZ4 match offset exceeds stored block")

        match_offset = data[pos] | (data[pos + 1] << 8)
        pos += 2
        if match_offset == 0 or match_offset > len(output):
            raise CorruptAdiError("invalid LZ4 match offset")

        match_len = token & 0x0F
        if match_len == 0x0F:
            while pos < data_len:
                extra = data[pos]
                pos += 1
                match_len += extra
                if extra != 0xFF:
                    break
        match_len += 4

        if len(output) + match_len > output_size:
            raise CorruptAdiError("LZ4 output exceeds VDB OldSize")

        match_start = len(output) - match_offset
        for index in range(match_len):
            output.append(output[match_start + index])

    if len(output) != output_size:
        raise CorruptAdiError("LZ4 output length does not match VDB OldSize")
    return bytes(output)


def decode_stored_block(block: StoredBlock, *, compress_mode: int | None = None, encrypt_mode: int | None = None) -> DecodedBlock:
    """Decode a stored VDB block when the currently known transform is sufficient.

    AOMEI's reader uses the direct path when NewSize equals OldSize. Otherwise
    it runs the bytes through its converter object, which may decrypt and/or
    uncompress. Compression mode 1 is an LZ4 block stream. All decode paths are
    accepted only when both OldSize and BRCrc32 match the VDB entry.

    Unknown mode values are allowed only for low-level probing. Public
    conversion passes known target modes so decoded blocks cannot be accepted
    through a codec that the ADI did not advertise.
    """
    entry = block.entry
    if entry.new_size != len(block.stored):
        raise CorruptAdiError("stored block length does not match VDB NewSize")
    if encrypt_mode not in (None, 0):
        raise UnsupportedAdiError(f"unsupported encryption mode {encrypt_mode}")
    if compress_mode not in (None, 0, 1):
        raise UnsupportedAdiError(f"unsupported compression mode {compress_mode}")

    direct = _decoded_if_valid(entry, block.stored, "direct")
    if direct is not None:
        return direct
    if compress_mode == 0:
        raise CorruptAdiError("stored block is not direct despite compression mode 0")

    try:
        decoded = _decode_lz4_block(block.stored, entry.old_size)
    except CorruptAdiError:
        pass
    else:
        valid = _decoded_if_valid(entry, decoded, "aomei-lz4")
        if valid is not None:
            return valid
    if compress_mode == 1:
        raise CorruptAdiError("stored block is not valid AOMEI LZ4 despite compression mode 1")

    for method, wbits in (("zlib", 15), ("raw-deflate", -15), ("gzip", 31), ("auto-zlib-gzip", 47)):
        try:
            decoded = zlib.decompress(block.stored, wbits)
        except zlib.error:
            continue
        valid = _decoded_if_valid(entry, decoded, method)
        if valid is not None:
            return valid

    raise CorruptAdiError("stored block transform is not decoded by known direct/LZ4/zlib paths")


def split_decoded_block_container(decoded: DecodedBlock, region: VolumeRegion) -> DecodedBlockContainer:
    """Split AOMEI's decoded block container into bitmap bytes and packed data bytes."""
    if decoded.entry.reg_no != region.reg_no:
        raise CorruptAdiError("decoded block RegNo does not match volume region")
    if region.clusters_per_block <= 0 or region.sectors_per_cluster <= 0 or region.bytes_per_sector <= 0:
        raise CorruptAdiError("volume region has invalid block geometry")

    bitmap_len = (region.clusters_per_block + 7) >> 3
    if len(decoded.data) < bitmap_len:
        raise CorruptAdiError("decoded block container is smaller than bitmap")
    bitmap = decoded.data[:bitmap_len]
    present_clusters = sum(
        1
        for cluster_index in range(region.clusters_per_block)
        if bitmap[cluster_index >> 3] & (1 << (cluster_index & 7))
    )
    data_len = present_clusters * region.sectors_per_cluster * region.bytes_per_sector
    if bitmap_len + data_len != len(decoded.data):
        raise CorruptAdiError("decoded block container size does not match region geometry")

    return DecodedBlockContainer(
        decoded=decoded,
        region=region,
        bitmap=bitmap,
        data=decoded.data[bitmap_len:],
    )


def iter_logical_block_extents(container: DecodedBlockContainer) -> list[LogicalBlockExtent]:
    """Materialize present cluster data into logical sector extents."""
    region = container.region
    entry = container.decoded.entry
    cluster_size = region.sectors_per_cluster * region.bytes_per_sector
    block_start_sector = (
        region.block_begin_sector
        + entry.block_no * region.clusters_per_block * region.sectors_per_cluster
    )

    extents: list[LogicalBlockExtent] = []
    data_start = 0
    for cluster_index in range(region.clusters_per_block):
        if not (container.bitmap[cluster_index >> 3] & (1 << (cluster_index & 7))):
            continue
        data_end = data_start + cluster_size
        if data_end > len(container.data):
            raise CorruptAdiError("cluster data exceeds decoded block payload")
        extents.append(
            LogicalBlockExtent(
                sector=block_start_sector + cluster_index * region.sectors_per_cluster,
                data=container.data[data_start:data_end],
            )
        )
        data_start = data_end
    return extents


def decode_vdb_entry_to_container(
    reader: ImageSetReader,
    entry: VdbEntry,
    region: VolumeRegion,
    *,
    compress_mode: int | None = None,
    encrypt_mode: int | None = None,
) -> DecodedBlockContainer:
    stored = read_stored_block_from_image_set(reader, entry)
    decoded = decode_stored_block(stored, compress_mode=compress_mode, encrypt_mode=encrypt_mode)
    return split_decoded_block_container(decoded, region)


def decode_vdb_entry_to_extents(
    reader: ImageSetReader,
    entry: VdbEntry,
    region: VolumeRegion,
    *,
    compress_mode: int | None = None,
    encrypt_mode: int | None = None,
) -> list[LogicalBlockExtent]:
    container = decode_vdb_entry_to_container(
        reader,
        entry,
        region,
        compress_mode=compress_mode,
        encrypt_mode=encrypt_mode,
    )
    return iter_logical_block_extents(container)

