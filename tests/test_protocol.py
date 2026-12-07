import datetime as dt

from gshock_sync.protocol import (
    encode_current_time,
    encode_local_time_info,
    parse_request,
    patch_ble_setting,
)

JST = dt.timezone(dt.timedelta(hours=9))


def test_encode_current_time():
    t = dt.datetime(2026, 12, 6, 15, 30, 45, 500_000)  # 日曜日
    assert encode_current_time(t) == bytes(
        [0xEA, 0x07, 12, 6, 15, 30, 45, 7, 128, 1]
    )


def test_encode_current_time_monday():
    t = dt.datetime(2026, 12, 7, 0, 0, 0)
    data = encode_current_time(t)
    assert data[7] == 1
    assert data[8] == 0


def test_local_time_info_jst():
    t = dt.datetime(2026, 12, 6, 12, 0, tzinfo=JST)
    assert encode_local_time_info(t) == bytes([0x24, 0x00])


def test_local_time_info_negative_offset():
    t = dt.datetime(2026, 1, 1, tzinfo=dt.timezone(dt.timedelta(hours=-5)))
    assert encode_local_time_info(t) == bytes([(-20) & 0xFF, 0])


def test_patch_ble_setting():
    src = bytes(range(12))
    out = patch_ble_setting(src)
    assert out[:5] == src[:5]
    assert out[5:10] == bytes([0x2C, 0x01, 0x02, 0x00, 0x00])
    assert out[10:] == src[10:]


def test_parse_request():
    req = parse_request(bytes([2, 0, 1]))
    assert req is not None and req.service_id == 2 and req.value == 1
    assert parse_request(b"\x02\x00") is None
