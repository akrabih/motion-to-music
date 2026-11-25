"""Kalman-filtered right-hand melody and left-hand chord selection."""
import math

SCALE_NOTES = (60, 62, 64, 65, 67, 69, 71, 72, 74, 76)
SCALE_NAMES = ('C4', 'D4', 'E4', 'F4', 'G4', 'A4', 'B4', 'C5', 'D5', 'E5')
SCALE_KEYS = ('A', 'S', 'D', 'F', 'G', 'H', 'J', 'K', 'L', ';')
# Manual wrist choices are separate from the original four-chord leg cycle.
LEFT_CHORDS = (
    ('C', (48,52,55)), ('Dm', (50,53,57)), ('Em', (52,55,59)),
    ('F', (41,45,48)), ('G', (43,47,50)), ('Am', (45,48,52)),
    ('Bdim', (47,50,53)), ('Cmaj7', (48,52,55,59)),
    ('Dm7', (50,53,57,60)), ('Em7', (52,55,59,62)),
    ('Fmaj7', (41,45,48,52)), ('G7', (43,47,50,53)),
    ('Am7', (45,48,52,55)), ('Bm7b5', (47,50,53,57)),
)


class FilteredChordSelector:
    """Advance once on a filtered movement, then wait for rest and cooldown."""
    def __init__(self):
        self.last_trigger=-math.inf
        self.release()

    def release(self):
        self.armed=False
        self.quiet_since=None

    def update(self, motion, now):
        if not motion.ready or not motion.armed:
            self.release()
            return False
        if not motion.moving:
            if self.quiet_since is None:
                self.quiet_since=now
            if now-self.quiet_since>=.25 and now-self.last_trigger>=.8:
                self.armed=True
            return False
        self.quiet_since=None
        if self.armed:
            self.armed=False
            self.last_trigger=now
            return True
        return False


# Dimensionless motion thresholds: measured linear acceleration/noise floor
# or angular speed/noise floor, whichever is larger. Hysteresis prevents chatter.
NOTE_BOUNDARIES=(1.2,1.5,1.9,2.3,2.8,3.4,4.,4.8,5.8)


class MotionVoice:
    def __init__(self):
        self.index=0
        self.active=False
        self.last_motion=-math.inf
        self.rest_seconds=.12
        self.candidate=0
        self.candidate_since=0.
        self.activity=0.

    def update(self, motion, now):
        self.activity=motion.activity
        was_active=self.active
        self.active=motion.ready and motion.armed and motion.moving
        if not self.active:
            return False
        self.last_motion=now
        if not was_active:
            self.index=sum(self.activity>boundary for boundary in NOTE_BOUNDARIES)
            self.candidate=self.index
        selected=self.index
        while selected<len(NOTE_BOUNDARIES) and self.activity>NOTE_BOUNDARIES[selected]+.12:
            selected+=1
        while selected>0 and self.activity<NOTE_BOUNDARIES[selected-1]-.12:
            selected-=1
        if selected!=self.candidate:
            self.candidate=selected
            self.candidate_since=now
        changed=selected!=self.index and now-self.candidate_since>=.08-1e-9
        if changed:
            self.index=selected
        return not was_active or changed


class MotionMelody:
    def __init__(self):
        self.attacks=0
        self.reset()

    def reset(self):
        self.index=None
        self.voices={}
        self.mode='rest'
        self.last_notes=()

    def remove(self, role):
        self.voices.pop(role,None)
        if role=='RH':
            self.index=None

    def feed(self, role, motion, now):
        if role!='RH':
            return
        voice=self.voices.setdefault(role,MotionVoice())
        if voice.update(motion,now):
            self.attacks+=1
        self.index=voice.index if motion.ready else None

    def update(self, hands, chord, fluidity, now):
        voice=self.voices.get('RH')
        live=(voice is not None and 'RH' in hands and voice.active and now-voice.last_motion<.12)
        if not live and voice:
            voice.active=False
        self.last_notes=(SCALE_NOTES[voice.index],) if live else ()
        self.mode='motion' if live else 'rest'
        return list(self.last_notes)
