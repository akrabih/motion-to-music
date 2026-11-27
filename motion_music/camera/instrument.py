"""Turn MediaPipe hand observations into note guidance for native Jam."""
from dataclasses import dataclass
import math

SCALE = (60, 62, 64, 65, 67, 69, 71, 72)
NOTE_NAMES = ('C4', 'D4', 'E4', 'F4', 'G4', 'A4', 'B4', 'C5')
CHORDS = (('C', (48, 52, 55)), ('Am', (45, 48, 52)), ('F', (41, 45, 48)), ('G', (43, 47, 50)))
CHORD_BOUNDS = (.06, .56)
PITCH_BOUNDS = (.22, .78)  # high, low in image coordinates
TRACK_TIMEOUT = .18
PINCH_CLOSE, PINCH_OPEN = .30, .48
FADE_SECONDS = .55


@dataclass(frozen=True)
class Hand:
    x: float
    y: float
    pinch: float
    points: tuple = ()


class Gesture:
    """A pinch must follow an open hand; brief ambiguity does not retrigger it."""

    def __init__(self):
        self.last_seen = None
        self.armed = self.down = False
        self.candidate = None
        self.hand = None

    def update(self, hand, now):
        previous = self.last_seen
        if previous is None or now - previous > TRACK_TIMEOUT:
            self.__init__()
            previous = None
        self.last_seen = now
        if previous is not None:
            alpha = 1. - math.exp(-(now - previous) / .045)
            old = self.hand
            hand = Hand(old.x + alpha * (hand.x - old.x), old.y + alpha * (hand.y - old.y),
                        old.pinch + alpha * (hand.pinch - old.pinch), hand.points)
        self.hand = hand
        if not self.armed:
            self.armed = hand.pinch >= PINCH_OPEN
            return False
        target = hand.pinch < (PINCH_OPEN if self.down else PINCH_CLOSE)
        if target == self.down:
            self.candidate = None
        elif self.candidate is None or self.candidate[0] != target:
            self.candidate = (target, now)
        elif now - self.candidate[1] >= .04:
            self.down = target
            self.candidate = None
            return target
        return False

    def fresh(self, now):
        return self.last_seen is not None and now - self.last_seen <= TRACK_TIMEOUT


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


class CameraInstrument:
    def __init__(self):
        self.enabled = True
        self.style_step = 0
        self.high, self.low = PITCH_BOUNDS
        self.chord = 0
        self.last_frame = None
        self.reset_gestures()

    def reset_gestures(self):
        self.gestures = {side: Gesture() for side in ('Left', 'Right')}
        self.pitch_lane = Lane(len(SCALE))
        self.chord_lane = Lane(len(CHORDS))
        self.preview_until = -math.inf
        self.last_audio = None

    def observe(self, hands, now):
        if not self.enabled or (self.last_frame is not None and now <= self.last_frame):
            return
        self.last_frame = now
        right = hands.get('Right')
        if right is not None:
            gesture = self.gestures['Right']
            if not gesture.fresh(now):
                self.pitch_lane = Lane(len(SCALE))
            gesture.update(right, now)
            self.pitch_lane.update((self.low - gesture.hand.y) / (self.low - self.high), now)
        left = hands.get('Left')
        if left is not None:
            gesture = self.gestures['Left']
            if not gesture.fresh(now):
                self.chord_lane = Lane(len(CHORDS))
            pressed = gesture.update(left, now)
            low, high = CHORD_BOUNDS
            self.chord_lane.update((gesture.hand.x - low) / (high - low), now)
            if pressed:
                self.chord = self.chord_lane.index
                self.preview_until = now + .65

    def calibrate(self, high, now):
        right = self.gestures['Right']
        if not right.fresh(now):
            return 'Show your right hand to set its range'
        value = max(.04, min(.96, right.hand.y))
        if (self.low - value if high else value - self.high) < .18:
            return 'Keep the high and low positions farther apart'
        if high:
            self.high = value
        else:
            self.low = value
        self.pitch_lane = Lane(len(SCALE))
        return 'High position set' if high else 'Low position set'

    def set_enabled(self, enabled):
        if self.enabled != enabled:
            self.enabled = enabled
            self.reset_gestures()

    def tick(self, now):
        right = self.gestures['Right']
        note = None
        if self.enabled and right.fresh(now) and right.down and self.pitch_lane.index is not None:
            note = SCALE[self.pitch_lane.index]
        preview = self.enabled and now < self.preview_until
        notes = list(CHORDS[self.chord][1]) if preview or note is not None else []
        if note is not None:
            notes.append(note)
        playing, volume = bool(notes), -60.
        if playing:
            volume = -20. if note is None else -22. + 7. * max(0., min(1., 1. - right.hand.pinch / PINCH_OPEN))
            self.last_audio = (now, volume)
        elif self.enabled and self.last_audio is not None:
            last, start_volume = self.last_audio
            progress = (now - last) / FADE_SECONDS
            if progress < 1.:
                playing = True
                volume = start_volume + (-60. - start_volume) * max(0., progress)
            else:
                self.last_audio = None
        return dict(notes=notes, playing=playing, volume=volume, volume_active=True,
                    guidance=4.2 if notes else 0., guidance_active=True,
                    style_step=self.style_step)
