"""Detect footwork and paired twists from two leg IMUs."""
from dataclasses import dataclass, field
import math
from motion_music.motion import clamp
from motion_music.sticks.motion import HandMotion, norm

STYLE_TWIST_DEGREES = 30.
TWIST_WINDOW = .75
TWIST_MIN_RATE = 18.
TWIST_RELEASE_TIME = .22
TWIST_COOLDOWN = 1.2
CHORD_TURN_DEGREES = 90.


@dataclass
class LegSensor:
    mapper: HandMotion = field(default_factory=HandMotion)
    last_sample: float = None
    started: float = None
    count: int = 0
    ready: bool = False
    armed: bool = False
    status: str = 'Waiting for leg sensor'
    battery: int = 255
    rotation: float = 0.
    dynamic: float = 0.
    energy: float = 0.
    roughness: float = 0.
    roll: float = 0.
    pitch: float = 0.
    yaw_rate: float = 0.
    swing_rate: float = 0.
    quiet_since: float = None
    motion_since: float = None
    footwork_until: float = -math.inf
    step_until: float = -math.inf
    step_pressed: bool = False
    last_step: float = -math.inf
    noise_samples: list = field(default_factory=list)
    linear_threshold: float = .055
    swing_threshold: float = 12.

    def disarm(self):
        self.armed = False
        self.quiet_since = self.motion_since = None
        self.footwork_until = -math.inf
        self.step_until = self.last_step = -math.inf
        self.step_pressed = False
        self.yaw_rate = 0.

    def feed(self, packet, now, enabled):
        dt = .018 if self.last_sample is None else clamp(now-self.last_sample,.001,.25)
        self.last_sample = now
        if self.started is None:
            self.started = now
        self.count += 1
        self.battery = packet.battery
        if norm((packet.gx,packet.gy,packet.gz))>3500 or norm((packet.ax,packet.ay,packet.az))>32:
            self.disarm()
            self.ready = False
            self.mapper = HandMotion()
            self.status = 'Leg IMU out of range — recalibration required'
            return
        self.mapper.update(packet,now)
        m = self.mapper
        self.ready = m.calibrated
        self.rotation, self.dynamic, self.energy = m.rotation,m.linear,m.energy
        self.roughness, self.roll, self.pitch = m.roughness,m.roll,m.pitch
        vertical = sum(g*v for g,v in zip(m.gyro,m.gravity))
        self.swing_rate = math.sqrt(max(0.,m.rotation*m.rotation-vertical*vertical))
        if not self.ready:
            if m.quiet_since is None:
                self.noise_samples.clear()
            else:
                self.noise_samples.append((self.dynamic, self.swing_rate))
                self.noise_samples = self.noise_samples[-50:]
            self.status = 'Stand still briefly — calibrating leg IMU'
            return
        if self.noise_samples:
            for index, attr, floor in ((0,'linear_threshold',.055),(1,'swing_threshold',12.)):
                values = [s[index] for s in self.noise_samples]
                mean = sum(values)/len(values)
                deviation = math.sqrt(sum((v-mean)**2 for v in values)/len(values))
                setattr(self,attr,max(floor,mean+4*deviation))
            self.noise_samples.clear()
        if not enabled:
            self.disarm()
            self.status = 'Paused — footwork controls disabled'
            return
        if not self.armed:
            if self.rotation<8 and self.dynamic<.1:
                if self.quiet_since is None:
                    self.quiet_since = now
                if now-self.quiet_since>=.12:
                    self.armed = True
            else:
                self.quiet_since = None
            if not self.armed:
                self.status = 'Stand still briefly to enable footwork'
                return
        self.yaw_rate += (1-math.exp(-dt/.065))*(vertical-self.yaw_rate)
        # Use a higher threshold for a new accent than for sustaining motion.
        # Require a release before a long swing can produce another accent.
        step_strength = max(self.dynamic/self.linear_threshold, self.swing_rate/self.swing_threshold)
        if step_strength < .85:
            self.step_pressed = False
        elif step_strength >= 1.6 and not self.step_pressed:
            self.step_pressed = True
            if now-self.last_step >= .24:
                self.last_step = now
                self.step_until = now+.18
                self.footwork_until = now+.8
        # Rotation about the vertical alone is not evidence of stepping.
        if self.dynamic>self.linear_threshold or self.swing_rate>self.swing_threshold:
            if self.motion_since is None:
                self.motion_since = now
            if now-self.motion_since>=.08:
                self.footwork_until = now+.8
        else:
            self.motion_since = None
        self.status = 'FOOTWORK ACTIVE' if now<self.footwork_until else 'READY — waiting for leg movement'

    def footwork_active(self, now):
        return self.live(now) and now < self.footwork_until

    def live(self, now):
        return self.ready and self.armed and self.last_sample is not None and now-self.last_sample<=.25


