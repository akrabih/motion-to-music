"""Discover both sticks once and maintain independent BLE subscriptions."""

import asyncio
import threading

from bleak import BleakScanner

from motion_music.imu import receive


def select_devices(found, names):
    selected, errors = {}, {}
    for hand, name in names.items():
        matches = [device for device, adv in found.values()
                   if (adv.local_name or device.name) == name]
        if len(matches) == 1:
            selected[hand] = matches[0]
        elif not matches:
            errors[hand] = 'Not found. Power on this stick; W scans again.'
        else:
            errors[hand] = 'Duplicate name. Give sticks distinct L/R names before connecting.'
    addresses = [device.address for device in selected.values()]
    if len(addresses) != len(set(addresses)):
        return {}, {hand: 'Both hands target the same device. Use different stick names.' for hand in names}
    return selected, errors


class BluetoothPair:
    def __init__(self, names, packet, status, unavailable, retry=False):
        self.names, self.packet, self.status, self.unavailable = names, packet, status, unavailable
        self.retry = retry
        self.loop = self.task = None
        self.stopping = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        async def connect(hand, device):
            while not self.stopping.is_set():
                problem = 'Disconnected'
                try:
                    await receive(self.names[hand], 8, None,
                                  lambda p: self.packet(hand, p),
                                  lambda s: self.status(hand, s), display=False, device=device)
                except asyncio.CancelledError:
                    raise
                except Exception as error:
                    problem = str(error) or type(error).__name__
                finally:
                    self.unavailable(hand)
                if not self.retry:
                    self.status(hand, problem)
                    return
                self.status(hand, '{} Retrying in 2s.'.format(problem))
                await asyncio.sleep(2)

        async def main():
            self.loop = asyncio.get_running_loop()
            self.task = asyncio.current_task()
            if self.stopping.is_set():
                return
            try:
                for hand in self.names:
                    self.status(hand, 'Scanning for ' + self.names[hand])
                found = await BleakScanner.discover(timeout=8, return_adv=True)
                selected, errors = select_devices(found, self.names)
                for hand, error in errors.items():
                    self.unavailable(hand)
                    self.status(hand, error)
                await asyncio.gather(*(connect(hand, device) for hand, device in selected.items()))
            except asyncio.CancelledError:
                pass
            except Exception as error:
                for hand in self.names:
                    self.unavailable(hand)
                    self.status(hand, '{}. Check Bluetooth access; W retries.'.format(error))
        asyncio.run(main())

    def stop(self):
        self.stopping.set()
        if self.loop is not None and self.task is not None and not self.loop.is_closed():
            try:
                self.loop.call_soon_threadsafe(self.task.cancel)
            except RuntimeError:
                pass
        self.thread.join(timeout=3)
