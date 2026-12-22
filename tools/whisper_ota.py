#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["bleak>=3.1"]
# ///
"""Whisper BL application updates over Nordic Legacy DFU.

Run with uv, which installs the dependencies: uv run whisper_ota.py scan
Or with Python 3.11+ after pip install bleak: python3 whisper_ota.py scan
"""

import argparse
import asyncio
import binascii
import json
import struct
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

from bleak import BleakClient, BleakError, BleakScanner

# Keep discovering devices running Whisper BL 1.2 and earlier.
DFU_NAMES = {"WTL1_DFU", "4631_DFU", "T114_DFU", "GAT562_DFU", "WHISPER_DFU"}
SERVICE = "00001530-1212-efde-1523-785feabcd123"
CONTROL = "00001531-1212-efde-1523-785feabcd123"
PACKET = "00001532-1212-efde-1523-785feabcd123"
# Model -> (SoftDevice, FWID, application start). Reserve the last 40 KiB before BL.
BOARDS = {
    "GAT562": ("6.1.1", 0x00B6, 0x26000),
    "RAK4631": ("6.1.1", 0x00B6, 0x26000),
    "Heltec T114": ("6.1.1", 0x00B6, 0x26000),
    "Wio Tracker L1 Pro": ("7.3.0", 0x0123, 0x27000),
}
APP_END = 0xF4000 - 10 * 4096
START, INIT, RECEIVE, VALIDATE, ACTIVATE, SET_PRN = 1, 2, 3, 4, 5, 8
STATUS = {
    2: "invalid state",
    3: "unsupported",
    4: "invalid size",
    5: "CRC error",
    6: "operation failed",
}


class DfuError(Exception):
    """A package or protocol error that should not trigger another erase."""


@dataclass(frozen=True)
class Application:
    data: bytes
    init: bytes
    softdevices: tuple[int, ...]


def load_package(path):
    # START erases the installed application *before* the device checks INIT.
    with zipfile.ZipFile(path) as z:

        def read(name, limit):
            if not isinstance(name, str) or z.namelist().count(name) != 1:
                raise DfuError(f"Missing or ambiguous ZIP entry: {name!r}")
            if not 0 < z.getinfo(name).file_size <= limit:
                raise DfuError(f"Invalid size for {name}")
            return z.read(name)

        try:
            manifest = json.loads(read("manifest.json", 65536))["manifest"]
            if "application" not in manifest or set(manifest) - {
                "application",
                "dfu_version",
            }:
                raise DfuError(
                    "Use an application-only Legacy DFU ZIP, not a bootloader or SoftDevice release"
                )
            app = manifest["application"]
            data = read(app["bin_file"], APP_END - 0x26000)
            init = read(app["dat_file"], 128)
            crc = app.get("init_packet_data", {}).get("firmware_crc16")
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise DfuError("Invalid Legacy DFU ZIP manifest") from exc

    if len(data) % 4 or len(init) < 14:
        raise DfuError(
            "Expected a word-aligned application and a Legacy DFU init packet"
        )
    device_type, _, _, count = struct.unpack_from("<HHIH", init)
    if device_type != 0x52 or not count or len(init) != 12 + 2 * count:
        raise DfuError(
            "Expected an Adafruit type 0x0052 Legacy DFU init packet with CRC16"
        )
    expected = int.from_bytes(init[-2:], "little")
    if binascii.crc_hqx(data, 0xFFFF) != expected or crc not in (None, expected):
        raise DfuError("Application CRC16 mismatch")
    return Application(data, init, struct.unpack_from(f"<{count}H", init, 10))


async def discover(address=None):
    found = await BleakScanner.discover(timeout=5, return_adv=True)
    return [
        (dev, name, adv.rssi)
        for dev, adv in found.values()
        if (name := adv.local_name or dev.name) in DFU_NAMES
        and (not address or dev.address.lower() == address.lower())
    ]


