"""Cues for an original, movement-paced camera practice phrase."""

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class Cue:
    action: str
    name: str
    instruction: str
    preview_start: float
    preview_end: float

    def preview_time(self, now):
        movement_duration = self.preview_end - self.preview_start
        return self.preview_start + min(movement_duration, now % (movement_duration + .45))


OPEN = Cue('open', 'Open step', 'Step sideways and open both arms together.', 1.12, 1.94)
RISE = Cue('sweep', 'Rise and sweep', 'Bend your knees, then rise as both arms sweep up.', 2.22, 3.28)
TWIST = Cue('twist', 'Body twist', 'Turn your shoulders and hips together, then face forward.', 3.97, 5.04)
GATHER = Cue('gather', 'Gather step', 'Step back in and draw both arms toward you.', 7.06, 7.91)
PRACTICE_PHRASE = (OPEN, RISE, TWIST, RISE, GATHER)


class PracticeGuide:
    def __init__(self):
        self.reset()

    def reset(self):
        self.index = 0
        self.last_completed_at = -math.inf
        self.completed_phrase = False

    @property
    def current(self):
        return PRACTICE_PHRASE[self.index]

    @property
    def upcoming(self):
        return PRACTICE_PHRASE[(self.index + 1) % len(PRACTICE_PHRASE)]

    def advance(self, now):
        self.index = (self.index + 1) % len(PRACTICE_PHRASE)
        self.last_completed_at = now
        self.completed_phrase = self.index == 0
