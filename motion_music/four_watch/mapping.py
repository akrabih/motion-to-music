"""Left foot: styles. Right foot: harmony. Hands: conductor melody/expression."""
from dataclasses import dataclass, field
import math

from motion_music.four_watch.gestures import FEET, FootGestures
from motion_music.instrument import note_name
from motion_music.motion import MotionMapper, clamp

WATCHES = {
    'LH': 'M5StickC-IMU-01-L',
    'RH': 'M5StickC-IMU-01-R',
    'LF': 'M5StickC-IMU-00-L',
    'RF': 'M5StickC-IMU-00-R',
}
SCALE = (60, 62, 64, 65, 67, 69, 71, 72)
CHORDS = (('C', (48, 52, 55)), ('Am', (45, 48, 52)),
          ('F', (41, 45, 48)), ('G', (43, 47, 50)))
STALE_SECONDS = 0.8
HAND_NEUTRAL = 0.12
HAND_RANGE = 0.65


@dataclass
class Limb:
    mapper: MotionMapper = field(default_factory=MotionMapper)
    last_sample: float = None
    ready: bool = False
    armed: bool = False
    held: tuple = ()
    index: int = 0
    dynamic: float = 0.0
    energy: float = 0.0
    quiet_since: float = None
    next_note: float = 0.0
    note_until: float = 0.0
    roll: float = 0.0
    pitch: float = 0.0
    magnitude: float = 1.0
    peak: float = 0.0
    strikes: int = 0
    battery: int = 255
    status: str = 'Waiting for watch'
    count: int = 0
    started: float = None

    def release(self):
        self.held = ()
        self.armed = False
        self.quiet_since = None
        self.next_note = 0.0
        self.energy = 0.0
        self.note_until = 0


