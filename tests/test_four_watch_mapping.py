"""Jam's four independent sideways controls, calibration and loss handling."""
import math
import unittest

from helo import MotionPacket
from motion_music.four_watch.mapping import FourWatchMapping, WATCHES, SCALE


def packet(role, roll=0, pitch=0):
    return MotionPacket(math.sin(roll) * math.cos(pitch), -math.sin(pitch),
                        math.cos(roll) * math.cos(pitch), 0, 0, 0, 1000,
                        2, 0 if WATCHES[role].endswith('-L') else 1, 0, 70)


class MappingTests(unittest.TestCase):
    def setUp(self):
        self.mapping = FourWatchMapping()
        self.now = 0
        self.pose = {r: (0, 0) for r in WATCHES}
        self.advance(1.8)

    def advance(self, seconds):
        state = None
        for _ in range(round(seconds / 0.02)):
            self.now += 0.02
            for role, pose in self.pose.items():
                self.mapping.feed(role, packet(role, *pose), self.now)
            state = self.mapping.tick(self.now)
        return state

    def test_unique_names_and_calibration(self):
        self.assertEqual(len(set(WATCHES.values())), 4)
        self.assertTrue(all(l.ready and l.armed for l in self.mapping.limbs.values()))

    def test_01_r_steps_piano_right_up_left_down_without_forward_tilt(self):
        self.pose['RH'] = (0.6, 0)
        self.advance(0.24)
        self.assertEqual(self.mapping.limbs['RH'].index, 1)
        self.assertEqual(self.mapping.limbs['RH'].held, (62,))
        self.pose['RH'] = (0, 0)
        self.advance(0.5)
        self.assertFalse(self.mapping.limbs['RH'].held)
        self.pose['RH'] = (-0.6, 0)
        self.advance(0.24)
        self.assertEqual(self.mapping.limbs['RH'].index, 0)
        self.assertEqual(self.mapping.limbs['RH'].held, (60,))

    def test_piano_repeat_is_bounded_and_notes_release(self):
        self.pose['RH'] = (0.8, 0)
        self.advance(6)
        self.assertEqual(self.mapping.limbs['RH'].index, len(SCALE) - 1)
        self.pose['RH'] = (-0.8, 0)
        self.advance(6)
        self.assertEqual(self.mapping.limbs['RH'].index, 0)
        self.pose['RH'] = (0, 0)
        self.assertEqual(self.advance(0.8)['notes'], [])

    def test_00_r_volume_changes_and_other_controls_stay_fixed(self):
        self.pose['RF'] = (0.6, 0)
        self.advance(1)
        self.assertGreater(self.mapping.volume, -12)
        self.assertEqual(self.mapping.guidance, 2.5)
        self.assertEqual(self.mapping.style_step, 0)
        self.assertFalse(self.mapping.limbs['RH'].held)
        before = self.mapping.volume
        self.pose['RF'] = (-0.6, 0)
        self.advance(1)
        self.assertLess(self.mapping.volume, before)

    def test_volume_and_notes_strength_bounds(self):
        self.pose['RF'] = self.pose['LF'] = (0.9, 0)
        self.advance(15)
        self.assertEqual(self.mapping.volume, 0)
        self.assertEqual(self.mapping.guidance, 5)
        self.pose['RF'] = self.pose['LF'] = (-0.9, 0)
        self.advance(20)
        self.assertEqual(self.mapping.volume, -60)
        self.assertEqual(self.mapping.guidance, 0)

    def test_00_l_controls_notes_strength_and_does_not_play_chords(self):
        self.pose['LF'] = (0.6, 0)
        state = self.advance(1)
        self.assertGreater(self.mapping.guidance, 2.5)
        self.assertEqual(state['notes'], [])
        before = self.mapping.guidance
        self.pose['LF'] = (-0.6, 0)
        self.advance(1)
        self.assertLess(self.mapping.guidance, before)

    def test_01_l_style_steps_use_repeat_delay_and_reverse(self):
        self.pose['LH'] = (0.6, 0)
        self.advance(0.3)
        self.assertEqual(self.mapping.style_step, 1)
        self.advance(0.3)
        self.assertEqual(self.mapping.style_step, 1)
        self.advance(0.6)
        self.assertEqual(self.mapping.style_step, 2)
        self.pose['LH'] = (-0.6, 0)
        self.advance(0.4)
        self.assertEqual(self.mapping.style_step, 1)

    def test_neutral_holds_sliders_and_style(self):
        self.pose['RF'] = self.pose['LF'] = self.pose['LH'] = (0.6, 0)
        self.advance(1)
        self.pose = {r: (0, 0) for r in WATCHES}
        self.advance(1)
        before = self.mapping.volume, self.mapping.guidance, self.mapping.style_step
        self.advance(2)
        self.assertEqual((self.mapping.volume, self.mapping.guidance, self.mapping.style_step), before)

    def test_forward_tilt_does_not_control_anything(self):
        self.pose = {r: (0, 0.6) for r in WATCHES}
        state = self.advance(1)
        self.assertEqual(state['notes'], [])
        self.assertEqual(self.mapping.style_step, 0)
        self.assertEqual(self.mapping.volume, -12)
        self.assertEqual(self.mapping.guidance, 2.5)

    def test_manual_slider_sync_only_when_watch_neutral(self):
        self.mapping.sync_controls({'volume': -25, 'guidance': 4})
        self.assertEqual(self.mapping.volume, -25)
        self.assertEqual(self.mapping.guidance, 4)
        self.pose['RF'] = (0.6, 0)
        self.advance(0.4)
        before = self.mapping.volume
        self.mapping.sync_controls({'volume': -50, 'guidance': 1})
        self.assertEqual(self.mapping.volume, before)
        self.assertEqual(self.mapping.guidance, 1)

    def test_stale_piano_releases_and_volume_watch_continues(self):
        self.pose['RH'] = self.pose['RF'] = (0.6, 0)
        self.advance(0.24)
        self.assertTrue(self.mapping.limbs['RH'].held)
        self.pose.pop('RH')
        before = self.mapping.volume
        state = self.advance(1)
        self.assertFalse(self.mapping.limbs['RH'].ready)
        self.assertEqual(state['notes'], [])
        self.assertGreater(self.mapping.volume, before)

    def test_pause_and_resume_need_neutral(self):
        self.pose['RH'] = self.pose['RF'] = (0.6, 0)
        self.advance(0.4)
        self.mapping.pause()
        before = self.mapping.volume
        self.assertFalse(self.advance(0.5)['playing'])
        self.mapping.enabled = True
        self.assertEqual(self.advance(0.5)['notes'], [])
        self.assertEqual(self.mapping.volume, before)
        self.pose = {r: (0, 0) for r in WATCHES}
        self.advance(0.6)
        self.pose['RH'] = (0.6, 0)
        self.advance(0.24)
        self.assertTrue(self.mapping.limbs['RH'].held)

    def test_wrong_role_is_rejected(self):
        self.mapping.feed('RH', packet('LH'), self.now + 0.01)
        self.assertFalse(self.mapping.limbs['RH'].ready)
        self.assertIn('Wrong firmware', self.mapping.limbs['RH'].status)

    def test_reconnect_calibrates_without_automatic_note(self):
        self.mapping.unavailable('RH')
        self.pose['RH'] = (0.6, 0)
        self.advance(2)
        self.assertFalse(self.mapping.limbs['RH'].held)

    def test_moving_calibration_stays_silent(self):
        self.mapping.calibrate('RH', self.now)
        for i in range(100):
            self.now += 0.02
            self.mapping.feed('RH', packet('RH', (-1 if i % 2 else 1), 0.6), self.now)
        self.assertFalse(self.mapping.limbs['RH'].ready)
        self.assertFalse(self.mapping.limbs['RH'].held)
        self.assertIn('stillness', self.mapping.limbs['RH'].status)


if __name__ == '__main__':
    unittest.main()
