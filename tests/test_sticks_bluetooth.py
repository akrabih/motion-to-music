"""Two named sticks share a scan; a missing hand stays missing."""
import asyncio
from types import SimpleNamespace
import time
import unittest
from unittest.mock import AsyncMock, patch

from motion_music.bluetooth import BluetoothPair, select_devices
from motion_music.sticks.mapping import STICKS


def devices():
    return {role: (SimpleNamespace(name=name, address=role), SimpleNamespace(local_name=name))
            for role, name in STICKS.items()}


class StickBluetoothTests(unittest.TestCase):
    def test_exact_hand_assignment(self):
        selected, errors = select_devices(devices(), STICKS)
        self.assertFalse(errors)
        self.assertEqual({role: device.address for role, device in selected.items()},
                         {role: role for role in STICKS})
        self.assertEqual(STICKS, {'LH': 'M5StickC-IMU-00-L', 'RH': 'M5StickC-IMU-00-R'})

    def test_missing_right_hand_does_not_reuse_left(self):
        found = devices()
        del found['RH']
        selected, errors = select_devices(found, STICKS)
        self.assertEqual(set(selected), {'LH'})
        self.assertEqual(set(errors), {'RH'})

    def test_one_scan_two_subscriptions_cleanup(self):
        started, ended, unavailable = set(), set(), set()
        async def receive(name, *_args, **_kwargs):
            started.add(name)
            try:
                await asyncio.Event().wait()
            finally:
                ended.add(name)
        with patch('motion_music.bluetooth.BleakScanner.discover', new_callable=AsyncMock,
                   return_value=devices()) as scanner, patch('motion_music.bluetooth.receive', receive):
            receiver = BluetoothPair(STICKS, lambda *_: None, lambda *_: None, unavailable.add)
            try:
                deadline = time.monotonic() + 2
                while len(started) < 2 and time.monotonic() < deadline:
                    time.sleep(0.005)
                self.assertEqual(started, set(STICKS.values()))
            finally:
                receiver.stop()
            self.assertFalse(receiver.thread.is_alive())
            scanner.assert_awaited_once()
        self.assertEqual(ended, set(STICKS.values()))
        self.assertEqual(unavailable, set(STICKS))


class FourDeviceBluetoothTests(unittest.TestCase):
    def test_four_exact_names_and_missing_style_watch(self):
        from motion_music.sticks.styles import DEVICES
        found={r:(SimpleNamespace(name=n,address=r),SimpleNamespace(local_name=n)) for r,n in DEVICES.items()}
        selected,errors=select_devices(found,DEVICES)
        self.assertEqual(set(selected),set(DEVICES))
        self.assertFalse(errors)
        del found['SR']
        selected,errors=select_devices(found,DEVICES)
        self.assertEqual(set(selected),{'LH','RH','SL'})
        self.assertEqual(set(errors),{'SR'})

    def test_one_scan_four_subscriptions_close(self):
        from motion_music.sticks.styles import DEVICES
        found={r:(SimpleNamespace(name=n,address=r),SimpleNamespace(local_name=n)) for r,n in DEVICES.items()}
        started,ended=set(),set()
        async def receive(name,*_args,**_kwargs):
            started.add(name)
            try:
                await asyncio.Event().wait()
            finally:
                ended.add(name)
        with patch('motion_music.bluetooth.BleakScanner.discover',new_callable=AsyncMock,return_value=found) as scan, \
                patch('motion_music.bluetooth.receive',receive):
            receiver=BluetoothPair(DEVICES,lambda *_:None,lambda *_:None,lambda *_:None)
            try:
                deadline=time.monotonic()+2
                while len(started)<4 and time.monotonic()<deadline:
                    time.sleep(.005)
                self.assertEqual(started,set(DEVICES.values()))
            finally:
                receiver.stop()
            scan.assert_awaited_once()
            self.assertEqual(ended,started)
            self.assertFalse(receiver.thread.is_alive())


class RetryTests(unittest.TestCase):
    def test_failed_subscription_retries_without_stopping_other(self):
        attempts=[]
        unavailable=set()
        async def receive(name,*_args,**_kwargs):
            attempts.append(name)
            if name==STICKS['RH'] and attempts.count(name)==1:
                raise RuntimeError('temporary disconnect')
            await asyncio.Event().wait()
        with patch('motion_music.bluetooth.BleakScanner.discover',new_callable=AsyncMock,return_value=devices()), \
                patch('motion_music.bluetooth.receive',receive):
            receiver=BluetoothPair(STICKS,lambda *_:None,lambda *_:None,unavailable.add,retry=True)
            try:
                deadline=time.monotonic()+4
                while attempts.count(STICKS['RH'])<2 and time.monotonic()<deadline:
                    time.sleep(.01)
                self.assertEqual(attempts.count(STICKS['RH']),2)
                self.assertEqual(attempts.count(STICKS['LH']),1)
                self.assertNotIn('LH',unavailable)
            finally:
                receiver.stop()


if __name__ == '__main__':
    unittest.main()