class FourWatchMapping:
    def __init__(self):
        self.limbs = {role: Limb() for role in WATCHES}
        self.feet = FootGestures()
        self.queued_chord = None
        self.chord_at = 0.0
        self.volume = -12.0
        self.guidance = 2.5
        self.chaos = 0.5
        self.style_step = 0
        self.chord_index = -1
        self.last_tick = None
        self.enabled = True

    @property
    def step_threshold(self):
        return self.feet.threshold

    def set_step_threshold(self, value):
        if isinstance(value, (int, float)) and math.isfinite(value):
            self.feet.threshold = clamp(value, 1.3, 3.0)
            self.feet.reset()
            self.queued_chord = None
            for role in FEET:
                self.limbs[role].release()

    def calibrate(self, role, now):
        limb = self.limbs[role]
        limb.release()
        limb.ready = False
        if role in FEET:
            self.feet.reset(role)
            self.queued_chord = None
            limb.status = 'Settle foot briefly to arm impacts'
        else:
            limb.mapper = MotionMapper()
            limb.status = 'Settle hand briefly to arm conducting'

    def unavailable(self, role):
        limb = self.limbs[role]
        limb.release()
        limb.ready = False
        limb.last_sample = None
        limb.mapper = MotionMapper()
        limb.count = 0
        limb.started = None
        if role in FEET:
            self.feet.reset(role)
            self.queued_chord = None

    def disarm(self):
        for limb in self.limbs.values():
            limb.release()
        self.feet.reset()
        self.queued_chord = None

    def pause(self):
        self.enabled = False
        self.disarm()

    def feed(self, role, packet, now):
        limb = self.limbs[role]
        if packet.role != (0 if WATCHES[role].endswith('-L') else 1):
            self.unavailable(role)
            limb.status = 'Wrong firmware L/R role for this device name'
            return
        if not all(math.isfinite(v) for v in (packet.ax, packet.ay, packet.az)):
            self.unavailable(role)
            limb.status = 'Invalid acceleration — waiting for fresh readings'
            return
        if limb.last_sample is not None and now <= limb.last_sample:
            return
        if limb.last_sample is None or now - limb.last_sample > STALE_SECONDS:
            limb.mapper = MotionMapper()
            self.calibrate(role, now)
            limb.started = now
            limb.count = 0
        if role not in FEET and limb.last_sample is not None and now - limb.last_sample > 0.12:
            limb.release()
        limb.last_sample = now
        limb.count += 1
        motion = limb.mapper.update(packet, now)
        limb.roll = motion.roll
        limb.pitch = motion.pitch
        limb.magnitude = math.sqrt(packet.ax ** 2 + packet.ay ** 2 + packet.az ** 2)
        limb.dynamic = math.sqrt(sum((v - g) ** 2 for v, g in zip(
            (packet.ax, packet.ay, packet.az), limb.mapper.gravity)))
        limb.energy = motion.energy
        limb.battery = motion.battery
        # Feet use raw acceleration magnitude, not calibrated wrist angles.
        # A failed tilt calibration must never disable the foot instruments.
        if role not in FEET and not limb.mapper.calibrated:
            gx, gy, gz = limb.mapper.gravity
            limb.mapper.neutral = (math.atan2(gx, gz), math.atan2(-gy, math.hypot(gx, gz)))
            limb.mapper.calibrated = True
        limb.ready = True
        if not limb.ready:
            limb.release()
            limb.status = limb.mapper.calibration_error or 'Hold still for 1.5 seconds'
        elif role in FEET:
            if self.enabled:
                self.feet.feed(role, limb.magnitude, now)
            limb.armed = self.feet.feet[role].armed
            limb.status = 'READY' if limb.armed else 'READY — settle foot between steps'
        else:
            if self.enabled and limb.dynamic <= 0.10:
                if limb.quiet_since is None:
                    limb.quiet_since = now
                if now - limb.quiet_since >= 0.08:
                    limb.armed = True
            else:
                limb.quiet_since = None
            limb.status = 'READY' if limb.armed else 'READY — settle hand briefly'

    def active(self, role):
        limb = self.limbs[role]
        return self.enabled and limb.ready and limb.armed and limb.energy > 0.08

    def sync_controls(self, ack):
        # Volume and Chaos are manual. The left hand owns note adherence.
        for attr, key, lo, hi in (('volume', 'volume', -60, 0), ('guidance', 'guidance', 0, 5), ('chaos', 'chaos', 0, 1)):
            value = ack.get(key)
            if (attr != 'guidance' or not (self.enabled and self.limbs['LH'].ready and self.limbs['LH'].armed)) and isinstance(value, (int, float)) and math.isfinite(value):
                setattr(self, attr, clamp(value, lo, hi))

    def _strike(self, strike, now):
        limb = self.limbs[strike.role]
        if not limb.ready or now - strike.at > STALE_SECONDS:
            return
        limb.peak = strike.peak
        limb.strikes += 1
        if strike.role == 'LF':
            self.style_step += 1
            return
        self.chord_index = (self.chord_index + 1) % len(CHORDS)
        limb.index = self.chord_index
        # A visible note-off gap retriggers repeated chords in the snapshot bridge.
        sounding = any(self.limbs[role].held for role in FEET)
        for role in FEET:
            self.limbs[role].held = ()
        self.queued_chord = (strike.role, CHORDS[limb.index][1])
        self.chord_at = now + (0.04 if sounding else 0)

    def melody_notes(self):
        chord = CHORDS[max(0, self.chord_index)][1]
        notes = sorted({60 + n % 12 for n in chord})
        return tuple(notes + [notes[0] + 12])

    def tick(self, now):
        dt = 0.02 if self.last_tick is None else clamp(now - self.last_tick, 0, 0.1)
        self.last_tick = now
        strikes, _ = self.feet.poll(now)
        if self.enabled:
            for strike in strikes:
                self._strike(strike, now)
        for role, limb in self.limbs.items():
            if limb.last_sample is not None and now - limb.last_sample > STALE_SECONDS:
                if limb.ready:
                    self.unavailable(role)
                limb.status = 'STALE — waiting for fresh readings'
            if not self.enabled or not limb.ready:
                limb.release()
                continue
            if role != 'RF' and now >= limb.note_until:
                limb.held = ()
            if role in FEET:
                continue
            if not limb.armed:
                continue
            if role == 'LH':
                # Keep guidance in a musical range; no randomisation or gain jumps.
                target = 2.5 + 1.5 * clamp(limb.energy)
                self.guidance += (1 - math.exp(-dt / 0.18)) * (target - self.guidance)
            elif self.active('RH') and now >= limb.next_note:
                choices = self.melody_notes()
                fraction = (clamp(limb.roll / HAND_RANGE, -1, 1) + 1) / 2
                limb.index = int(round(fraction * (len(choices) - 1)))
                limb.held = (choices[limb.index],)
                limb.note_until = now + 0.22
                limb.next_note = now + 0.42 - 0.10 * clamp(limb.energy)
                limb.strikes += 1
        if self.enabled:
            if self.queued_chord is not None and now >= self.chord_at:
                role, notes = self.queued_chord
                if self.limbs[role].ready:
                    self.limbs[role].held = notes
                    self.limbs[role].note_until = now + 0.42
                self.queued_chord = None
        playing = self.enabled and any(limb.ready for limb in self.limbs.values())
        notes = sorted({n for limb in self.limbs.values() for n in limb.held}) if playing else []
        return {'notes': notes,
                'volume': self.volume, 'volume_active': False,
                'guidance': self.guidance, 'guidance_active': self.enabled and self.limbs['LH'].ready and self.limbs['LH'].armed,
                'chaos': self.chaos, 'chaos_active': False,
                'style_step': self.style_step, 'playing': playing}

    def selection_label(self, role):
        limb = self.limbs[role]
        if role == 'RH':
            notes = limb.held or (self.melody_notes()[min(limb.index, 3)],)
            return 'Wave → {} | {} attacks'.format(note_name(notes[0]), limb.strikes)
        if role == 'LH':
            return 'Conducting expression {:.2f} / 5'.format(self.guidance)
        if role == 'LF':
            return 'Next style | {} landings'.format(limb.strikes)
        return '{} chord | Last peak {:.2f} g | {} landings'.format(CHORDS[limb.index][0], limb.peak, limb.strikes)