async def inspect_device(client, requested):
    service = client.services.get_service(SERVICE)
    if (
        not service
        or not service.get_characteristic(CONTROL)
        or not service.get_characteristic(PACKET)
    ):
        raise DfuError("Nordic Legacy DFU service or characteristics missing")
    model = (await client.read_gatt_char("2a24")).decode().strip("\0 ")
    version = (await client.read_gatt_char("2a26")).decode().strip("\0 ")
    if model not in BOARDS or not version.lower().endswith(" s140 " + BOARDS[model][0]):
        raise DfuError(f"Unsupported target: {model}, {version}")
    # BlueZ client.mtu_size can report 23 even when larger writes are available.
    packet = service.get_characteristic(PACKET)
    for _ in range(10):
        if packet.max_write_without_response_size > 20 or requested == 20:
            break
        await asyncio.sleep(0.1)
    size = min(requested, 244, packet.max_write_without_response_size) // 4 * 4
    if size < 20:
        raise DfuError("BLE write limit below 20 bytes")
    print(f"{model} | {version} | payload {size} B (requested up to {requested} B)")
    return model, size


async def transfer(client, notifications, image, size, prn):
    async def write(uuid, data):
        async with asyncio.timeout(15):
            await client.write_gatt_char(uuid, data, response=uuid == CONTROL)

    async def expect(op, offset=None):
        async with asyncio.timeout(90 if op == START else 30):
            msg = await notifications.get()
        if msg is None:
            raise ConnectionError("BLE disconnected")
        if len(msg) == 3 and msg[0] == 0x10 and msg[2] != 1:
            raise DfuError(f"DFU opcode {msg[1]}: {STATUS.get(msg[2], msg[2])}")
        expected = (
            bytes([0x10, op, 1]) if offset is None else struct.pack("<BI", 0x11, offset)
        )
        if msg != expected:
            raise DfuError(
                f"Unexpected DFU notification {msg.hex()}, expected {expected.hex()}"
            )

    await client.start_notify(
        CONTROL, lambda _, data: notifications.put_nowait(bytes(data))
    )
    total = len(image.data)
    print(f"Preparing {total} bytes, PRN {prn}. Keep power on.")
    await write(CONTROL, bytes([START, 4]))  # Application only.
    await write(PACKET, struct.pack("<III", 0, 0, total))
    await expect(START)
    await write(CONTROL, bytes([INIT, 0]))
    for i in range(0, len(image.init), size):
        await write(PACKET, image.init[i : i + size])
    await write(CONTROL, bytes([INIT, 1]))
    await expect(INIT)
    await write(CONTROL, struct.pack("<BH", SET_PRN, prn))
    await write(CONTROL, bytes([RECEIVE]))
    start = last = time.monotonic()
    previous_width = 0
    for n, pos in enumerate(range(0, total, size), 1):
        chunk = image.data[pos : pos + size]
        await write(PACKET, chunk)
        sent = pos + len(chunk)
        # Whisper BL sends completion instead of a PRN on the last packet.
        if sent == total:
            await expect(RECEIVE)
        elif prn and n % prn == 0:
            await expect(RECEIVE, sent)
        elif not notifications.empty():
            error = notifications.get_nowait()
            if error is None:
                raise ConnectionError("BLE disconnected")
            raise DfuError(f"Unexpected notification at byte {sent}: {error.hex()}")
        now = time.monotonic()
        if now - last >= 0.25 or sent == total:
            elapsed = now - start
            rate = sent / max(elapsed, 0.001)
            line = (
                f"Uploading {sent / total:6.1%}  {rate / 1000:6.1f} kB/s"
                f"  Elapsed {elapsed:.1f}s"
            )
            if sent < total:
                line += f"  Est. total {total / rate:.1f}s"
            # Clear any leftover estimate when overwriting the progress line.
            print(
                "\r" + line.ljust(previous_width),
                end="\n" if sent == total else "",
                flush=True,
            )
            previous_width = len(line)
            last = now
    await write(CONTROL, bytes([VALIDATE]))
    await expect(VALIDATE)


