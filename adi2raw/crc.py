from __future__ import annotations

try:
    import google_crc32c
except ImportError:  # pragma: no cover - depends on optional native package
    google_crc32c = None


def _make_crc32c_table() -> tuple[int, ...]:
    poly = 0x82F63B78
    table: list[int] = []
    for value in range(256):
        crc = value
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ poly
            else:
                crc >>= 1
        table.append(crc & 0xFFFFFFFF)
    return tuple(table)


_CRC32C_TABLE = _make_crc32c_table()


def br_crc32(data: bytes) -> int:
    """AOMEI Encrypt.dll!BRCrc32: CRC32C with zero seed and final inversion."""
    if google_crc32c is not None:
        if isinstance(data, bytearray):
            data = bytes(data)
        return google_crc32c.extend(0xFFFFFFFF, data)
    crc = 0
    for byte in data:
        crc = ((crc >> 8) ^ _CRC32C_TABLE[(crc ^ byte) & 0xFF]) & 0xFFFFFFFF
    return (~crc) & 0xFFFFFFFF

