"""bleak を使って腕時計に接続し、時刻を書き込む."""

from __future__ import annotations

import asyncio
import datetime as _dt
import logging
from dataclasses import dataclass

from bleak import BleakClient, BleakScanner
from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData

from . import constants as C
from .protocol import (
    encode_current_time,
    encode_local_time_info,
    parse_request,
    patch_ble_setting,
)

log = logging.getLogger(__name__)


class GShockError(Exception):
    pass


@dataclass
class SyncOptions:
    scan_timeout: float = 60.0
    # 要求に応えて時刻を書いた後、完了通知 (serviceId=0) を待つ時間 [秒]
    linger: float = 10.0
    # 接続後、腕時計の要求を待つ上限 [秒]。実機では接続から約 20 秒後に要求が届く
    session_timeout: float = 60.0


def _is_watch(device: BLEDevice, adv: AdvertisementData) -> bool:
    name = adv.local_name or device.name or ""
    return name.startswith(C.DEVICE_NAME_PREFIX)


async def find_watch(timeout: float) -> BLEDevice:
    log.info("腕時計を探しています... (時刻表示中に B ボタンを約 2 秒長押ししてください)")
    device = await BleakScanner.find_device_by_filter(_is_watch, timeout=timeout)
    if device is None:
        raise GShockError(
            "腕時計が見つかりませんでした。時刻表示中に B ボタンを約 2 秒長押しして、"
            "Bluetooth アイコンが点滅している間に実行してください。"
        )
    log.info("見つかりました: %s [%s]", device.name, device.address)
    return device


def _find_char(client: BleakClient, service_uuid: str, char_uuid: str) -> BleakGATTCharacteristic | None:
    # 0x2A2B などは複数のサービスにありうるので、サービスを指定して探す
    service = client.services.get_service(service_uuid)
    return service.get_characteristic(char_uuid) if service is not None else None


class TimeSyncSession:
    """接続済みの BleakClient 上で時刻合わせシーケンスを実行する."""

    def __init__(self, client: BleakClient, opts: SyncOptions):
        self.client = client
        self.opts = opts
        self.queue: asyncio.Queue[tuple[str, bytes]] = asyncio.Queue()
        self.time_written: _dt.datetime | None = None
        self.init_done = False
        self.time_requested = False  # 腕時計から時刻を要求されたか
        self.time_written_at: float | None = None  # loop.time() 基準

    # --- 書き込み ---
    async def _write(self, service_uuid: str, char_uuid: str, data: bytes, label: str) -> None:
        ch = _find_char(self.client, service_uuid, char_uuid)
        if ch is None:
            raise GShockError(f"{label} ({char_uuid}) が腕時計に見つかりません")
        response = "write" in ch.properties
        log.debug("write %s: %s (response=%s)", label, data.hex(" "), response)
        await self.client.write_gatt_char(ch, data, response=response)

    async def write_features(self) -> None:
        await self._write(
            C.CASIO_VIRTUAL_SERVER_SERVICE,
            C.CASIO_VIRTUAL_SERVER_FEATURES,
            C.VIRTUAL_SERVER_FEATURES_VALUE,
            "virtual server features",
        )

    async def write_local_time_info(self) -> None:
        now = _dt.datetime.now().astimezone()
        await self._write(
            C.CASIO_CURRENT_TIME_SERVICE,
            C.LOCAL_TIME_INFORMATION,
            encode_local_time_info(now),
            "local time info",
        )

    async def write_current_time(self) -> None:
        now = _dt.datetime.now()
        await self._write(
            C.CASIO_CURRENT_TIME_SERVICE,
            C.CURRENT_TIME,
            encode_current_time(now),
            "current time",
        )
        self.time_written = now
        self.time_written_at = asyncio.get_running_loop().time()

    # --- 初期化 ---
    async def initialize(self) -> None:
        # 接続パラメータ設定 (失敗しても続行)
        ch = self.client.services.get_characteristic(C.CASIO_SETTING_FOR_BLE)
        if ch is not None:
            try:
                data = bytes(await self.client.read_gatt_char(ch))
                log.debug("BLE setting: %s", data.hex(" "))
                patched = patch_ble_setting(data)
                if patched != data:
                    await self.client.write_gatt_char(ch, patched, response=True)
            except Exception as e:  # noqa: BLE001
                log.debug("BLE setting の更新をスキップ: %s", e)

        # Link Loss アラートを無効化 (失敗しても続行)
        ch = _find_char(self.client, C.LINK_LOSS_SERVICE, C.ALERT_LEVEL)
        if ch is not None:
            try:
                await self.client.write_gatt_char(ch, b"\x00", response=True)
            except Exception as e:  # noqa: BLE001
                log.debug("Alert Level の書き込みをスキップ: %s", e)

        # 腕時計からの要求を購読する (どちらも notify)
        subscribed = 0
        for uuid in (C.CASIO_A_NOT_COM_SET_NOT, C.CASIO_A_NOT_W_REQ_NOT):
            ch = self.client.services.get_characteristic(uuid)
            if ch is None:
                log.warning("%s が見つかりません", uuid)
                continue
            log.debug("subscribe %s (%s)", uuid[4:8], ",".join(ch.properties))
            await self.client.start_notify(ch, self._make_handler(uuid))
            subscribed += 1
        log.debug("%d 個の characteristic を購読しました", subscribed)

    def _make_handler(self, uuid: str):
        def handler(_ch: BleakGATTCharacteristic, data: bytearray) -> None:
            self.queue.put_nowait((uuid, bytes(data)))

        return handler

    async def _handle(self, uuid: str, data: bytes) -> None:
        log.info("腕時計から [%s]: %s", uuid[4:8], data.hex(" "))
        req = parse_request(data)
        if req is None:
            return
        if req.service_id == C.SERVICE_ID_VIRTUAL_SERVER:
            await self.write_features()
        elif req.service_id == C.SERVICE_ID_CURRENT_TIME and uuid == C.CASIO_A_NOT_W_REQ_NOT:
            if req.value == C.REQ_CURRENT_TIME:
                self.time_requested = True
                await self.write_current_time()
            elif req.value == C.REQ_LOCAL_TIME_INFO:
                await self.write_local_time_info()
        elif req.service_id == C.SERVICE_ID_INIT:
            if req.value == 1:
                self.init_done = True
                log.info("腕時計の初期化完了")
            else:
                log.warning("腕時計が初期化失敗を通知しました: %s", data.hex(" "))

    # --- メイン ---
    async def run(self) -> _dt.datetime:
        await self.initialize()
        log.info("腕時計からの時刻要求を待っています (20 秒ほどかかります)...")
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.opts.session_timeout

        while True:
            now = loop.time()
            if now >= deadline:
                break
            if self.init_done:
                break
            if self.time_requested and now - self.time_written_at >= self.opts.linger:
                # 要求に応えて時刻を書いたが、完了通知が来ない場合
                break
            try:
                uuid, data = await asyncio.wait_for(self.queue.get(), timeout=0.2)
            except asyncio.TimeoutError:
                continue
            await self._handle(uuid, data)

        if not self.time_requested:
            raise GShockError(
                "腕時計から時刻の要求が来ませんでした。時刻が変わっていない場合は、"
                "もう一度実行してください。"
            )
        return self.time_written


