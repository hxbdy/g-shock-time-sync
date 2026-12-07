"""Windows (WinRT) で腕時計とペアリング / ペアリング解除する.

GB-6900AA 系は「パスキー入力」方式でペアリングする:
腕時計に 6 桁のパスキーが表示され、それを 30 秒以内に PC 側で入力する。
bleak の pair() は Just Works (確認のみ) にしか対応していないため、ここで直接扱う。
"""

from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable

from winrt.windows.devices.bluetooth import BluetoothLEDevice
from winrt.windows.devices.enumeration import (
    DevicePairingKinds,
    DevicePairingProtectionLevel,
    DevicePairingResultStatus,
    DeviceUnpairingResultStatus,
)

log = logging.getLogger(__name__)

PinProvider = Callable[[], Awaitable[str]]


class PairingError(Exception):
    pass


def _address_to_int(address: str) -> int:
    return int(address.replace(":", "").replace("-", ""), 16)


async def _open(address: str) -> BluetoothLEDevice:
    dev = await BluetoothLEDevice.from_bluetooth_address_async(_address_to_int(address))
    if dev is None:
        raise PairingError(f"{address} を開けませんでした")
    return dev


async def is_paired(address: str) -> bool:
    dev = await _open(address)
    try:
        return dev.device_information.pairing.is_paired
    finally:
        dev.close()


async def _await(op):
    return await op


async def pair(address: str, pin_provider: PinProvider) -> bool:
    """ペアリングする。新しくペアリングしたら True、ペアリング済みなら False を返す.

    パスキーを求められたら pin_provider() を呼んで入力してもらう。
    """
    loop = asyncio.get_running_loop()
    dev = await _open(address)
    try:
        pairing = dev.device_information.pairing
        if pairing.is_paired:
            return False
        if not pairing.can_pair:
            raise PairingError("この腕時計は今ペアリングを受け付けていません")

        custom = pairing.custom
        pin_requests: asyncio.Queue = asyncio.Queue()

        def on_request(_sender, args) -> None:
            # WinRT のスレッドから呼ばれる
            kind = args.pairing_kind
            log.debug("pairing requested: kind=%s pin=%s", kind, args.pin)
            if kind == DevicePairingKinds.PROVIDE_PIN:
                deferral = args.get_deferral()
                loop.call_soon_threadsafe(pin_requests.put_nowait, (args, deferral))
            else:
                args.accept()

        token = custom.add_pairing_requested(on_request)
        try:
            kinds = (
                DevicePairingKinds.CONFIRM_ONLY
                | DevicePairingKinds.PROVIDE_PIN
                | DevicePairingKinds.CONFIRM_PIN_MATCH
                | DevicePairingKinds.DISPLAY_PIN
            )
            op = asyncio.ensure_future(
                _await(
                    custom.pair_with_protection_level_async(
                        kinds, DevicePairingProtectionLevel.DEFAULT
                    )
                )
            )
            while not op.done():
                getter = asyncio.ensure_future(pin_requests.get())
                done, _ = await asyncio.wait({op, getter}, return_when=asyncio.FIRST_COMPLETED)
                if getter not in done:
                    getter.cancel()
                    continue
                args, deferral = getter.result()
                try:
                    pin = await pin_provider()
                    args.accept(pin)
                finally:
                    deferral.complete()
            result = op.result()
        finally:
            custom.remove_pairing_requested(token)

        status = result.status
        log.debug("pairing result: %s", status.name)
        if status == DevicePairingResultStatus.ALREADY_PAIRED:
            return False
        if status != DevicePairingResultStatus.PAIRED:
            raise PairingError(f"ペアリングに失敗しました ({status.name})")
        return True
    finally:
        dev.close()


async def unpair(address: str) -> bool:
    """ペアリングを解除する。解除したら True、もともと未ペアリングなら False."""
    dev = await _open(address)
    try:
        pairing = dev.device_information.pairing
        if not pairing.is_paired:
            return False
        result = await pairing.unpair_async()
        if result.status not in (
            DeviceUnpairingResultStatus.UNPAIRED,
            DeviceUnpairingResultStatus.ALREADY_UNPAIRED,
        ):
            raise PairingError(f"ペアリング解除に失敗しました ({result.status.name})")
        return True
    finally:
        dev.close()
