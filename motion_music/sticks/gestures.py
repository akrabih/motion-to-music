"""Observable movement qualities, not a trained dance/genre classifier.

Each hand uses the same streaming features. Circular movement needs a
consistent changing direction in a plane; pulses need repeated energy peaks.
"""
from collections import deque
import math
from motion_music.sticks.motion import norm


class HandChordGesture:
    """Advance harmony once when a hand settles in a deliberate tilted pose."""

    def __init__(self):
        self.reference = None
        self.release()

    def release(self):
        self.armed = False
        self.hold_started = None

    def update(self, acceleration, rotation, now):
        magnitude = norm(acceleration)
        if not .9 <= magnitude <= 1.1 or rotation > 18.:
            self.hold_started = None
            return False
        direction = tuple(value / magnitude for value in acceleration)
        if self.reference is None:
            self.reference = direction
        alignment = sum(a * b for a, b in zip(self.reference, direction))
        if alignment >= math.cos(math.radians(22.)):
            self.armed = True
        if not self.armed or alignment > math.cos(math.radians(55.)):
            self.hold_started = None
            return False
        if self.hold_started is None:
            self.hold_started = now
        if now - self.hold_started < .3:
            return False
        self.release()
        return True


class MovementGestures:
    def __init__(self):
        self.kind = 'rest'
        self.samples = deque()
        self.peaks = deque()
        self.pulse_sequence = self.accent_sequence = 0
        self.circle_phase = 0.
        self.last_accent = -math.inf
        self.last_peak = -math.inf
        self.last_active = -math.inf
        self.rising = True
        self.peak = self.trough = 0.
        self.previous_activity = 0.
        self.period = .5

    def update(self, motion, now):
        activity = motion.drive
        if activity > .045:
            self.last_active = now
        if now-self.last_active > .65:
            self.samples.clear()
            self.peaks.clear()
            self.peak = self.trough = 0.
            self.rising = True
        # Use translation direction, or multi-axis rotation when translation
        # is small. Magnitudes alone cannot distinguish a circle from a sweep.
        vector = motion.linear_vector if motion.linear > .08 else tuple(g/200 for g in motion.gyro)
        self.samples.append((now,vector))
        while self.samples and now-self.samples[0][0] > 2.4:
            self.samples.popleft()
        while self.peaks and now-self.peaks[0] > 3.5:
            self.peaks.popleft()
        if self.rising:
            self.peak = max(self.peak,activity)
            if activity < self.peak-.075:
                if self.peak-self.trough > .16 and now-self.last_peak > .22:
                    self.peaks.append(now)
                    self.pulse_sequence += 1
                    self.last_peak = now
                self.rising = False
                self.trough = activity
        else:
            self.trough = min(self.trough,activity)
            if activity > self.trough+.075:
                self.rising = True
                self.peak = activity
        if (activity > .16 and activity-self.previous_activity > .05
                and (motion.jerk > 10 or motion.angular_acceleration > 1700)
                and now-self.last_accent > .3):
            self.last_accent = now
            self.accent_sequence += 1
        self.previous_activity = activity
        pulse = False
        if len(self.peaks) >= 3:
            times = list(self.peaks)[-4:]
            intervals = [b-a for a,b in zip(times,times[1:])]
            mean = sum(intervals)/len(intervals)
            variation = math.sqrt(sum((v-mean)**2 for v in intervals)/len(intervals))/mean
            pulse = .22 < mean < 1.3 and variation < .28 and now-self.peaks[-1] < mean*1.5
            if pulse:
                self.period = mean
        circular,last_angle = self._circular()
        if activity < .045:
            self.kind = 'rest'
        elif circular:
            self.kind = 'circular'
            self.circle_phase += abs(last_angle)
        elif pulse:
            self.kind = 'pulsing'
        elif now-self.last_accent < .32:
            self.kind = 'accent'
        else:
            self.kind = 'flowing'

    def _circular(self):
        if len(self.samples)<16 or self.samples[-1][0]-self.samples[0][0]<.45:
            return False,0.
        values = [v for _,v in self.samples]
        means = [sum(v[i] for v in values)/len(values) for i in range(3)]
        variances = [sum((v[i]-means[i])**2 for v in values)/len(values) for i in range(3)]
        axes = sorted(range(3),key=lambda i:variances[i],reverse=True)[:2]
        x,y = axes
        if variances[x]<.003 or variances[y]/variances[x]<.25:
            return False,0.
        angles = []
        for a,b in zip(values,values[1:]):
            # Reject low-energy zero crossings and near-180° flips.
            if math.hypot(a[x],a[y])<.05 or math.hypot(b[x],b[y])<.05:
                continue
            angle = math.atan2(a[x]*b[y]-a[y]*b[x],a[x]*b[x]+a[y]*b[y])
            if abs(angle)<1.2:
                angles.append(angle)
        total = sum(angles)
        absolute = sum(abs(a) for a in angles)
        circular = (abs(total)>2.6 and absolute>0 and abs(total)/absolute>.8
                    and sum(abs(a) for a in angles[-8:])>.12)
        return circular,angles[-1] if angles else 0.