async def _ask_passkey() -> str:
    loop = asyncio.get_running_loop()
    while True:
        pin = await loop.run_in_executor(
            None, input, "腕時計に表示された 6 桁のパスキーを入力してください (30 秒以内): "
        )
        pin = pin.strip()
        if len(pin) == 6 and pin.isdigit():
            return pin
        print("6 桁の数字を入力してください")


async def _ensure_paired(device: BLEDevice) -> bool:
    """必要ならペアリングする。新しくペアリングしたら True を返す."""
    from . import winpair

    try:
        if await winpair.is_paired(device.address):
            log.debug("ペアリング済み")
            return False
        log.info("ペアリングを開始します。腕時計にパスキーが表示されるまで待ってください")
        if await winpair.pair(device.address, _ask_passkey):
            log.info("ペアリングしました")
            return True
        log.debug("ペアリング済み")
        return False
    except winpair.PairingError as e:
        raise GShockError(
            f"{e}\n"
            "  - パスキーの入力ミスや、30 秒以内に入力しなかった場合も失敗します。"
            "もう一度実行してください。\n"
            "  - 腕時計が以前のスマホとペアリングされたままの場合は、腕時計側の情報を消してください:\n"
            "    時刻表示で C を 5 回押す → 「GB-6900A*」が流れたら B を約 2 秒長押し"
            " → 「NOT YET PAIRED!」と流れれば消去完了"
        ) from e


def _is_auth_error(e: Exception) -> bool:
    msg = str(e)
    return "Authentication" in msg or "Encryption" in msg


async def _connect(device: BLEDevice) -> BleakClient:
    # 腕時計は暗号化された接続でないと購読を拒否するため、先にペアリングする
    newly_paired = await _ensure_paired(device)
    client = BleakClient(device, timeout=20.0)
    try:
        await client.connect()
    except Exception as e:
        if newly_paired:
            raise GShockError(
                "ペアリングはできましたが、その後の接続に失敗しました。"
                "もう一度コマンドを実行し、B ボタンを約 2 秒長押ししてください。"
            ) from e
        raise
    log.info("接続しました")
    return client


async def sync_time(opts: SyncOptions) -> _dt.datetime:
    device = await find_watch(opts.scan_timeout)
    client = await _connect(device)
    try:
        session = TimeSyncSession(client, opts)
        return await session.run()
    except Exception as e:
        if _is_auth_error(e) or "Not connected" in str(e):
            raise GShockError(
                "腕時計との通信が拒否されたか、切断されました。もう一度コマンドを実行し、"
                "B ボタンを約 2 秒長押ししてください。続けて失敗する場合は "
                "`python -m gshock_sync unpair` で PC 側のペアリングを消し、腕時計側の"
                f"ペアリング情報も消してからやり直してください。\n  (詳細: {type(e).__name__}: {e})"
            ) from e
        raise
    finally:
        await client.disconnect()


async def unpair(opts: SyncOptions) -> bool:
    """PC 側のペアリング情報を削除する."""
    from . import winpair

    device = await find_watch(opts.scan_timeout)
    return await winpair.unpair(device.address)
