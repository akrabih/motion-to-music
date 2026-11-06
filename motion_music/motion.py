"""Time-aware acceleration filtering and gravity-based tilt estimates."""

from dataclasses import dataclass
import math

from helo import MotionPacket


def clamp(value, low=0.0, high=1.0):
    return max(low, min(high, value))


@dataclass
class Motion:
    roll: float = 0.0
    pitch: float = 0.0
    energy: float = 0.0
    impact: bool = False
    battery: int = 255
    buttons: int = 0
    ax: float = 0.0
    ay: float = 0.0
    az: float = 1.0


class MotionMapper:
    def __init__(self):
        self.gravity = None
        self.last_time = None
        self.energy = 0.0
        self.neutral = (0.0, 0.0)
        self.calibration_until = None
        self.calibration = []
        self.calibration_error = ""
        self.last_impact = -10.0
        self.impact_armed = True
        self.sensitivity = 1.0
        self.calibrated = False

    def calibrate(self, now):
        self.calibration_until = now + 1.5
        self.calibration = []
        self.calibration_error = ""
        self.calibrated = False

    def update(self, packet: MotionPacket, now: float) -> Motion:
        values = (packet.ax, packet.ay, packet.az)
        dt = clamp(now - self.last_time, 0.001, 0.1) if self.last_time is not None else 0.018
        self.last_time = now
        if self.gravity is None:
            self.gravity = values
        alpha = 1 - math.exp(-dt / 0.1)
        self.gravity = tuple(g + alpha * (a - g) for a, g in zip(values, self.gravity))
        gx, gy, gz = self.gravity
        raw_roll = math.atan2(gx, gz)
        raw_pitch = math.atan2(-gy, math.hypot(gx, gz))
        dynamic = math.sqrt(sum((a - g) ** 2 for a, g in zip(values, self.gravity)))
        target = clamp((dynamic - 0.025) * 1.9 * self.sensitivity)
        self.energy += (1 - math.exp(-dt / 0.12)) * (target - self.energy)
        impact = self.impact_armed and dynamic * self.sensitivity > 0.8 and now - self.last_impact > 0.22
        if impact:
            self.last_impact = now
            self.impact_armed = False
        if dynamic * self.sensitivity < 0.35:
            self.impact_armed = True
        if self.calibration_until is not None:
            self.calibration.append((gx, gy, gz, dynamic))
            if now >= self.calibration_until:
                samples = self.calibration
                if len(samples) >= 15 and sum(s[3] for s in samples) / len(samples) < 0.15:
                    x, y, z = (sum(s[i] for s in samples) / len(samples) for i in range(3))
                    self.neutral = (math.atan2(x, z), math.atan2(-y, math.hypot(x, z)))
                    self.calibration_error = ""
                    self.calibrated = True
                else:
                    self.calibration_error = "Calibration needs stillness. Hold still and press C again."
                self.calibration_until = None
                self.calibration = []
        roll_delta = math.atan2(math.sin(raw_roll - self.neutral[0]), math.cos(raw_roll - self.neutral[0]))
        return Motion(clamp(roll_delta / 1.15, -1, 1),
                      clamp((raw_pitch - self.neutral[1]) / 0.9, -1, 1),
                      self.energy, impact, packet.battery, packet.buttons, *values)


def demo_packet(t: float) -> MotionPacket:
    """Repeatable simulated tilts and swings; never represented as a real watch."""
    timestamp_ms = int(t * 1000)
    if t < 1.8:
        x, y, z = 0.0, 0.0, 1.0
    else:
        t -= 1.8
        roll = 0.85 * math.sin(t * 0.45)
        pitch = 0.55 * math.sin(t * 0.29)
        activity = (0.25 + 0.75 * (0.5 + 0.5 * math.sin(t * 0.22)))
        swing = activity * 0.5 * math.sin(t * 7.0)
        hit = 0.95 * math.exp(-((t % 2.5) / 0.045) ** 2)
        x = math.sin(roll) * math.cos(pitch) + swing
        y = -math.sin(pitch) + 0.3 * swing
        z = math.cos(roll) * math.cos(pitch) + hit
    return MotionPacket(x, y, z, 0.0, 0.0, 0.0, timestamp_ms, 2, 0, 0, 75)


def duo_demo_packet(t: float, hand: str) -> MotionPacket:
    """Only DEMO simulates intentional note/chord selection and gate gestures."""
    phase = max(0, t - 2)
    roll = 0 if t < 2 else 0.7 * math.sin(phase * (0.65 if hand == "L" else 0.23))
    period = 1.4 if hand == "L" else 4.0
    gate = t >= 2 and (phase % period) < period * 0.7
    pitch = 0.48 if gate else 0.0
    return MotionPacket(math.sin(roll) * math.cos(pitch), -math.sin(pitch),
                        math.cos(roll) * math.cos(pitch), 0, 0, 0, int(t * 1000),
                        2, 0 if hand == "L" else 1, 0, 75)
