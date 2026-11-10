"""Deterministic four-limb mapping. No audio, Bluetooth or GUI side effects."""
from dataclasses import dataclass, field
import math

from motion_music.instrument import note_name
from motion_music.motion import MotionMapper, clamp

WATCHES = {
    'LH': 'M5StickC-IMU-01-L',
    'RH': 'M5StickC-IMU-01-R',
    'LF': 'M5StickC-IMU-00-L',
    'RF': 'M5StickC-IMU-00-R',
}
SCALE = (60, 62, 64, 65, 67, 69, 71, 72)
CHORDS = ((48, 52, 55), (50, 53, 57), (52, 55, 59), (53, 57, 60),
          (55, 59, 62), (57, 60, 64), (59, 62, 65))
CHORD_NAMES = ('C', 'Dm', 'Em', 'F', 'G', 'Am', 'Bdim')
STALE_SECONDS = 0.8


@dataclass
class Limb:
    mapper: MotionMapper = field(default_factory=MotionMapper)
    last_sample: float = None
    ready: bool = False
    armed: bool = False
    held: tuple = ()
    index: int = -1
    candidate: int = -1
    candidate_since: float = 0.0
    roll: float = 0.0
    pitch: float = 0.0
    battery: int = 255
    flip_x: bool = False
    flip_y: bool = False
    status: str = 'Waiting for watch'
    count: int = 0
    started: float = None

    def release(self):
        self.held = ()
        self.armed = False
        self.candidate = -1


class FourWatchMapping:
    def __init__(self):
        self.limbs = {role: Limb() for role in WATCHES}
        self.x = self.y = 0.5
        self.guidance = 2.5
        self.enabled = True
        self.last_tick = None

    def calibrate(self, role, now):
        limb = self.limbs[role]
        limb.release()
        limb.ready = False
        limb.mapper.calibrate(now)
        limb.status = 'Hold still for 1.5 seconds'

    def unavailable(self, role):
        limb = self.limbs[role]
        limb.release()
        limb.ready = False
        limb.last_sample = None
        limb.mapper = MotionMapper()
        limb.count = 0
        limb.started = None

    def pause(self):
        self.enabled = False
        for limb in self.limbs.values():
            limb.release()

    def feed(self, role, packet, now):
        limb = self.limbs[role]
        expected_role = 0 if WATCHES[role].endswith('-L') else 1
        if packet.role != expected_role:
            self.unavailable(role)
            limb.status = 'Wrong firmware L/R role for this device name'
            return
        if limb.last_sample is None or now - limb.last_sample > STALE_SECONDS:
            # A stale/reconnected watch must recalibrate and return to neutral.
            limb.mapper = MotionMapper()
            self.calibrate(role, now)
            limb.started = now
            limb.count = 0
        limb.last_sample = now
        limb.count += 1
        motion = limb.mapper.update(packet, now)
        limb.roll = motion.roll * (-1 if limb.flip_x else 1)
        limb.pitch = motion.pitch * (-1 if limb.flip_y else 1)
        limb.battery = motion.battery
        limb.ready = limb.mapper.calibrated
        if not limb.ready:
            limb.release()
            limb.status = limb.mapper.calibration_error or 'Hold still for 1.5 seconds'
            return
        limb.status = 'READY'
        if role not in ('RH', 'LF'):
            return
        if not self.enabled:
            limb.release()
            return
        # Deliberately select ONLY when not holding. Sideways movement cannot
        # alter a latched note/chord, including at the forward threshold.
        if not limb.held:
            count = len(SCALE) if role == 'RH' else len(CHORDS)
            roll = clamp(limb.roll * 1.15 / math.radians(45), -1, 1)
            target = (roll + 1) * (count - 1) / 2
            candidate = int(clamp(int(target + 0.5), 0, count - 1))
            if limb.index < 0:
                limb.index = candidate
            elif abs(target - limb.index) > 0.62:
                if candidate != limb.candidate:
                    limb.candidate, limb.candidate_since = candidate, now
                elif now - limb.candidate_since >= 0.045:
                    limb.index = candidate
            else:
                limb.candidate = -1
        if limb.pitch <= 0.18:
            limb.held = ()
            limb.armed = True
        elif limb.pitch >= 0.34 and limb.armed and not limb.held:
            limb.held = (SCALE[limb.index],) if role == 'RH' else CHORDS[limb.index]
            limb.armed = False

    def tick(self, now):
        dt = 0 if self.last_tick is None else clamp(now - self.last_tick, 0, 0.1)
        self.last_tick = now
        for limb in self.limbs.values():
            if limb.last_sample is not None and now - limb.last_sample > STALE_SECONDS:
                limb.release()
                limb.ready = False
                limb.status = 'STALE — waiting for fresh readings'
        left = self.limbs['LH']
        if self.enabled and left.ready:
            # Tilt is a joystick velocity: neutral holds position. Positive
            # forward pitch goes UP on screen. A 10% dead zone suppresses drift.
            def velocity(v):
                return math.copysign((abs(v) - 0.1) / 0.9, v) if abs(v) > 0.1 else 0
            self.x = clamp(self.x + velocity(left.roll) * dt * 0.6)
            self.y = clamp(self.y - velocity(left.pitch) * dt * 0.6)
        right = self.limbs['RF']
        target = 2.5 + 2.5 * right.pitch if right.ready else 2.5
        self.guidance += (1 - math.exp(-dt / 0.2)) * (clamp(target, 0, 5) - self.guidance)
        # Union preserves notes shared by melody and chord until BOTH release.
        notes = sorted(set(self.limbs['RH'].held + self.limbs['LF'].held))
        playing = self.enabled and any(limb.ready for limb in self.limbs.values())
        return {'xy': [self.x, self.y], 'notes': notes if playing else [],
                'guidance': self.guidance, 'playing': playing}

    def selection_label(self, role):
        limb = self.limbs[role]
        if role == 'RH' and limb.index >= 0:
            return note_name(SCALE[limb.index])
        if role == 'LF' and limb.index >= 0:
            return CHORD_NAMES[limb.index]
        return ''
