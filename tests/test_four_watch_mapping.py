"""Exercise real mapping rules, dropped streams and shared MIDI note ownership."""
import math
import unittest

from helo import MotionPacket
from motion_music.four_watch.mapping import FourWatchMapping, WATCHES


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

    def test_unique_device_names_and_roles(self):
        self.assertEqual(len(set(WATCHES.values())), 4)
        self.assertTrue(all(l.ready for l in self.mapping.limbs.values()))

    def test_note_locks_until_return_to_neutral(self):
        self.pose['RH'] = (-0.65, 0)
        self.advance(0.7)
        selected = self.mapping.selection_label('RH')
        self.pose['RH'] = (-0.65, 0.55)
        self.advance(0.5)
        held = self.mapping.limbs['RH'].held
        self.assertEqual(len(held), 1)
        self.pose['RH'] = (0.65, 0.55)
        self.advance(0.8)
        self.assertEqual(self.mapping.limbs['RH'].held, held)
        self.assertEqual(self.mapping.selection_label('RH'), selected)
        self.pose['RH'] = (0.65, 0)
        self.advance(0.8)
        self.assertFalse(self.mapping.limbs['RH'].held)
        self.assertNotEqual(self.mapping.selection_label('RH'), selected)

    def test_chord_locks_until_release(self):
        self.pose['LF'] = (-0.6, 0)
        self.advance(0.7)
        self.pose['LF'] = (-0.6, 0.55)
        self.advance(0.5)
        chord = self.mapping.limbs['LF'].held
        self.assertEqual(len(chord), 3)
        self.pose['LF'] = (0.65, 0.55)
        self.advance(0.8)
        self.assertEqual(self.mapping.limbs['LF'].held, chord)
        self.pose['LF'] = (0.65, 0)
        self.advance(0.8)
        self.assertFalse(self.mapping.limbs['LF'].held)

    def test_joystick_axes_neutral_hold_and_bounds(self):
        self.pose['LH'] = (0.6, 0.5)
        self.advance(1)
        self.assertGreater(self.mapping.x, 0.5)
        self.assertLess(self.mapping.y, 0.5)
        self.pose['LH'] = (0, 0)
        self.advance(1)
        before = (self.mapping.x, self.mapping.y)
        self.advance(1)
        self.assertEqual((self.mapping.x, self.mapping.y), before)
        self.pose['LH'] = (1, 0.7)
        self.advance(10)
        self.assertEqual(self.mapping.x, 1)
        self.assertEqual(self.mapping.y, 0)

    def test_right_leg_guidance_smooth_bounded_and_sideways_unused(self):
        self.pose['RF'] = (0, 0.6)
        self.advance(1)
        self.assertGreater(self.mapping.guidance, 3.5)
        self.pose['RF'] = (0, -0.6)
        self.advance(1)
        self.assertLess(self.mapping.guidance, 1.5)
        self.pose['RF'] = (0.6, 0)
        self.advance(2)
        self.assertAlmostEqual(self.mapping.guidance, 2.5, places=2)

    def test_stale_note_releases_without_silencing_other_limb(self):
        self.pose['RH'] = self.pose['LF'] = (0, 0.55)
        self.advance(0.5)
        self.assertTrue(self.mapping.limbs['RH'].held)
        chord = self.mapping.limbs['LF'].held
        self.pose.pop('RH')
        state = self.advance(1)
        self.assertFalse(self.mapping.limbs['RH'].ready)
        self.assertFalse(self.mapping.limbs['RH'].held)
        self.assertEqual(state['notes'], list(chord))

    def test_pause_requires_neutral_before_retrigger(self):
        self.pose['RH'] = (0, 0.55)
        self.advance(0.5)
        self.mapping.pause()
        self.mapping.enabled = True
        self.advance(0.5)
        self.assertFalse(self.mapping.limbs['RH'].held)
        self.pose['RH'] = (0, 0)
        self.advance(0.5)
        self.pose['RH'] = (0, 0.55)
        self.advance(0.5)
        self.assertTrue(self.mapping.limbs['RH'].held)

    def test_overlapping_note_held_until_both_parts_release(self):
        # The native engine has note-level ownership, not separate MIDI channels.
        self.mapping.limbs['RH'].held = (60,)
        self.mapping.limbs['LF'].held = (53, 57, 60)
        self.assertEqual(self.mapping.tick(self.now)['notes'], [53, 57, 60])
        self.mapping.limbs['RH'].release()
        self.assertIn(60, self.mapping.tick(self.now)['notes'])
        self.mapping.limbs['LF'].release()
        self.assertEqual(self.mapping.tick(self.now)['notes'], [])

    def test_wrong_role_is_not_used(self):
        wrong = packet('LH')
        self.mapping.feed('RH', wrong, self.now + 0.01)
        self.assertFalse(self.mapping.limbs['RH'].ready)
        self.assertIn('Wrong firmware', self.mapping.limbs['RH'].status)

    def test_reconnect_recalibrates_without_retrigger(self):
        self.mapping.unavailable('RH')
        self.pose['RH'] = (0, 0.55)
        self.advance(2)
        self.assertFalse(self.mapping.limbs['RH'].held)

    def test_calibration_failure_keeps_watch_silent(self):
        self.mapping.calibrate('RH', self.now)
        for i in range(100):
            self.now += 0.02
            self.mapping.feed('RH', packet('RH', (-1 if i % 2 else 1), 0.6), self.now)
        limb = self.mapping.limbs['RH']
        self.assertFalse(limb.ready)
        self.assertFalse(limb.held)
        self.assertIn('stillness', limb.status)


if __name__ == '__main__':
    unittest.main()
