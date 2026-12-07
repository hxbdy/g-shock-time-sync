"""時刻データのエンコードと notification の解析 (BLE 非依存の純粋関数)."""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass

from . import constants as C


def encode_current_time(dt: _dt.datetime, adjust_reason: int = 1) -> bytes:
    """Current Time (0x2A2B) の 10 バイト値を作る.

    year(uint16 LE), month, day, hour, minute, second,
    day_of_week(1=月..7=日), fractions256, adjust_reason
    """
    fractions256 = int(dt.microsecond / 1_000_000 * 256) & 0xFF
    return bytes(
        [
            dt.year & 0xFF,
            (dt.year >> 8) & 0xFF,
            dt.month,
            dt.day,
            dt.hour,
            dt.minute,
            dt.second,
            dt.isoweekday(),
            fractions256,
            adjust_reason & 0xFF,
        ]
    )


def encode_local_time_info(dt: _dt.datetime) -> bytes:
    """Local Time Information (0x2A0F) の 2 バイト値を作る.

    [UTC オフセット (15 分単位, int8), DST オフセット (15 分単位, uint8)]
    dt はタイムゾーン付き (aware) であること.
    """
    if dt.tzinfo is None:
        dt = dt.astimezone()
    utcoff = dt.utcoffset() or _dt.timedelta(0)
    dst = dt.dst() or _dt.timedelta(0)
    std = utcoff - dst
    tz_quarters = int(std.total_seconds() // 900)
    dst_quarters = int(dst.total_seconds() // 900)
    return bytes([tz_quarters & 0xFF, dst_quarters & 0xFF])


def patch_ble_setting(data: bytes) -> bytes:
    """26eb000f の値に接続間隔・slave latency を書き込む (Gadgetbridge InitOperation 相当)."""
    if len(data) < 10:
        raise ValueError(f"BLE setting is too short: {data.hex()}")
    buf = bytearray(data)
    buf[5:7] = C.BLE_SETTING_CONN_INTERVAL.to_bytes(2, "little")
    buf[7:9] = C.BLE_SETTING_SLAVE_LATENCY.to_bytes(2, "little")
    buf[9] = 0
    return bytes(buf)


@dataclass(frozen=True)
class WatchRequest:
    service_id: int
    value: int
    raw: bytes


def parse_request(data: bytes) -> WatchRequest | None:
    """腕時計からの notification `[serviceId, ?, value, ...]` を解析する."""
    if len(data) < 3:
        return None
    return WatchRequest(service_id=data[0], value=data[2], raw=bytes(data))
