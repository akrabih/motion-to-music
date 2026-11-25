"""Filtered motion roles, note stability, no button mapping and rest silence."""
import math
import random
import unittest
from dataclasses import replace
from helo import MotionPacket
from motion_music.sticks.styles import FourDeviceMapping,DEVICES
from motion_music.sticks.wrists import SCALE_NOTES,SCALE_KEYS


def packet(role,**changes):
    return replace(MotionPacket(0,0,1,0,0,0,0,2,
                   0 if DEVICES[role].endswith('-L') else 1,0,80),**changes)


class GestureTests(unittest.TestCase):
    def setUp(self):
        self.mapping=FourDeviceMapping()
        self.now=0.
        self.advance(1.2)

    def advance(self,seconds,motions=None):
        history=[]
        for _ in range(round(seconds/.02)):
            self.now+=.02
            for role in DEVICES:
                changes=(motions or {}).get(role,{})
                if callable(changes):changes=changes(self.now)
                self.mapping.feed(role,packet(role,**changes),self.now)
            history.append(self.mapping.tick(self.now))
        return history

    def test_table_noise_stays_silent_for_both_wrists(self):
        rng=random.Random(31)
        def noise(t):
            return dict(ax=rng.gauss(0,.004),ay=rng.gauss(0,.004),az=1+rng.gauss(0,.004),
                        gx=.7+rng.gauss(0,.3),gy=-.6+rng.gauss(0,.3),gz=.4+rng.gauss(0,.3))
        history=self.advance(12.,{'LH':noise,'RH':noise})
        self.assertTrue(all(not s['notes'] and not s['playing'] for s in history))
        self.assertIsNone(self.mapping.manual_chord)

    def test_both_buttons_have_no_musical_effect(self):
        history=[]
        for buttons in (9,1,0,18,2,0,27,3,0):
            history+=self.advance(.2,{'LH':dict(buttons=buttons),'RH':dict(buttons=buttons)})
        self.assertTrue(all(not s['notes'] and not s['playing'] for s in history))
        self.assertEqual(self.mapping.melody.attacks,0)
        self.assertIsNone(self.mapping.manual_chord)

    def test_stronger_right_movement_selects_higher_notes(self):
        final=[]
        for strength in (.12,.2,.4,.7):
            self.setUp()
            history=self.advance(.9,{'RH':dict(az=1+strength)})
            self.assertTrue(any(s['notes'] for s in history))
            final.append(history[-1]['notes'][0])
            self.assertTrue(all(len(s['notes'])<=1 for s in history))
            self.assertEqual(self.mapping.chord_name,'C')
        self.assertEqual(final,sorted(set(final)))
        self.assertEqual(final[-1],76)

    def test_gyro_and_acceleration_both_control_right_notes(self):
        for changes in (dict(az=1.3),dict(ax=.3),dict(gz=90)):
            self.setUp()
            history=self.advance(.7,{'RH':changes})
            self.assertTrue(any(s['notes'] for s in history))
            self.assertFalse(self.advance(.7)[-1]['playing'])

    def test_steady_motion_has_stable_note_with_small_noise(self):
        self.advance(.6,{'RH':dict(az=1.2)})
        history=self.advance(2.,{'RH':lambda t:dict(az=1.2+.002*math.sin(t*31))})
        self.assertEqual(len({tuple(s['notes']) for s in history}),1)

    def test_one_sample_tap_does_not_start_either_instrument(self):
        history=self.advance(.02,{'LH':dict(az=1.4),'RH':dict(az=1.4)})
        history+=self.advance(.8)
        self.assertTrue(all(not s['notes'] for s in history))
        self.assertIsNone(self.mapping.manual_chord)

    def test_holding_a_new_pose_releases_instead_of_sustaining_residual(self):
        self.advance(.5,{'RH':dict(gz=90)})
        history=self.advance(3.,{'RH':dict(ax=.8,az=.6)})
        self.assertTrue(all(not s['notes'] for s in history[50:]))

    def test_same_input_stream_is_repeatable(self):
        def run():
            self.setUp()
            return self.advance(3.,{'RH':lambda t:dict(az=1+.4*math.sin((t-1.2)*6))})
        a=run();b=run()
        self.assertEqual([s['notes'] for s in a],[s['notes'] for s in b])

    def test_high_D5_and_E5_are_reachable(self):
        seen=set()
        for strength in (.52,.7):
            self.setUp()
            history=self.advance(1.,{'RH':dict(az=1+strength)})
            seen.update(n for s in history for n in s['notes'])
        self.assertTrue({74,76}.issubset(seen))
        self.assertEqual(SCALE_KEYS[-2:],('L',';'))
        self.assertEqual(SCALE_NOTES[-2:],(74,76))

    def test_both_wrists_play_chord_and_melody_together_then_release(self):
        state=self.advance(.6,{'LH':dict(gz=90),'RH':dict(az=1.3)})[-1]
        self.assertEqual(self.mapping.chord_name,'Dm')
        self.assertTrue({50,53,57}.issubset(state['notes']))
        self.assertTrue(any(n>=60 for n in state['notes']))
        self.assertFalse(self.advance(1.2)[-1]['playing'])

    def test_disconnect_and_pause_silence_motion_notes(self):
        self.advance(.5,{'RH':dict(az=1.4)})
        self.mapping.unavailable('RH')
        self.assertFalse(self.mapping.tick(self.now+.01)['playing'])
        self.advance(1.2)
        self.advance(.5,{'RH':dict(gz=90)})
        self.mapping.pause()
        self.assertFalse(self.mapping.tick(self.now+.01)['playing'])
        self.assertFalse(self.mapping.melody.voices)


if __name__=='__main__':
    unittest.main()
