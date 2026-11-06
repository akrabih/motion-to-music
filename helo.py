"""Receive the existing T-Watch firmware's BLE motion packets."""

import argparse
import asyncio
from dataclasses import dataclass
import math
import struct
import sys
import time
from typing import Callable, Optional

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError


SERVICE_UUID = "12345678-1234-5678-1234-56789abcdef0"
IMU_UUID = "12345678-1234-5678-1234-56789abcdef1"
TIME_UUID = "12345678-1234-5678-1234-56789abcdef2"
PACKET = struct.Struct("<6fQ4B")


@dataclass(frozen=True)
class MotionPacket:
    ax: float
    ay: float
    az: float
    gx: float
    gy: float
    gz: float
    timestamp_ms: int
    version: int
    role: int
    buttons: int
    battery: int


def decode_packet(data: bytes) -> MotionPacket:
    if len(data) != PACKET.size:
        raise ValueError("expected 36 bytes, received {}".format(len(data)))
    packet = MotionPacket(*PACKET.unpack(data))
    if packet.version != 2:
        raise ValueError("unsupported packet version {}".format(packet.version))
    if packet.role not in (0, 1):
        raise ValueError("invalid role {}".format(packet.role))
    if not all(math.isfinite(v) for v in (
        packet.ax, packet.ay, packet.az, packet.gx, packet.gy, packet.gz
    )):
        raise ValueError("non-finite motion value")
    if packet.battery > 100 and packet.battery != 255:
        raise ValueError("invalid battery value {}".format(packet.battery))
    return packet


async def receive(name: str, scan_timeout: float, duration: Optional[float],
                  packet_callback: Optional[Callable[[MotionPacket], None]] = None,
                  status_callback: Optional[Callable[[str], None]] = None,
                  display: bool = True, device=None) -> None:
    def status(message):
        if status_callback is not None:
            status_callback(message)
        if display:
            print(message, flush=True)

    found = {}
    if device is None:
        status("Scanning for {} for up to {:g}s...".format(name, scan_timeout))
        # The firmware advertises only a name, so do not filter by service UUID.
        found = await BleakScanner.discover(timeout=scan_timeout, return_adv=True)
    matches = [candidate for candidate, adv in found.values()
               if (adv.local_name or candidate.name) == name] if device is None else [device]
    if not matches:
        nearby = sorted({adv.local_name or device.name for device, adv in found.values()
                         if (adv.local_name or device.name or "").startswith("M5StickC-IMU")})
        detail = " Nearby watches: {}.".format(", ".join(nearby)) if nearby else ""
        raise RuntimeError("Watch not found. Keep it nearby, powered on, and showing "
                           "BLE: ADVERTISING." + detail)
    if len(matches) != 1:
        raise RuntimeError("Multiple watches share this name. Turn off the others and retry.")

    disconnected = asyncio.Event()
    latest = None
    count = 0
    bad_count = 0
    edges = 0

    def on_packet(_characteristic, data):
        nonlocal latest, count, bad_count, edges
        try:
            latest = decode_packet(data)
        except ValueError as error:
            bad_count += 1
            if bad_count == 1:
                print("Unexpected packet: {} (further errors counted).".format(error),
                      file=sys.stderr, flush=True)
            return
        count += 1
        edges |= latest.buttons & 0x18
        if packet_callback is not None:
            packet_callback(latest)

    status("Connecting...")
    async with BleakClient(matches[0], disconnected_callback=lambda _: disconnected.set(),
                           timeout=20.0) as client:
        service = client.services.get_service(SERVICE_UUID)
        if service is None:
            raise RuntimeError("Connected device does not expose the expected motion service.")
        imu = service.get_characteristic(IMU_UUID)
        clock = service.get_characteristic(TIME_UUID)
        if imu is None or "notify" not in imu.properties:
            raise RuntimeError("Motion notification characteristic is missing or unsupported.")
        if clock is None or "write" not in clock.properties:
            raise RuntimeError("Clock characteristic does not support writes with response.")
        await client.start_notify(imu, on_packet)
        await client.write_gatt_char(clock, struct.pack("<Q", time.time_ns() // 1_000_000),
                                     response=True)
        status("Connected; clock sync sent. Check watch for CONNECTED / SYNCED.\n"
               "Move or tilt the watch; tap A or B. Ctrl+C stops. Gyro is expected to be zero.")
        started = previous_time = last_packet_time = time.monotonic()
        previous_count = 0
        while True:
            try:
                await asyncio.wait_for(disconnected.wait(), timeout=0.25)
            except asyncio.TimeoutError:
                pass
            if disconnected.is_set():
                raise RuntimeError("Watch disconnected. Check its power and range, then rerun.")
            now = time.monotonic()
            rate = (count - previous_count) / (now - previous_time)
            if count != previous_count:
                last_packet_time = now
            previous_count, previous_time = count, now
            if now - last_packet_time >= 5:
                raise RuntimeError("No valid motion packets for 5 seconds. Check watch firmware "
                                   "and any unexpected-packet messages above.")
            if latest is not None and display:
                battery = "unknown" if latest.battery in (0, 255) else "{}%".format(latest.battery)
                held = "+".join(label for bit, label in ((1, "A"), (2, "B"))
                                if latest.buttons & bit) or "-"
                pressed = "+".join(label for bit, label in ((8, "A"), (16, "B"))
                                   if edges & bit) or "-"
                print("acc(g)=({:+.3f}, {:+.3f}, {:+.3f}) gyro=({:.2f}, {:.2f}, {:.2f}) "
                      "role={} battery={} held={} pressed={} rate={:.1f}Hz bad={} t_ms={}".format(
                          latest.ax, latest.ay, latest.az, latest.gx, latest.gy, latest.gz,
                          "L" if latest.role == 0 else "R", battery, held, pressed, rate,
                          bad_count, latest.timestamp_ms), flush=True)
                edges = 0
            if duration is not None and now - started >= duration:
                break
        await client.stop_notify(imu)
    status("Disconnected cleanly. The watch should return to ADVERTISING.")


def positive_seconds(value: str) -> float:
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("must be a positive number of seconds")
    return seconds


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", default="M5StickC-IMU-01-L", help="exact advertised watch name")
    parser.add_argument("--scan-timeout", type=positive_seconds, default=10.0)
    parser.add_argument("--duration", type=positive_seconds,
                        help="stop after this many streaming seconds (default: until Ctrl+C)")
    args = parser.parse_args()
    try:
        asyncio.run(receive(args.name, args.scan_timeout, args.duration))
    except KeyboardInterrupt:
        print("\nStopped. The watch should return to ADVERTISING.")
        return 0
    except (BleakError, RuntimeError, OSError, asyncio.TimeoutError) as error:
        print("Connection failed: {}".format(str(error) or type(error).__name__), file=sys.stderr)
        print("If Bluetooth access was denied, enable it for the app running Python in "
              "System Settings > Privacy & Security > Bluetooth, then retry.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
