"""Four uniquely named subscriptions share a scan; a missing leg stays missing."""
import asyncio
from types import SimpleNamespace
import time
import unittest
from unittest.mock import AsyncMock, patch

from motion_music.bluetooth import BluetoothPair, select_devices
from motion_music.four_watch.mapping import WATCHES


def devices():
    return {role: (SimpleNamespace(name=name, address=role), SimpleNamespace(local_name=name))
            for role, name in WATCHES.items()}


class FourBluetoothTests(unittest.TestCase):
    def test_exact_four_limb_assignment(self):
        selected, errors = select_devices(devices(), WATCHES)
        self.assertFalse(errors)
        self.assertEqual({role: device.address for role, device in selected.items()},
                         {role: role for role in WATCHES})
        self.assertEqual(WATCHES, {'LH': 'M5StickC-IMU-01-L', 'RH': 'M5StickC-IMU-01-R',
                                 'LF': 'M5StickC-IMU-00-L', 'RF': 'M5StickC-IMU-00-R'})

    def test_missing_right_leg_does_not_reuse_right_hand(self):
        found = devices()
        del found['RF']
        selected, errors = select_devices(found, WATCHES)
        self.assertEqual(set(selected), {'LH', 'RH', 'LF'})
        self.assertEqual(set(errors), {'RF'})

    def test_one_scan_four_subscriptions_cleanup(self):
        started, ended, unavailable = set(), set(), set()
        async def receive(name, *_args, **_kwargs):
            started.add(name)
            try:
                await asyncio.Event().wait()
            finally:
                ended.add(name)
        with patch('motion_music.bluetooth.BleakScanner.discover', new_callable=AsyncMock,
                   return_value=devices()) as scanner, patch('motion_music.bluetooth.receive', receive):
            receiver = BluetoothPair(WATCHES, lambda *_: None, lambda *_: None, unavailable.add)
            try:
                deadline = time.monotonic() + 2
                while len(started) < 4 and time.monotonic() < deadline:
                    time.sleep(0.005)
                self.assertEqual(started, set(WATCHES.values()))
            finally:
                receiver.stop()
            self.assertFalse(receiver.thread.is_alive())
            scanner.assert_awaited_once()
        self.assertEqual(ended, set(WATCHES.values()))
        self.assertEqual(unavailable, set(WATCHES))


if __name__ == '__main__':
    unittest.main()
