"""Six-axis hand motion: body-frame gravity fusion, bias calibration, envelopes.

Acceleration is in g; gyro is in degrees/second. No absolute position or yaw
is inferred. Gyro rotates the gravity reference between accelerometer updates.
"""
import math
from motion_music.motion import clamp


def norm(v):
    return math.sqrt(sum(x * x for x in v))


def unit(v):
    length = norm(v)
    return tuple(x / length for x in v) if length > 1e-9 else (0., 0., 1.)


def cross(a, b):
    return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])


class HandMotion:
    def __init__(self):
        self.gravity = None
        self.last_time = None
        self.bias = (0., 0., 0.)
        self.neutral = (0., 0.)
        self.roll = self.pitch = self.energy = self.linear = self.rotation = 0.
        self.linear_vector = (0.,0.,0.)
        self.jerk = self.angular_acceleration = 0.
        self.roughness = 0.
        self.previous_linear = None
        self.previous_gyro = None
        self.drive = 0.
        self.calibrated = False
        self.samples = []
        self.quiet_since = None
        self.gyro = (0., 0., 0.)

    def update(self, packet, now):
        dt = .018 if self.last_time is None else clamp(now-self.last_time, .001, .12)
        self.last_time = now
        accel = (packet.ax, packet.ay, packet.az)
        raw_gyro = (packet.gx, packet.gy, packet.gz)
        magnitude = norm(accel)
        if self.gravity is None:
            self.gravity = unit(accel)
        self.gyro = tuple(g-b for g, b in zip(raw_gyro, self.bias))
        self.rotation = norm(self.gyro)
        # Rodrigues rotation by -omega*dt: gravity is represented in body axes.
        angle = math.radians(self.rotation) * dt
        if angle > 1e-9:
            axis = unit(self.gyro)
            g = self.gravity
            c, s = math.cos(angle), math.sin(angle)
            dot = sum(a*b for a, b in zip(axis, g))
            self.gravity = tuple(v*c - w*s + a*dot*(1-c)
                                 for v, w, a in zip(g, cross(axis, g), axis))
        residual = norm(tuple(a-g for a, g in zip(accel, self.gravity)))
        # Trust acceleration slowly, and less during translation/impacts.
        trust = clamp(1-abs(magnitude-1)/.25) * clamp(1-residual/.45)
        alpha = (1-math.exp(-dt/.8)) * trust
        self.gravity = unit(tuple(g+alpha*(a-g) for g, a in zip(self.gravity, unit(accel))))
        linear_vector = tuple(a-g for a, g in zip(accel, self.gravity))
        self.linear_vector = linear_vector
        self.linear = norm(linear_vector)
        # Body-frame derivatives are a movement-abruptness proxy, not a
        # validated full-body fluidity score. Low-pass rejects sensor chatter.
        abrupt = 0.
        if self.previous_linear is not None:
            jerk = norm(tuple(a-b for a, b in zip(linear_vector, self.previous_linear)))/dt
            angular_change = norm(tuple(a-b for a, b in zip(self.gyro, self.previous_gyro)))/dt
            self.jerk, self.angular_acceleration = jerk, angular_change
            abrupt = clamp(max((jerk-1.5)/12., (angular_change-350.)/2200.))
        self.previous_linear = linear_vector
        self.previous_gyro = self.gyro
        self.roughness += (1-math.exp(-dt/.3))*(abrupt-self.roughness)
        roll = math.atan2(self.gravity[0], self.gravity[2])
        pitch = math.atan2(-self.gravity[1], math.hypot(self.gravity[0], self.gravity[2]))
        if not self.calibrated:
            if self.linear < .10 and norm(raw_gyro) < 8 and .9 < magnitude < 1.1:
                if self.quiet_since is None:
                    self.quiet_since = now
                self.samples.append((raw_gyro, roll, pitch))
                if now-self.quiet_since >= .35 and len(self.samples) >= 12:
                    self.bias = tuple(sum(s[0][i] for s in self.samples)/len(self.samples) for i in range(3))
                    self.neutral = (roll, pitch)
                    self.calibrated = True
            else:
                self.samples.clear()
                self.quiet_since = None
        delta = math.atan2(math.sin(roll-self.neutral[0]), math.cos(roll-self.neutral[0]))
        self.roll += (1-math.exp(-dt/.06)) * (delta-self.roll)
        self.pitch += (1-math.exp(-dt/.06)) * (pitch-self.neutral[1]-self.pitch)
        translation = clamp((self.linear-.04)/.65)
        rotation = clamp((self.rotation-8)/220)
        target = clamp(math.hypot(translation, rotation)) if self.calibrated else 0.
        # Fast attack and a softer release preserve the shape of the movement.
        self.drive += (1-math.exp(-dt/.045)) * (target-self.drive)
        tau = .08 if target > self.energy else .22
        self.energy += (1-math.exp(-dt/tau)) * (target-self.energy)
