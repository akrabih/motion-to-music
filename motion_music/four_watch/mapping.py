"""Four sideways tilt controls for MRT2 Jam, with neutral and stale guards."""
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
STALE_SECONDS = 0.8
NEUTRAL = 0.12
STEP_TILT = 0.24


@dataclass
class Limb:
    mapper: MotionMapper = field(default_factory=MotionMapper)
    last_sample: float = None
    ready: bool = False
    armed: bool = False
    held: tuple = ()
    index: int = 0
    direction: int = 0
    next_step: float = 0.0
    note_until: float = 0.0
    roll: float = 0.0
    pitch: float = 0.0
    battery: int = 255
    flip_x: bool = False
    status: str = 'Waiting for watch'
    count: int = 0
    started: float = None

    def release(self):
        self.held = ()
        self.armed = False
        self.direction = 0
        self.note_until = 0


class FourWatchMapping:
    def __init__(self):
        self.limbs = {role: Limb() for role in WATCHES}
        self.volume = -12.0
        self.guidance = 2.5
        self.style_step = 0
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
        if packet.role != (0 if WATCHES[role].endswith('-L') else 1):
            self.unavailable(role)
            limb.status = 'Wrong firmware L/R role for this device name'
            return
        if limb.last_sample is None or now - limb.last_sample > STALE_SECONDS:
            limb.mapper = MotionMapper()
            self.calibrate(role, now)
            limb.started = now
            limb.count = 0
        limb.last_sample = now
        limb.count += 1
        motion = limb.mapper.update(packet, now)
        limb.roll = motion.roll * (-1 if limb.flip_x else 1)
        limb.pitch = motion.pitch
        limb.battery = motion.battery
        limb.ready = limb.mapper.calibrated
        if not limb.ready:
            limb.release()
            limb.status = limb.mapper.calibration_error or 'Hold still for 1.5 seconds'
        else:
            limb.status = 'READY' if limb.armed else 'READY — return to neutral'

    def active(self, role):
        limb = self.limbs[role]
        return self.enabled and limb.ready and limb.armed and abs(limb.roll) > NEUTRAL

    def sync_controls(self, ack):
        # Follow manual Jam slider changes while the matching watch is neutral.
        for role, attr, key, lo, hi in (
            ('RF', 'volume', 'volume', -60, 0),
            ('LF', 'guidance', 'guidance', 0, 5),
        ):
            value = ack.get(key)
            if not self.active(role) and isinstance(value, (int, float)) and math.isfinite(value):
                setattr(self, attr, clamp(value, lo, hi))

    def tick(self, now):
        dt = 0 if self.last_tick is None else clamp(now - self.last_tick, 0, 0.1)
        self.last_tick = now
        for role, limb in self.limbs.items():
            if limb.last_sample is not None and now - limb.last_sample > STALE_SECONDS:
                limb.release()
                limb.ready = False
                limb.status = 'STALE — waiting for fresh readings'
            if not self.enabled or not limb.ready:
                limb.release()
                continue
            if abs(limb.roll) <= NEUTRAL:
                limb.armed = True
                limb.direction = 0
                limb.held = ()
                limb.status = 'READY'
            if not limb.armed:
                continue
            if role in ('RH', 'LH'):
                direction = (1 if limb.roll > 0 else -1) if abs(limb.roll) >= STEP_TILT else 0
                if direction and (direction != limb.direction or now >= limb.next_step):
                    if role == 'RH':
                        limb.index = int(clamp(limb.index + direction, 0, len(SCALE) - 1))
                        limb.held = (SCALE[limb.index],)
                        limb.note_until = now + 0.28
                    else:
                        self.style_step += direction
                    limb.next_step = now + (0.40 if role == 'RH' else 0.90)
                if direction:
                    limb.direction = direction
                if role == 'RH' and now >= limb.note_until:
                    limb.held = ()
            else:
                velocity = math.copysign(max(0, abs(limb.roll) - NEUTRAL) / (1 - NEUTRAL), limb.roll)
                if role == 'RF':
                    self.volume = clamp(self.volume + velocity * dt * 18, -60, 0)
                else:
                    self.guidance = clamp(self.guidance + velocity * dt * 2.5, 0, 5)
        playing = self.enabled and any(limb.ready for limb in self.limbs.values())
        return {'notes': list(self.limbs['RH'].held) if playing else [],
                'volume': self.volume, 'volume_active': self.active('RF'),
                'guidance': self.guidance, 'guidance_active': self.active('LF'),
                'style_step': self.style_step, 'playing': playing}

    def selection_label(self, role):
        if role == 'RH':
            return note_name(SCALE[self.limbs[role].index])
        if role == 'RF':
            return 'Volume {:.1f} dB'.format(self.volume)
        if role == 'LF':
            return 'Notes strength {:.2f} / 5'.format(self.guidance)
        return 'Previous style ← neutral → Next style'
