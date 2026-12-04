"""Shared harmony and stable control bands for the dance instrument."""

CHORDS = (('C', (48, 52, 55)), ('Am', (45, 48, 52)), ('F', (41, 45, 48)), ('G', (43, 47, 50)))


class Lane:
    """Quantize a position with a margin around each boundary."""

    def __init__(self, count, dwell=.055):
        self.count = count
        self.dwell = dwell
        self.index = None
        self.candidate = None

    def update(self, fraction, now):
        value = max(0., min(self.count - .0001, fraction * self.count))
        target = int(value)
        if self.index is None:
            self.index = target
        if self.index - .16 <= value < self.index + 1 + .16:
            self.candidate = None
        elif self.candidate is None or self.candidate[0] != target:
            self.candidate = (target, now)
        elif now - self.candidate[1] >= self.dwell:
            self.index = target
            self.candidate = None
