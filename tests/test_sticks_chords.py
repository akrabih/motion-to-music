"""Left acceleration chord selection, arming, manual harmony and button-free melody."""
import unittest
from helo import MotionPacket
from motion_music.sticks.styles import FourDeviceMapping, DEVICES
from motion_music.sticks.wrists import LEFT_CHORDS


class ChordTests(unittest.TestCase):
    def setUp(self):
        self.mapping=FourDeviceMapping()
        self.now=0.
        self.advance(1.2)

    def advance(self,seconds,gyro=(0,0,0),role='LH',buttons=0,accel=(0,0,1)):
        history=[]
        for _ in range(round(seconds/.02)):
            self.now+=.02
            for r in DEVICES:
                g=gyro if r==role else (0,0,0)
                a=accel if r==role else (0,0,1)
                packet=MotionPacket(*a,*g,int(self.now*1000),2,0 if DEVICES[r].endswith('-L') else 1,buttons if r==role else 0,80)
                self.mapping.feed(r,packet,self.now)
            history.append(self.mapping.tick(self.now))
        return history[-1]

    def test_acceleration_selects_and_previews_next_chord_then_rest_silences(self):
        self.assertTrue(self.mapping.left_chord_motion.armed)
        state=self.advance(.5,accel=(0,0,1.3))
        self.assertEqual(self.mapping.chord_name,'Dm')
        self.assertEqual(state['notes'],[50,53,57])
        self.assertTrue(state['playing'])
        state=self.advance(1.2)
        self.assertEqual(self.mapping.chord_name,'Dm')
        self.assertFalse(state['playing'])
        self.assertFalse(state['notes'])

    def test_left_keeps_playing_after_preview_expires_during_continuous_motion(self):
        state=self.advance(2.5,accel=(0,0,1.3))
        self.assertEqual(self.mapping.chord_name,'Dm')
        self.assertTrue(state['playing'])
        self.assertEqual(state['notes'],[50,53,57])
        self.assertGreater(self.now,self.mapping.chord_preview_until)
        state=self.advance(1.)
        self.assertFalse(state['playing'])
        self.assertEqual(state['notes'],[])

    def test_left_can_sound_current_chord_without_rearming_chord_change(self):
        self.advance(2.,accel=(0,0,1.3))
        self.mapping.left_chord_motion.armed=False
        state=self.advance(.4,accel=(0,0,1.3))
        self.assertEqual(self.mapping.chord_name,'Dm')
        self.assertTrue(state['playing'])
        self.assertEqual(state['notes'],[50,53,57])

    def test_stale_left_cannot_hold_chord_after_long_movement(self):
        self.advance(2.,accel=(0,0,1.3))
        state=self.mapping.tick(self.now+.14)
        self.assertFalse(state['playing'])
        self.assertEqual(state['notes'],[])

    def test_all_fourteen_chords_are_reachable_and_wrap(self):
        self.assertEqual(len(LEFT_CHORDS),14)
        self.assertEqual(len({name for name,_ in LEFT_CHORDS}),14)
        for i in range(1,len(LEFT_CHORDS)+1):
            state=self.advance(.5,accel=(0,0,1.3))
            name,notes=LEFT_CHORDS[i%len(LEFT_CHORDS)]
            self.assertEqual(self.mapping.chord_name,name)
            self.assertEqual(state['notes'],list(notes))
            self.advance(1.)

    def test_acceleration_in_any_axis_can_advance(self):
        for axis in range(3):
            for sign in (-1,1):
                self.setUp()
                accel=tuple((1. if a==2 else 0.)+(sign*.4 if a==axis else 0.) for a in range(3))
                self.advance(.35,accel=accel)
                self.assertEqual(self.mapping.chord_name,'Dm')

    def test_continuous_burst_and_immediate_rebound_advance_once(self):
        self.advance(2.,accel=(0,0,1.3))
        self.advance(.5,accel=(0,0,.7))
        self.assertEqual(self.mapping.chord_name,'Dm')
        self.advance(1.)
        self.advance(.2,accel=(0,0,1.3))
        self.assertEqual(self.mapping.chord_name,'Em')

    def test_jitter_and_brief_tap_do_not_change_chord(self):
        for _ in range(10):
            self.advance(.04,accel=(.015,0,1.01))
            self.advance(.04,accel=(-.015,0,.99))
        self.advance(.02,accel=(0,0,1.3))
        self.advance(.6)
        self.assertIsNone(self.mapping.manual_chord)
        self.assertFalse(self.mapping.tick(self.now)['playing'])

    def test_filtered_gyro_sweep_also_selects_chord(self):
        self.advance(.5,gyro=(0,0,90))
        self.assertEqual(self.mapping.chord_name,'Dm')

    def test_right_motion_selects_notes_without_changing_chords(self):
        state=self.advance(.7,accel=(0,0,1.3),role='RH')
        self.assertEqual(self.mapping.chord_name,'C')
        self.assertTrue(state['playing'])
        self.assertTrue(all(n>=60 for n in state['notes']))

    def test_manual_chord_is_retained_when_legacy_leg_harmony_advances(self):
        self.advance(.5,accel=(0,0,1.3))
        self.advance(1.)
        self.mapping.chord_index=3
        self.assertEqual(self.mapping.chord_name,'Dm')
        self.assertEqual(self.mapping.harmony,(50,53,57))

    def test_leg_step_uses_selected_root_and_fifth(self):
        self.advance(.5,accel=(0,0,1.3))
        self.advance(1.)
        leg=self.mapping.styles['SL']
        leg.step_until=leg.footwork_until=self.now+.15
        state=self.mapping.tick(self.now)
        self.assertTrue({38,50,53,57}.issubset(state['notes']))
        self.assertNotIn(36,state['notes'])

    def test_buttons_are_ignored_and_right_motion_plays_with_selected_chord(self):
        self.advance(.5,accel=(0,0,1.3))
        self.advance(1.2)
        self.assertFalse(self.advance(.02,role='RH',buttons=9)['playing'])
        state=self.advance(.7,role='RH',accel=(0,0,1.3))
        self.assertTrue({50,53,57}.issubset(state['notes']))
        self.assertTrue(any(n>=60 for n in state['notes']))
        self.assertEqual(self.mapping.chord_name,'Dm')

    def test_pause_and_disconnect_silence_preview_without_forgetting_chord(self):
        self.advance(.5,accel=(0,0,1.3))
        self.mapping.pause()
        self.assertFalse(self.mapping.tick(self.now)['playing'])
        self.assertEqual(self.mapping.chord_name,'Dm')
        self.mapping.enabled=True
        self.advance(1.2)
        self.advance(.5,accel=(0,0,1.3))
        self.mapping.unavailable('LH')
        self.assertFalse(self.mapping.tick(self.now)['playing'])
        self.assertEqual(self.mapping.chord_name,'Em')


if __name__=='__main__':
    unittest.main()
