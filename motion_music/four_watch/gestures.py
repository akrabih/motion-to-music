"""Independent orientation-independent foot landing detectors.

Values are acceleration magnitudes in g (including gravity). These heuristics
recognize gestures, not ground contact or physical force measurements.
"""
from collections import deque
from dataclasses import dataclass, field
import math

FEET = ('LF', 'RF')
SETTLE_SECONDS = 0.08
PEAK_SECONDS = 0.06
STRIKE_COOLDOWN = 0.28
SAMPLE_GAP = 0.12


@dataclass
class Strike:
    role: str
    at: float
    peak: float


@dataclass
class Foot:
    magnitude: float = 1.0
    last_sample: float = None
    quiet_since: float = None
    armed: bool = False
    last_strike: float = -math.inf
    pending: Strike = None
    recent: deque = field(default_factory=deque)


class FootGestures:
    def __init__(self, threshold=1.3):
        self.threshold = threshold
        self.feet = {role: Foot() for role in FEET}
        self.completed = []

    def reset(self, role=None):
        roles = FEET if role is None else (role,)
        for name in roles:
            self.feet[name] = Foot()
        self.completed = [s for s in self.completed if s.role not in roles]

    def _complete(self, foot, now):
        if foot.pending and now - foot.pending.at >= PEAK_SECONDS:
            self.completed.append(foot.pending)
            foot.pending = None

    def feed(self, role, magnitude, now):
        foot = self.feet[role]
        if foot.last_sample is not None and now <= foot.last_sample:
            return
        if foot.last_sample is not None and now - foot.last_sample > SAMPLE_GAP:
            self.reset(role)
            foot = self.feet[role]
        if not math.isfinite(magnitude):
            self.reset(role)
            return
        self._complete(foot, now)
        while foot.recent and now - foot.recent[0][0] > 0.08:
            foot.recent.popleft()
        rise = magnitude - min((g for _, g in foot.recent), default=magnitude)
        foot.recent.append((now, magnitude))
        foot.last_sample = now
        foot.magnitude = magnitude
        if 0.75 <= magnitude <= 1.2:
            if foot.quiet_since is None:
                foot.quiet_since = now
            if now - foot.quiet_since >= SETTLE_SECONDS and now - foot.last_strike >= STRIKE_COOLDOWN:
                foot.armed = True
        else:
            foot.quiet_since = None
        if foot.pending:
            foot.pending.peak = max(foot.pending.peak, magnitude)
        elif (foot.armed and magnitude >= self.threshold and rise >= 0.2
              and now - foot.last_strike >= STRIKE_COOLDOWN):
            foot.pending = Strike(role, now, magnitude)
            foot.last_strike = now
            foot.armed = False

    def poll(self, now):
        """Consume independent landings. No paired/jump gesture intercepts them."""
        for foot in self.feet.values():
            self._complete(foot, now)
        strikes = sorted(self.completed, key=lambda s: s.at)
        self.completed.clear()
        return strikes, 0
