"""Use only the two 01 leg sticks to change the native Jam preset."""
import math
import queue
import time

from motion_music.imu import MotionPacket
from motion_music.sticks.legs import CoordinatedTurns, LegSensor

LEG_DEVICES = {'SL': 'M5StickC-IMU-01-L', 'SR': 'M5StickC-IMU-01-R'}


class LegStyles:
    def __init__(self):
        self.sensors = {role: LegSensor() for role in LEG_DEVICES}
        self.status = {role: 'Waiting for Bluetooth' for role in LEG_DEVICES}
        self.turns = CoordinatedTurns()

    def unavailable(self, role):
        self.sensors[role] = LegSensor()
        self.turns.reset()
        self.status[role] = 'Waiting for leg sensor'

    def feed(self, role, packet, now, enabled):
        leg = self.sensors[role]
        if packet.role != int(role == 'SR') or not all(math.isfinite(x) for x in
                (packet.ax, packet.ay, packet.az, packet.gx, packet.gy, packet.gz)):
            self.unavailable(role)
            self.status[role] = 'Wrong role or invalid IMU data'
            return
        if leg.last_sample is not None:
            if now <= leg.last_sample:
                return
            if now - leg.last_sample > .25:
                self.unavailable(role)
                leg = self.sensors[role]
        leg.feed(packet, now, enabled)

    def tick(self, now, enabled):
        if not enabled:
            for leg in self.sensors.values():
                leg.disarm()
        delta, _ = self.turns.update(list(self.sensors.values()), now, enabled)
        return delta

    def live(self, now):
        return sum(leg.live(now) for leg in self.sensors.values())


class LegReceiver:
    def __init__(self):
        from motion_music.bluetooth import BluetoothPair

        self.incoming = queue.Queue(maxsize=512)

        def submit(kind, role, payload=None):
            try:
                self.incoming.put_nowait((kind, role, payload, time.monotonic()))
            except queue.Full:
                pass

        self.receiver = BluetoothPair(
            LEG_DEVICES, lambda role, packet: submit('packet', role, packet),
            lambda role, message: submit('status', role, message),
            lambda role: submit('lost', role), retry=True)

    def drain(self, styles, enabled):
        for _ in range(512):
            try:
                kind, role, value, now = self.incoming.get_nowait()
            except queue.Empty:
                break
            if kind == 'packet':
                styles.feed(role, value, now, enabled)
            elif kind == 'lost':
                styles.unavailable(role)
            else:
                styles.status[role] = value.split('\n')[0]

    def close(self):
        self.receiver.stop()


def demo_legs(styles, elapsed, now, enabled):
    for role, sign in (('SL', 1), ('SR', -1)):
        yaw = sign * 125. if 2.5 <= elapsed < 2.95 else 0.
        styles.feed(role, MotionPacket(0., 0., 1., 0., 0., yaw, int(elapsed * 1000),
                                      2, int(role == 'SR'), 0, 75), now, enabled)
