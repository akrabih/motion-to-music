import asyncio
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from motion_music.bluetooth import BluetoothPair, select_devices


def devices():
    return {
        'left-address': (SimpleNamespace(name='fallback', address='left-address'),
                         SimpleNamespace(local_name='watch-L')),
        'right-address': (SimpleNamespace(name='watch-R', address='right-address'),
                          SimpleNamespace(local_name=None)),
    }


class SelectionTests(unittest.TestCase):
    def test_selects_distinct_watches_by_advertised_name(self):
        selected, errors = select_devices(devices(), {'L': 'watch-L', 'R': 'watch-R'})
        self.assertFalse(errors)
        self.assertEqual({h: d.address for h, d in selected.items()},
                         {'L': 'left-address', 'R': 'right-address'})

    def test_missing_watch_does_not_prevent_other_watch(self):
        selected, errors = select_devices(devices(), {'L': 'watch-L', 'R': 'absent'})
        self.assertEqual(set(selected), {'L'})
        self.assertEqual(set(errors), {'R'})
        self.assertIn('Not found', errors['R'])

    def test_ambiguous_names_are_not_guessed(self):
        found = devices()
        found['duplicate'] = (SimpleNamespace(name='watch-L', address='duplicate'),
                              SimpleNamespace(local_name='watch-L'))
        selected, errors = select_devices(found, {'L': 'watch-L', 'R': 'watch-R'})
        self.assertEqual(set(selected), {'R'})
        self.assertIn('Duplicate', errors['L'])

    def test_one_physical_watch_cannot_control_both_hands(self):
        selected, errors = select_devices(devices(), {'L': 'watch-L', 'R': 'watch-L'})
        self.assertFalse(selected)
        self.assertEqual(set(errors), {'L', 'R'})
        self.assertIn('same device', errors['L'])


class PairLifecycleTests(unittest.TestCase):
    def wait_until(self, condition, timeout=2):
        deadline = time.monotonic() + timeout
        while not condition() and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertTrue(condition(), 'Bluetooth worker did not reach expected state')

    def test_one_scan_two_subscriptions_and_cleanup_on_stop(self):
        started, ended, unavailable, packets = set(), set(), set(), []
        statuses = []
        lock = threading.Lock()

        async def receive(name, _timeout, _duration, packet_callback, status_callback,
                          display, device):
            with lock:
                started.add(name)
            status_callback('Connected')
            packet_callback(name)
            try:
                await asyncio.Event().wait()
            finally:
                with lock:
                    ended.add(name)

        with patch('motion_music.bluetooth.BleakScanner.discover', new_callable=AsyncMock,
                   return_value=devices()) as scan, patch('motion_music.bluetooth.receive', receive):
            pair = BluetoothPair({'L': 'watch-L', 'R': 'watch-R'},
                                 lambda h, p: packets.append((h, p)),
                                 lambda h, s: statuses.append((h, s)), unavailable.add)
            try:
                self.wait_until(lambda: len(started) == 2)
            finally:
                pair.stop()
            self.assertFalse(pair.thread.is_alive())
            scan.assert_awaited_once_with(timeout=8, return_adv=True)
        self.assertEqual(started, {'watch-L', 'watch-R'})
        self.assertEqual(ended, started)
        self.assertEqual(unavailable, {'L', 'R'})
        self.assertEqual(set(packets), {('L', 'watch-L'), ('R', 'watch-R')})

    def test_failed_right_connection_leaves_left_subscription_running(self):
        unavailable, started = set(), set()
        statuses = []

        async def receive(name, *_args, **_kwargs):
            started.add(name)
            if name == 'watch-R':
                raise RuntimeError('right disconnected')
            await asyncio.Event().wait()

        with patch('motion_music.bluetooth.BleakScanner.discover', new_callable=AsyncMock,
                   return_value=devices()), patch('motion_music.bluetooth.receive', receive):
            pair = BluetoothPair({'L': 'watch-L', 'R': 'watch-R'}, lambda *_: None,
                                 lambda h, s: statuses.append((h, s)), unavailable.add)
            try:
                self.wait_until(lambda: 'R' in unavailable)
                self.assertNotIn('L', unavailable)
                self.assertTrue(pair.thread.is_alive())
                self.assertIn(('R', 'right disconnected'), statuses)
            finally:
                pair.stop()
        self.assertEqual(unavailable, {'L', 'R'})


if __name__ == '__main__':
    unittest.main()
