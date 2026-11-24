"""Symmetric movement phrases supply chord-matched MIDI guidance to Magenta."""
import math
from motion_music.motion import clamp

CHORDS = (('C',(48,52,55),(60,64,67,72)),
          ('Am',(45,48,52),(60,64,69,72)),
          ('F',(41,45,48),(60,65,69,72)),
          ('G',(43,47,50),(62,67,71,74)))


class PhraseVoice:
    def __init__(self):
        self.kind = 'rest'
        self.distance = 0.
        self.index = 0
        self.note = None
        self.until = 0.
        self.last_attack = -math.inf
        self.pulse_sequence = 0
        self.accent_sequence = 0
        self.circle_phase = 0.
        self.pending = None
        self.pending_at = 0.


class DanceMelody:
    def __init__(self):
        self.last_tick = None
        self.attacks = 0
        self.chord = 0
        self.voices = {}
        self.mode = 'rest'
        self.last_notes = ()

    def reset(self):
        self.voices.clear()
        self.mode = 'rest'
        self.last_notes = ()

    def update(self, hands, chord, fluidity, now):
        dt = .02 if self.last_tick is None else clamp(now-self.last_tick,0,.1)
        self.last_tick = now
        if chord != self.chord:
            self.reset()
            self.chord = chord
        live = {id(h) for h in hands}
        self.voices = {key:voice for key,voice in self.voices.items() if key in live}
        if not hands:
            self.reset()
            return []
        dominant = max(hands,key=lambda h:h.mapper.drive)
        self.mode = dominant.gesture.kind
        result = set()
        for hand in hands:
            g = hand.gesture
            voice = self.voices.setdefault(id(hand),PhraseVoice())
            kind = g.kind
            activity = hand.mapper.drive
            onset = kind != 'rest' and voice.kind == 'rest'
            changed = kind != voice.kind
            if kind == 'rest':
                voice.note = voice.pending = None
                voice.distance = 0.
                voice.kind = kind
                continue
            if voice.note is not None and now >= voice.until:
                voice.note = None
            if voice.pending is not None and now >= voice.pending_at:
                voice.note, duration = voice.pending
                voice.until = now+duration
                voice.pending = None
            if changed:
                voice.index = 0
                voice.distance = 0.
            voice.distance += max(0.,activity-.045)*dt
            trigger = False
            duration = .4
            choices = CHORDS[chord][2]
            if kind == 'accent':
                trigger = g.accent_sequence > voice.accent_sequence
                note = choices[min(3,int(activity*4))]+12
                duration = .12
            elif kind == 'pulsing':
                trigger = g.pulse_sequence > voice.pulse_sequence
                motif = (0,2,0,1)
                note = choices[motif[voice.index % len(motif)]]
                duration = min(.19,g.period*.3)
            elif kind == 'circular':
                trigger = changed or g.circle_phase-voice.circle_phase >= .9
                note = choices[(0,2,1,3)[voice.index % 4]]
                duration = .5
            else:
                trigger = onset or changed or voice.distance >= .16
                note = choices[(0,1,3,2,1,2)[voice.index % 6]]
                duration = .4+.2*clamp(fluidity)
            # At most one attack per hand per 180 ms; no delayed queued riffs.
            if trigger and now-voice.last_attack >= .18:
                if voice.note == note:
                    voice.note = None
                    voice.pending = (note,duration)
                    voice.pending_at = now+.035
                else:
                    voice.note = note
                    voice.until = now+duration
                    voice.pending = None
                voice.index += 1
                voice.last_attack = now
                voice.distance = 0.
                voice.circle_phase = g.circle_phase
                self.attacks += 1
            voice.pulse_sequence = g.pulse_sequence
            voice.accent_sequence = g.accent_sequence
            voice.kind = kind
            if voice.note is not None:
                result.add(voice.note)
        self.last_notes = tuple(sorted(result))
        return list(self.last_notes)
