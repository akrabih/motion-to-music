"""Different sensor time series must produce different musical phrases."""
import math
import unittest
from dataclasses import replace
from helo import MotionPacket
from motion_music.sticks.styles import FourDeviceMapping, DEVICES
from motion_music.sticks.melody import CHORDS


def sample(role, t, kind):
    p=MotionPacket(0,0,1,0,0,0,int(t*1000),2,0 if DEVICES[role].endswith('-L') else 1,0,80)
    if kind=='flowing':
        return replace(p,gz=85)
    if kind=='accent':
        return replace(p,ax=1.0 if .1<t%1.1<.18 else 0.)
    if kind=='pulsing':
        speed=180*math.exp(-((t%.55-.22)/.075)**2)
        return replace(p,gz=speed)
    if kind=='circular':
        return replace(p,ax=.3*math.cos(t*4.5),ay=.3*math.sin(t*4.5))
    return p


def run(kind, moving_role='LH', seconds=5):
    m=FourDeviceMapping()
    events=[]
    modes=[]
    outputs=[]
    last_count=0
    for i in range(round((seconds+.8)/.02)):
        now=i*.02
        for role in DEVICES:
            p=sample(role,now-.8,kind if role==moving_role and now>.8 else 'rest')
            m.feed(role,p,now)
        state=m.tick(now)
        modes.append(m.limbs[moving_role].gesture.kind)
        outputs.append(tuple(state['notes']))
        if m.melody.attacks!=last_count:
            events.append((round(now,2),m.limbs[moving_role].gesture.kind,m.melody.last_notes))
            last_count=m.melody.attacks
    return m,modes,outputs,events


class GestureTests(unittest.TestCase):
    def test_four_sensor_patterns_reach_their_corresponding_modes(self):
        for kind in ('flowing','accent','pulsing','circular'):
            with self.subTest(kind=kind):
                m,modes,outputs,events=run(kind)
                self.assertIn(kind,modes)
                self.assertTrue(any(any(n>=60 for n in notes) for notes in outputs))
                self.assertGreater(len(events),1)

    def test_different_patterns_produce_different_note_and_timing_sequences(self):
        signatures=[]
        for kind in ('flowing','accent','pulsing','circular'):
            _,_,_,events=run(kind)
            signatures.append(tuple((time,notes) for time,_,notes in events))
        self.assertEqual(len(set(signatures)),4)

    def test_each_mode_has_distinct_pitch_phrasing_not_only_different_timing(self):
        signatures=[]
        for kind in ('flowing','accent','pulsing','circular'):
            _,_,_,events=run(kind)
            signatures.append(tuple(notes for _,mode,notes in events if mode==kind))
        self.assertTrue(all(signatures))
        self.assertEqual(len(set(signatures)),4)

    def test_flowing_is_not_false_circular_or_rhythmic_detection(self):
        _,modes,_,_=run('flowing')
        self.assertNotIn('circular',modes)
        self.assertNotIn('pulsing',modes)
        self.assertEqual(modes[-1],'flowing')

    def test_a_single_short_accent_is_not_lost_behind_the_startup_gate(self):
        _,modes,outputs,events=run('accent',seconds=.4)
        self.assertIn('accent',modes)
        self.assertTrue(any(any(n>=72 for n in notes) for notes in outputs))
        self.assertTrue(any(mode=='accent' for _,mode,_ in events))

    def test_sensor_swapping_keeps_identical_gesture_and_musical_responses(self):
        for kind in ('flowing','accent','pulsing','circular'):
            with self.subTest(kind=kind):
                _,modes_a,notes_a,events_a=run(kind,'LH')
                _,modes_b,notes_b,events_b=run(kind,'RH')
                self.assertEqual(modes_a,modes_b)
                self.assertEqual(notes_a,notes_b)
                self.assertEqual(events_a,events_b)

    def test_rest_does_not_produce_notes_or_recognized_gestures(self):
        m,modes,outputs,events=run('rest')
        self.assertEqual(set(modes),{'rest'})
        self.assertTrue(all(not notes for notes in outputs))
        self.assertFalse(events)

    def test_all_four_responses_keep_notes_in_harmony(self):
        allowed={n%12 for n in CHORDS[0][1]+CHORDS[0][2]}
        for kind in ('flowing','accent','pulsing','circular'):
            _,_,outputs,_=run(kind)
            self.assertTrue(all(n%12 in allowed for notes in outputs for n in notes))

    def test_pause_clears_phrase_memory_and_has_no_deferred_riff(self):
        m,_,_,_=run('circular')
        m.pause()
        state=m.tick(6.)
        self.assertEqual(state['notes'],[])
        self.assertFalse(m.melody.voices)
        self.assertEqual(m.melody.mode,'rest')

    def test_two_different_hands_can_contribute_to_the_same_phrase(self):
        m=FourDeviceMapping()
        for i in range(250):
            now=i*.02
            for role in DEVICES:
                kind=('flowing' if role=='LH' else 'circular') if role in ('LH','RH') and now>.8 else 'rest'
                m.feed(role,sample(role,now-.8,kind),now)
            m.tick(now)
        self.assertEqual(m.limbs['LH'].gesture.kind,'flowing')
        self.assertEqual(m.limbs['RH'].gesture.kind,'circular')
        self.assertEqual(len(m.melody.voices),2)


if __name__=='__main__':
    unittest.main()
