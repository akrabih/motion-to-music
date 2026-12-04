import struct
import unittest
import contextlib
import io
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from motion_music.imu import IMU_UUID, SERVICE_UUID, TIME_UUID, decode_packet, receive


class PacketTests(unittest.TestCase):
    def packet(self, **changes):
        values = dict(ax=0.25, ay=-0.5, az=1.0, gx=0.0, gy=0.0, gz=0.0,
                      timestamp=1793200000123, version=2, role=0, buttons=0x19, battery=75)
        values.update(changes)
        return struct.pack("<6fQ4B", *values.values())

    def test_firmware_wire_format(self):
        packet = decode_packet(self.packet())
        self.assertEqual((packet.ax, packet.ay, packet.az), (0.25, -0.5, 1.0))
        self.assertEqual((packet.gx, packet.gy, packet.gz), (0, 0, 0))
        self.assertEqual(packet.timestamp_ms, 1793200000123)
        self.assertEqual((packet.role, packet.buttons, packet.battery), (0, 0x19, 75))

    def test_unknown_battery_and_right_role(self):
        for battery in (0, 255):
            packet = decode_packet(self.packet(role=1, battery=battery))
            self.assertEqual((packet.role, packet.battery), (1, battery))

    def test_rejects_bad_length(self):
        for size in (0, 20, 32, 35, 37):
            with self.subTest(size=size), self.assertRaises(ValueError):
                decode_packet(bytes(size))

    def test_rejects_invalid_payloads(self):
        for change in (dict(version=1), dict(role=2), dict(ax=float("nan")),
                       dict(az=float("inf")), dict(battery=101)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                decode_packet(self.packet(**change))


class ConnectionTests(unittest.IsolatedAsyncioTestCase):
    def discovery(self):
        device = SimpleNamespace(name="M5StickC-IMU-01-L")
        advertisement = SimpleNamespace(local_name=device.name)
        return {"mac-uuid": (device, advertisement)}

    async def test_connect_subscribe_sync_stream_and_cleanup(self):
        imu = SimpleNamespace(properties=["notify"])
        clock = SimpleNamespace(properties=["write", "write-without-response"])
        service = MagicMock()
        service.get_characteristic.side_effect = lambda uuid: {IMU_UUID: imu, TIME_UUID: clock}[uuid]
        client = MagicMock()
        client.services.get_service.return_value = service
        client.__aenter__ = AsyncMock(return_value=client)
        client.__aexit__ = AsyncMock(return_value=False)

        async def notify(_characteristic, callback):
            callback(imu, PacketTests().packet())

        client.start_notify = AsyncMock(side_effect=notify)
        client.stop_notify = AsyncMock()
        client.write_gatt_char = AsyncMock()
        output = io.StringIO()
        with patch("motion_music.imu.BleakScanner.discover", new_callable=AsyncMock,
                   return_value=self.discovery()) as scan, \
                patch("motion_music.imu.BleakClient", return_value=client), \
                patch("motion_music.imu.time.time_ns", return_value=1793200000123 * 1_000_000), \
                contextlib.redirect_stdout(output):
            await receive("M5StickC-IMU-01-L", 1, 0.001)
        scan.assert_awaited_once_with(timeout=1, return_adv=True)
        client.services.get_service.assert_called_once_with(SERVICE_UUID)
        client.write_gatt_char.assert_awaited_once_with(
            clock, struct.pack("<Q", 1793200000123), response=True)
        client.stop_notify.assert_awaited_once_with(imu)
        client.__aexit__.assert_awaited_once()
        self.assertIn("pressed=A+B", output.getvalue())
        self.assertIn("acc(g)=(+0.250, -0.500, +1.000)", output.getvalue())

    async def test_missing_watch_is_actionable(self):
        with patch("motion_music.imu.BleakScanner.discover", new_callable=AsyncMock, return_value={}), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, "BLE: ADVERTISING"):
                await receive("M5StickC-IMU-01-L", 1, 1)

    async def test_duplicate_names_do_not_connect(self):
        found = self.discovery()
        found["another-uuid"] = next(iter(found.values()))
        with patch("motion_music.imu.BleakScanner.discover", new_callable=AsyncMock, return_value=found), \
                patch("motion_music.imu.BleakClient") as connect, \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, "Multiple devices"):
                await receive("M5StickC-IMU-01-L", 1, 1)
            connect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
