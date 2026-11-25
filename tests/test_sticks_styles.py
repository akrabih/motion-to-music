"""Leg gyro twists, footwork accents and wrist phrases through the Jam mapper."""
import math
import unittest
from dataclasses import replace
from helo import MotionPacket
from motion_music.sticks.styles import FourDeviceMapping, DEVICES
from motion_music.sticks.melody import CHORDS


def packet(role, yaw=0, foot=0, mount=(0,0,1)):
    g=mount
    return MotionPacket(*(v*(1+foot) for v in g),*(v*yaw for v in g),0,
                        2,0 if DEVICES[role].endswith('-L') else 1,0,80)


class LegControlTests(unittest.TestCase):
    def setUp(self):
        self.mapping=FourDeviceMapping()
        self.now=0.
        self.history=[]
        self.advance(.8,walking=False)

    def advance(self,seconds,yaw=0,walking=True,right_yaw=None,hand=None,mount=(0,0,1),missing=None,hand_tilt=None):
        for _ in range(round(seconds/.02)):
            self.now+=.02
            for role in DEVICES:
                if role==missing:
                    continue
                if role in ('SL','SR'):
                    phase = self.now*9+(math.pi if role=='SR' else 0)
                    foot = .3*max(0., math.sin(phase))**3 if walking else 0.
                    rate=right_yaw if role=='SR' and right_yaw is not None else yaw
                    value=packet(role,rate,foot,mount)
                else:
                    angle = math.radians((hand_tilt or {}).get(role, 0))
                    value=replace(packet(role, mount=(math.sin(angle), 0., math.cos(angle))), gy=150 if role==hand else 0)
                    if hand==role:
                        value=replace(packet(role),az=1+.35*math.cos((self.now-.8)*2*math.pi/.8))
                self.mapping.feed(role,value,self.now)
            state=self.mapping.tick(self.now)
            self.history.append(state)
        return state

    def test_both_leg_sensors_calibrate_standing_still(self):
        self.assertEqual(set(self.mapping.devices),{'LH','RH','SL','SR'})
        self.assertTrue(all(w.armed for w in self.mapping.styles.values()))

    def test_short_two_leg_twist_changes_style_without_a_step_or_full_turn(self):
        state = self.advance(.4,yaw=120,walking=False)
        self.assertEqual(self.mapping.style_step,1)
        self.assertEqual(self.mapping.chord_index,0)
        self.assertFalse(self.mapping.leg_turns.active)
        self.assertTrue(state['playing'])
        self.assertEqual(state['notes'], list(CHORDS[0][1]))

    def test_single_device_spinning_does_not_trigger_actions(self):
        self.advance(6,yaw=180,right_yaw=0,walking=False)
        self.assertEqual(self.mapping.style_step,0)
        self.assertEqual(self.mapping.chord_index,0)

    def test_footwork_without_turning_does_not_claim_a_floor_orbit(self):
        self.advance(6)
        self.assertTrue(self.mapping.leg_turns.active)
        self.assertEqual(self.mapping.style_step,0)
        self.assertEqual(self.mapping.chord_index,0)

    def test_coordinated_turning_steps_advance_harmony_and_style(self):
        self.advance(1)
        self.advance(4,yaw=120)
        self.advance(1)
        self.assertEqual(self.mapping.style_step,1)
        self.assertEqual(self.mapping.chord_index,1)  # Five quarter turns = Am.

    def test_reverse_body_turn_also_advances_musical_structure(self):
        self.advance(1)
        self.advance(4,yaw=-120)
        self.advance(1)
        self.assertEqual(self.mapping.style_step,1)
        self.assertEqual(self.mapping.chord_index,1)

    def test_staggered_pivots_can_form_one_twist(self):
        self.advance(.3, yaw=150, right_yaw=0, walking=False)
        self.advance(.3, yaw=0, right_yaw=150, walking=False)
        self.assertEqual(self.mapping.style_step, 1)

    def test_continuous_spin_and_immediate_unwind_only_change_style_once(self):
        self.advance(3, yaw=150, walking=False)
        self.advance(.4, yaw=-150, walking=False)
        self.assertEqual(self.mapping.style_step, 1)
        self.advance(1.3, walking=False)
        self.advance(.4, yaw=-120, walking=False)
        self.assertEqual(self.mapping.style_step, 2)

    def test_unrelated_pivots_and_small_jitter_do_not_change_style(self):
        self.advance(.4,yaw=150,right_yaw=0,walking=False)
        self.advance(.9,walking=False)
        self.advance(.4,yaw=0,right_yaw=150,walking=False)
        self.assertEqual(self.mapping.style_step, 0)
        self.advance(.9,walking=False)
        for _ in range(8):
            self.advance(.1,yaw=70,walking=False)
            self.advance(.1,yaw=-70,walking=False)
        self.assertEqual(self.mapping.style_step, 0)

    def test_mirrored_twist_changes_style_but_does_not_advance_harmony(self):
        self.advance(.4,yaw=120,right_yaw=-120)
        self.assertEqual(self.mapping.style_step,1)
        self.assertEqual(self.mapping.chord_index,0)

    def test_pause_and_missing_sensor_reset_turn_progress(self):
        self.advance(1)
        self.advance(.2,yaw=90)
        self.assertGreater(min(self.mapping.leg_turns.leg_degrees),10)
        self.mapping.pause()
        self.mapping.tick(self.now+.01)
        self.assertEqual(self.mapping.leg_turns.leg_degrees,[0.,0.])
        self.mapping.enabled=True
        self.advance(.8,walking=False)
        self.advance(1)
        self.mapping.unavailable('SL')
        self.advance(4,yaw=120,missing='SL')
        self.assertEqual(self.mapping.style_step,0)

    def test_stale_or_gapped_leg_input_cannot_finish_a_turn(self):
        self.advance(1)
        self.advance(.2,yaw=90)
        self.mapping.tick(self.now+.3)
        self.assertEqual(self.mapping.leg_turns.leg_degrees,[0.,0.])
        self.now+=.4
        self.advance(.1,yaw=120)
        self.assertFalse(self.mapping.styles['SR'].ready)
        self.assertEqual(self.mapping.style_step,0)

    def test_bad_role_nan_or_out_of_range_input_disables_leg_control(self):
        self.mapping.feed('SL',packet('SR'),self.now+.02)
        self.assertFalse(self.mapping.styles['SL'].ready)
        self.mapping.feed('SR',replace(packet('SR'),gx=float('nan')),self.now+.02)
        self.assertFalse(self.mapping.styles['SR'].ready)
        self.advance(.8,walking=False)
        self.advance(.1,yaw=50000)
        self.assertFalse(self.mapping.styles['SL'].ready)
        self.assertEqual(self.mapping.style_step,0)

    def test_hand_melody_continues_without_leg_sensors(self):
        self.mapping.unavailable('SL')
        self.mapping.unavailable('SR')
        for _ in range(200):
            self.now+=.02
            self.mapping.feed('LH',packet('LH'),self.now)
            strength=.35*math.cos((self.now-.8)*2*math.pi/.8)
            self.mapping.feed('RH',replace(packet('RH'),az=1+strength),self.now)
            self.history.append(self.mapping.tick(self.now))
        self.assertGreater(self.mapping.melody.attacks,0)
        self.assertTrue(any(any(n>=60 for n in s['notes']) for s in self.history))
        self.assertEqual(self.mapping.style_step,0)

    def test_footwork_alone_sounds_harmony_and_releases_at_rest(self):
        state=self.advance(6)
        self.assertTrue(state['playing'])
        self.assertTrue(set(CHORDS[0][1]).issubset(state['notes']))
        self.assertGreater(state['volume'], -29.)
        self.assertEqual(self.mapping.melody.attacks,0)
        accents = {(36 in state['notes'], 43 in state['notes']) for state in self.history}
        self.assertIn((True, False), accents)
        self.assertIn((False, True), accents)
        self.assertIn((False, False), accents)
        state=self.advance(2,walking=False)
        self.assertFalse(state['playing'])
        self.assertEqual(state['notes'], [])

    def test_sensor_mount_orientation_does_not_change_vertical_turn_detection(self):
        self.advance(1)
        self.advance(4,yaw=120)
        self.advance(1)
        expected=(self.mapping.style_step,self.mapping.chord_index,self.mapping.leg_turns.chord_degrees)
        self.mapping=FourDeviceMapping()
        self.now=0
        mount=(.6,0,.8)
        self.advance(.8,walking=False,mount=mount)
        self.advance(1,mount=mount)
        self.advance(4,yaw=120,mount=mount)
        self.advance(1,mount=mount)
        actual=(self.mapping.style_step,self.mapping.chord_index,self.mapping.leg_turns.chord_degrees)
        for a,b in zip(actual,expected):
            self.assertAlmostEqual(a,b,places=4)

    def test_leg_turn_harmony_is_used_by_right_hand_melody(self):
        self.advance(1,hand='RH')
        self.advance(4,yaw=120,hand='RH')
        state=self.advance(1,hand='RH')
        self.assertEqual(self.mapping.chord_index,1)
        allowed={0,2,4,5,7,9,11}  # Fixed C-major melody, independent of chord.
        self.assertTrue(all(n%12 in allowed for n in state['notes']))
        self.assertTrue(set(CHORDS[1][1])<=set(state['notes']))

    def test_right_wrist_does_not_change_leg_harmony_or_style(self):
        self.advance(.6, walking=False, hand='RH')
        state=next(s for s in reversed(self.history) if s['playing'])
        self.assertTrue(state['playing'])
        self.assertIn(len(state['notes']), (1,2,3))
        self.assertEqual(self.mapping.chord_index, 0)
        self.assertEqual(self.mapping.style_step, 0)

    def test_still_hand_pose_does_not_repeat_chords(self):
        self.advance(.6, walking=False, hand_tilt={'LH':65})
        chord = self.mapping.chord_index
        state = self.advance(3, walking=False, hand_tilt={'LH':65})
        self.assertEqual(self.mapping.chord_index, chord)
        self.assertFalse(state['playing'])

    def test_left_blue_button_has_no_musical_effect(self):
        self.advance(.4,walking=False)
        self.now+=.02
        self.mapping.feed('LH',replace(packet('LH'),buttons=9),self.now)
        state=self.mapping.tick(self.now)
        self.assertEqual(self.mapping.chord_index,0)
        self.assertIsNone(self.mapping.manual_chord)
        self.assertEqual(self.mapping.style_step,0)
        self.assertEqual(state['notes'],[])


if __name__=='__main__':
    unittest.main()