async def run(args):
    image = load_package(args.file) if args.command == "update" else None
    devices = await discover(args.device)
    if not devices:
        raise DfuError(
            "No matching device found. Select BLE DFU on the device and retry."
        )
    if args.command == "scan" or len(devices) > 1:
        for dev, name, rssi in devices:
            print(f"{dev.address}  {name}  {rssi} dBm")
        if args.command == "scan":
            return
        raise DfuError("Multiple devices. Specify --device ADDRESS from scan.")

    device, name, _ = devices[0]
    address = device.address
    print(f"{name}  {address}")
    confirmed_model = None
    activating = False
    for attempt in range(args.retries + 1):
        notifications = asyncio.Queue()
        try:
            if attempt:
                matches = await discover(address)
                if not matches:
                    raise ConnectionError(f"{address} did not return to DFU")
                device = matches[0][0]
            async with BleakClient(
                device,
                disconnected_callback=lambda _, q=notifications: q.put_nowait(None),
            ) as client:
                model, size = await inspect_device(client, args.packet_size)
                if not image:
                    return
                _, fwid, base = BOARDS[model]
                if len(image.data) > APP_END - base or not {fwid, 0xFFFE}.intersection(
                    image.softdevices
                ):
                    raise DfuError(
                        f"Application size or SoftDevice requirement incompatible with {model}"
                    )
                if not args.yes and confirmed_model != model:
                    answer = input(
                        f"Erase the app on {model} and install {args.file.name}? [y/N] "
                    )
                    if answer.lower() not in ("yes", "y"):
                        raise DfuError("Cancelled before erase")
                    confirmed_model = model
                await transfer(client, notifications, image, size, args.prn)
                # A disconnect during reset may mean the app is already running. Never erase it again.
                activating = True
                print("Validated. Requesting activation and reset...")
                async with asyncio.timeout(15):
                    await client.write_gatt_char(
                        CONTROL, bytes([ACTIVATE]), response=True
                    )
            print("Activation requested. Verify that the application starts.")
            return
        except (BleakError, OSError) as exc:
            if activating:
                raise DfuError(
                    "Image validated, activation unconfirmed. Check the device before retrying."
                ) from exc
            if attempt == args.retries:
                raise
            print(
                f"\n{exc or 'BLE timeout'}. Reconnecting to {address} and restarting from byte zero..."
            )
            await asyncio.sleep(2)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("scan", help="list Whisper BL devices in BLE DFU mode")
    info = sub.add_parser("info", help="show board, firmware and BLE payload limit")
    update = sub.add_parser("update", help="install an application-only Legacy DFU ZIP")
    for cmd in (info, update):
        cmd.add_argument("--device", help="address or macOS UUID from scan")
    update.add_argument("file", type=Path)
    update.add_argument(
        "--packet-size",
        type=int,
        default=244,
        help="payload cap in bytes (default 244)",
    )
    update.add_argument(
        "--prn",
        type=int,
        default=8,
        help="receipt interval in packets (default 8, range 0..65535; 0 disables receipts)",
    )
    update.add_argument(
        "--retries",
        type=int,
        default=1,
        help="full retries after link loss (default 1)",
    )
    update.add_argument(
        "-y", "--yes", action="store_true", help="skip erase confirmation"
    )
    parser.set_defaults(device=None, packet_size=244, retries=0)
    args = parser.parse_args()
    if args.command == "update":
        if not 20 <= args.packet_size <= 244 or args.packet_size % 4:
            parser.error("--packet-size must be a multiple of 4 between 20 and 244")
        if not 0 <= args.prn <= 65535 or args.retries < 0:
            parser.error("--prn must be 0..65535 and --retries must be nonnegative")
    try:
        asyncio.run(run(args))
    except (
        DfuError,
        BleakError,
        OSError,
        EOFError,
        ValueError,
        zipfile.BadZipFile,
        RuntimeError,
    ) as exc:
        parser.exit(1, f"\nError: {exc or 'BLE timeout'}\n")
    except KeyboardInterrupt:
        parser.exit(130, "\nInterrupted. Re-enter BLE DFU to restart the upload.\n")


if __name__ == "__main__":
    main()
