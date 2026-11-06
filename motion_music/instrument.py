"""Two independent, directly played parts. No clock, sequencer, or accompaniment."""

from dataclasses import dataclass, field

from motion_music.motion import Motion, clamp

KEYS = (("C", 60), ("C#", 61), ("D", 62), ("D#", 63), ("E", 64), ("F", 65),
        ("F#", 66), ("G", 67), ("G#", 68), ("A", 69), ("A#", 70), ("B", 71))
SCALES = {"MAJOR": (0, 2, 4, 5, 7, 9, 11), "MINOR": (0, 2, 3, 5, 7, 8, 10)}
GATE_OPEN = 0.34  # ~17.5 degrees beyond calibrated neutral.
GATE_CLOSE = 0.18  # ~9 degrees; hysteresis prevents gate chatter.
PROGRAMS = {"L": 80, "R": 89}


def note_name(note):
    return ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")[note % 12] + str(note // 12 - 1)


@dataclass
class Part:
    channel: int
    motion: Motion = field(default_factory=Motion)
    available: bool = False
    gate: bool = False
    armed: bool = False
    blocked: bool = False
    index: int = -1
    candidate: int = -1
    candidate_since: float = 0.0
    active: tuple = ()
    octave: int = 0
    inversion: int = 0
    seventh: bool = False
    flip_roll: bool = False
    flip_gate: bool = False
    last_cc: dict = field(default_factory=dict)
    last_cc_time: float = -1


class Instrument:
    def __init__(self, emit):
        self.emit = emit
        self.parts = {"L": Part(0), "R": Part(1)}
        self.key = 0
        self.scale = "MAJOR"
        self.enabled = True
        self.range_degrees = 45

    @property
    def root(self):
        return KEYS[self.key][1]

    def scale_note(self, degree, base):
        scale = SCALES[self.scale]
        return base + scale[degree % 7] + 12 * (degree // 7)

    def labels(self, hand):
        if hand == "L":
            base = self.root + self.parts[hand].octave * 12
            return [note_name(self.scale_note(i, base)) for i in range(8)]
        labels = []
        for degree in range(7):
            notes = [self.scale_note(degree + offset, self.root - 12) for offset in (0, 2, 4)]
            intervals = (notes[1] - notes[0], notes[2] - notes[0])
            suffix = {(4, 7): "", (3, 7): "m", (3, 6): "dim"}.get(intervals, "")
            if self.parts[hand].seventh:
                seventh = self.scale_note(degree + 6, self.root - 12) - notes[0]
                suffix = ("maj7" if seventh == 11 else "7") if intervals == (4, 7) else (
                    "m7b5" if intervals == (3, 6) else "m7")
            labels.append(note_name(notes[0])[:-1] + suffix)
        return labels

    def selection(self, hand):
        part = self.parts[hand]
        if part.index < 0:
            return ()
        if hand == "L":
            return (self.scale_note(part.index, self.root + part.octave * 12),)
        notes = [self.scale_note(part.index + offset, self.root - 12)
                 for offset in ((0, 2, 4, 6) if part.seventh else (0, 2, 4))]
        for _ in range(part.inversion % len(notes)):
            notes.append(notes.pop(0) + 12)
        return tuple(notes)

    def setup(self, now):
        for hand, program in PROGRAMS.items():
            self.emit(now, "program_change", channel=self.parts[hand].channel, program=program)

    def release(self, hand, now):
        part = self.parts[hand]
        for note in part.active:
            self.emit(now, "note_off", channel=part.channel, note=note, velocity=0)
        part.active = ()

    def silence(self, hand, now, block=False):
        part = self.parts[hand]
        self.release(hand, now)
        part.gate = False
        part.armed = False
        part.blocked = block
        self.emit(now, "control_change", channel=part.channel, control=120, value=0)

    def panic(self, now):
        for hand in self.parts:
            self.silence(hand, now)

    def toggle(self, now):
        self.enabled = not self.enabled
        self.panic(now)

    def set_available(self, hand, available, now):
        part = self.parts[hand]
        if part.available != available:
            self.silence(hand, now)
            part.available = available

    def configure(self, now, kind, hand=None):
        if kind == "key":
            self.key = (self.key + 1) % len(KEYS)
        elif kind == "scale":
            self.scale = "MINOR" if self.scale == "MAJOR" else "MAJOR"
        elif kind == "octave_up":
            self.parts["L"].octave = min(2, self.parts["L"].octave + 1)
        elif kind == "octave_down":
            self.parts["L"].octave = max(-2, self.parts["L"].octave - 1)
        elif kind == "inversion":
            part = self.parts["R"]
            part.inversion = (part.inversion + 1) % (4 if part.seventh else 3)
        elif kind == "seventh":
            part = self.parts["R"]
            part.seventh = not part.seventh
            part.inversion = 0
        elif kind in ("flip_roll", "flip_gate"):
            part = self.parts[hand]
            setattr(part, kind, not getattr(part, kind))
            self.silence(hand, now)
        elif kind == "range":
            self.range_degrees = {30: 45, 45: 60, 60: 30}[self.range_degrees]
        for name in self.parts:
            self._sound(name, now)

    def _sound(self, hand, now):
        part = self.parts[hand]
        desired = self.selection(hand) if self.enabled and part.available and part.gate and not part.blocked else ()
        if desired == part.active:
            return
        self.release(hand, now)
        if desired:
            for note in desired:
                self.emit(now, "note_on", channel=part.channel, note=note, velocity=92 if hand == "L" else 78)
            part.active = desired

    def update_motion(self, hand, motion, now):
        part = self.parts[hand]
        part.motion = motion
        roll = motion.roll * (-1 if part.flip_roll else 1)
        roll = clamp(roll * 65.89 / self.range_degrees, -1, 1)
        count = 8 if hand == "L" else 7
        target = (roll + 1) * (count - 1) / 2
        candidate = int(clamp(int(target + 0.5), 0, count - 1))
        if part.index < 0:
            part.index = candidate
        elif abs(target - part.index) > 0.62:
            if candidate != part.candidate:
                part.candidate, part.candidate_since = candidate, now
            elif now - part.candidate_since >= 0.045:
                part.index = candidate
        else:
            part.candidate = -1
        if not (part.available and self.enabled):
            return
        if (motion.buttons & 3) == 3 or (motion.buttons & 0x18) == 0x18:
            self.silence(hand, now, block=True)
            return
        if part.blocked:
            if motion.buttons & 3:
                return
            part.blocked = False
        if motion.buttons & 0x08:
            self.configure(now, "octave_up" if hand == "L" else "inversion")
        if motion.buttons & 0x10:
            self.configure(now, "octave_down" if hand == "L" else "seventh")
        pitch = motion.pitch * (-1 if part.flip_gate else 1)
        if pitch <= GATE_CLOSE:
            part.gate = False
            part.armed = True
        elif pitch >= GATE_OPEN and part.armed:
            part.gate = True
        if now - part.last_cc_time >= 0.04:
            part.last_cc_time = now
            values = {11: int(65 + 62 * clamp((pitch - GATE_OPEN) / (1 - GATE_OPEN))),
                      74: 80, 10: 54 if hand == "L" else 74}
            for control, value in values.items():
                if value != part.last_cc.get(control):
                    self.emit(now, "control_change", channel=part.channel, control=control, value=value)
                    part.last_cc[control] = value
        self._sound(hand, now)