class CoordinatedTurns:
    def __init__(self):
        self.last_tick = None
        self.reset()
        self.status = 'Waiting for both legs'

    def reset(self):
        self.leg_degrees = [0., 0.]
        self.twist_started = None
        self.last_twist_motion = self.last_style = -math.inf
        self.twist_latched = False
        self.chord_degrees = 0.
        self.last_chord_rotation = -math.inf
        self.active = False

    def update_twist(self, rates, now, dt):
        turning = [rate if abs(rate) >= TWIST_MIN_RATE else 0. for rate in rates]
        if any(turning):
            self.last_twist_motion = now
        if self.twist_latched:
            if (now-self.last_twist_motion < TWIST_RELEASE_TIME
                    or now-self.last_style < TWIST_COOLDOWN):
                self.status = 'Style changed • settle both legs to twist again'
                return 0
            self.twist_latched = False
        if (self.twist_started is not None
                and (now-self.twist_started >= TWIST_WINDOW
                     or now-self.last_twist_motion >= TWIST_RELEASE_TIME)):
            self.leg_degrees = [0., 0.]
            self.twist_started = None
        if any(turning):
            if self.twist_started is None:
                self.twist_started = now
            # Signed angles reject small back-and-forth jitter. Each leg
            # must turn, but the legs can rotate in opposite directions.
            self.leg_degrees = [angle+rate*dt for angle, rate in zip(self.leg_degrees, turning)]
            if min(abs(angle) for angle in self.leg_degrees) >= STYLE_TWIST_DEGREES:
                self.twist_latched = True
                self.last_style = now
                self.twist_started = None
                self.leg_degrees = [0., 0.]
                self.status = 'Two-leg twist • next style'
                return 1
        self.status = 'Tracking leg twist' if self.twist_started is not None else 'Ready for a two-leg twist'
        return 0

    def update(self, legs, now, enabled):
        dt = .02 if self.last_tick is None else now-self.last_tick
        self.last_tick = now
        if not enabled or dt>.25 or not all(leg.live(now) for leg in legs):
            self.reset()
            self.status = 'Stand still to calibrate both legs' if enabled else 'Paused'
            return 0,0
        dt = clamp(dt, 0., .1)
        if any(now-leg.last_sample>.12 for leg in legs):
            self.reset()
            self.status = 'Waiting for fresh data from both legs'
            return 0,0
        self.active = all(leg.footwork_active(now) for leg in legs)
        rates = [leg.yaw_rate for leg in legs]
        styles = self.update_twist(rates, now, dt)
        turn_rate = sum(rate for rate in rates if abs(rate) >= 5.) / 2
        if now-self.last_chord_rotation > 1.5:
            self.chord_degrees = 0.
        if self.active and turn_rate:
            self.last_chord_rotation = now
            self.chord_degrees += turn_rate * dt
        chords = 0
        while abs(self.chord_degrees) >= CHORD_TURN_DEGREES:
            self.chord_degrees -= math.copysign(CHORD_TURN_DEGREES, self.chord_degrees)
            chords += 1
        return styles, chords
