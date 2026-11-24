"""Continuous dance sonification: symmetric sensors, no note/pose commands."""
from dataclasses import dataclass, field
import math
from motion_music.motion import clamp
from motion_music.sticks.motion import HandMotion
from motion_music.sticks.gestures import MovementGestures

STICKS = {'LH': 'M5StickC-IMU-00-L', 'RH': 'M5StickC-IMU-00-R'}
STALE_SECONDS = .8
SAMPLE_GAP = .12


@dataclass
class Hand:
    mapper: HandMotion = field(default_factory=HandMotion)
    gesture: MovementGestures = field(default_factory=MovementGestures)
    last_sample: float = None
    ready: bool = False
    armed: bool = False
    energy: float = 0.
    roughness: float = 0.
    roll: float = 0.
    pitch: float = 0.
    dynamic: float = 0.
    rotation: float = 0.
    battery: int = 255
    status: str = 'Waiting for sensor'
    count: int = 0
    started: float = None

    def release(self):
        self.armed = False
        self.gesture = MovementGestures()


class StickMapping:
    def __init__(self):
        self.limbs = {role: Hand() for role in STICKS}
        self.sample_gap = SAMPLE_GAP
        self.volume = -60.
        self.guidance = 0.
        self.chaos = .15
        self.style_step = 0
        self.last_tick = None
        self.enabled = True
        self.energy = 0.
        self.fluidity = 1.
        self.dancing = False
        self.last_movement = None
        self.rise_since = None

    def calibrate(self, role, now):
        self.unavailable(role)
        self.limbs[role].status = 'Settle briefly — measuring sensor noise'

    def unavailable(self, role):
        self.limbs[role] = Hand()

    def disarm(self):
        for hand in self.limbs.values():
            hand.release()
        self.dancing = False
        self.last_movement = self.rise_since = None
        self.energy = 0.
        self.volume = -60.

    def pause(self):
        self.enabled = False
        self.disarm()

    def feed(self, role, packet, now):
        hand = self.limbs[role]
        if packet.role != (0 if role == 'LH' else 1):
            self.unavailable(role)
            self.limbs[role].status = 'Device role does not match its name'
            return
        if not all(math.isfinite(v) for v in (packet.ax, packet.ay, packet.az, packet.gx, packet.gy, packet.gz)):
            self.unavailable(role)
            self.limbs[role].status = 'Invalid IMU data'
            return
        if hand.last_sample is not None:
            if now <= hand.last_sample:
                return
            if now-hand.last_sample > self.sample_gap:
                self.unavailable(role)
                hand = self.limbs[role]
        if hand.started is None:
            hand.started = now
        hand.last_sample = now
        hand.count += 1
        hand.mapper.update(packet, now)
        m = hand.mapper
        hand.roll, hand.pitch, hand.energy = m.roll, m.pitch, m.energy
        hand.dynamic, hand.rotation, hand.roughness = m.linear, m.rotation, m.roughness
        hand.battery = packet.battery
        hand.ready = m.calibrated
        if not hand.ready:
            hand.status = 'Settle for 0.35s — measuring sensor noise'
            return
        if self.enabled and not hand.armed and m.linear < .10 and m.rotation < 8:
            hand.armed = True
        if self.enabled and hand.armed:
            hand.gesture.update(m,now)
        hand.status = 'Contributing to dance flow' if hand.armed else 'Settle briefly to enable'

    def sync_controls(self, ack):
        # No note constraints: an empty piano roll must not request silence.
        self.guidance = 0.

    def tick(self, now):
        dt = .02 if self.last_tick is None else clamp(now-self.last_tick, 0, .1)
        self.last_tick = now
        for role, hand in list(self.limbs.items()):
            if hand.last_sample is not None and now-hand.last_sample > STALE_SECONDS:
                self.unavailable(role)
                self.limbs[role].status = 'No fresh data — contribution removed'
        hands = [h for h in self.limbs.values() if h.armed and h.ready] if self.enabled else []
        # Fixed denominator: losing one sensor cannot amplify the other one.
        target = math.sqrt(sum(h.energy*h.energy for h in hands)/2)
        alpha = 1-math.exp(-dt/(.14 if target > self.energy else .45))
        self.energy += alpha*(target-self.energy)
        weight = sum(h.energy*h.energy for h in hands)
        rough = sum(h.roughness*h.energy*h.energy for h in hands)/weight if weight > .001 else 0.
        self.fluidity += (1-math.exp(-dt/.6))*(1-rough-self.fluidity)
        # Sustained activity starts a phrase; a single noisy reading cannot.
        activity = math.sqrt(sum(h.mapper.drive*h.mapper.drive for h in hands)/2)
        if activity > .065:
            self.last_movement = now
            if self.rise_since is None:
                self.rise_since = now
            if now-self.rise_since >= .15:
                self.dancing = True
        else:
            self.rise_since = None
        if not hands or self.last_movement is None or now-self.last_movement > 2.:
            self.dancing = False
        playing = self.enabled and bool(hands) and self.dancing
        # Continuous amplitude with a noise floor, converted to dB. Fade to
        # silence before bypassing Jam; no MIDI gates or orientation bins.
        level = clamp((self.energy-.025)/.8)
        target_db = -60. if level <= .001 else clamp(-10+20*math.log10(level), -60, -10)
        if not playing:
            target_db = -60.
        self.volume += (1-math.exp(-dt/.12))*(target_db-self.volume)
        chaos_target = .12+.30*(1-self.fluidity)*clamp(self.energy*2)
        self.chaos += (1-math.exp(-dt/.8))*(chaos_target-self.chaos)
        if not hands or not self.enabled:
            self.volume = -60.
        return dict(notes=[], volume=self.volume, volume_active=True,
                    guidance=0., guidance_active=True,
                    chaos=self.chaos, chaos_active=bool(hands),
                    style_step=self.style_step, playing=playing)

    def selection_label(self, role):
        return 'Shared movement contribution {:.0%}'.format(self.limbs[role].energy)
