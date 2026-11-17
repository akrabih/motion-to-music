"""Conductor performance: independent feet, coherent melody, bounded expression."""
import math
import unittest
from dataclasses import replace
from helo import MotionPacket
from motion_music.four_watch.mapping import FourWatchMapping, WATCHES, CHORDS


def packet(role, roll=0, pitch=0, magnitude=1):
    return MotionPacket(magnitude * math.sin(roll) * math.cos(pitch), -magnitude * math.sin(pitch),
                        magnitude * math.cos(roll) * math.cos(pitch), 0, 0, 0, 1000,
                        2, 0 if WATCHES[role].endswith('-L') else 1, 0, 70)


class MappingTests(unittest.TestCase):
    def setUp(self):
        self.mapping = FourWatchMapping()
        self.now = 0
        self.history = []
        self.advance(.3)

    def advance(self, seconds, magnitudes=None, waves=False):
        for _ in range(round(seconds / .02)):
            self.now += .02
            for role in WATCHES:
                value = packet(role, magnitude=(magnitudes or {}).get(role, 1))
                if waves and role in ('LH', 'RH'):
                    value = replace(value, ax=.8 * math.sin(self.now * 9))
                self.mapping.feed(role, value, self.now)
            state = self.mapping.tick(self.now)
            self.history.append(state)
        return state

    def strike(self, role, peak=1.6):
        self.advance(.02, {role: peak})
        return self.advance(.12)

    def test_left_foot_changes_style_only_once_per_landing(self):
        for count in range(1, 4):
            state = self.strike('LF')
            self.assertEqual(state['style_step'], count)
            self.assertEqual(state['notes'], [])
            self.advance(.4)
        self.assertEqual(self.mapping.chord_index, -1)

    def test_right_foot_cycles_harmony_independent_of_impact_strength(self):
        for i in range(6):
            state = self.strike('RF', 1.5 if i % 2 else 4)
            self.assertEqual(tuple(state['notes']), CHORDS[i % 4][1])
            self.assertEqual(state['style_step'], 0)
            self.advance(.4)

    def test_chord_stays_held_until_next_step(self):
        self.strike('RF')
        self.assertEqual(tuple(self.advance(.6)['notes']), CHORDS[0][1])
        self.assertEqual(tuple(self.strike('RF')['notes']), CHORDS[1][1])

    def test_both_landings_are_independent_without_jump_interception(self):
        self.advance(.12, {'LF': .6, 'RF': .6})
        self.advance(.02, {'LF': 1.7, 'RF': 1.7})
        state = self.advance(.14)
        self.assertEqual(state['style_step'], 1)
        self.assertEqual(tuple(state['notes']), CHORDS[0][1])

    def test_bounce_and_constant_acceleration_do_not_repeat(self):
        self.strike('LF')
        self.advance(.02, {'LF': 3})
        self.advance(.8, {'LF': 3})
        self.assertEqual(self.mapping.style_step, 1)

    def test_slow_acceleration_ramp_and_noise_do_not_trigger(self):
        self.advance(.2, {'LF': 1.15, 'RF': 1.15})
        for i in range(100):
            self.advance(.02, {'LF': 1 + i * .015})
        self.assertEqual(self.mapping.style_step, 0)
        self.assertEqual(self.mapping.chord_index, -1)

    def test_waves_produce_separate_melody_attacks_in_current_chord(self):
        for i in range(4):
            self.strike('RF')
            self.advance(.4)
            start = len(self.history)
            self.advance(1.4, waves=True)
            allowed = set(self.mapping.melody_notes())
            chord = set(CHORDS[i][1])
            for state in self.history[start:]:
                self.assertTrue(set(state['notes']).issubset(allowed | chord))
            self.assertGreater(self.mapping.limbs['RH'].strikes, i + 1)

    def test_hands_stop_melody_when_still(self):
        self.advance(1.2, waves=True)
        self.assertTrue(any(s['notes'] for s in self.history))
        self.assertEqual(self.advance(1.2)['notes'], [])
        attacks = self.mapping.limbs['RH'].strikes
        self.advance(.6)
        self.assertEqual(self.mapping.limbs['RH'].strikes, attacks)

    def test_left_hand_expression_is_bounded_and_returns_gently(self):
        self.advance(1.2, waves=True)
        high = self.mapping.guidance
        self.assertGreater(high, 2.5)
        self.assertLessEqual(high, 4)
        self.assertFalse(self.history[-1]['chaos_active'])
        self.assertFalse(self.history[-1]['volume_active'])
        self.advance(2)
        self.assertAlmostEqual(self.mapping.guidance, 2.5, places=2)

    def test_pause_clears_held_chord_and_pending_landing(self):
        self.strike('RF')
        self.advance(.02, {'LF': 2})
        self.mapping.pause()
        self.assertEqual(self.advance(.3)['notes'], [])
        self.mapping.enabled = True
        self.assertEqual(self.advance(.2)['notes'], [])
        self.assertEqual(self.mapping.style_step, 0)

    def test_foot_inputs_never_depend_on_failed_angle_calibration(self):
        for role in ('LF', 'RF'):
            self.mapping.limbs[role].mapper.calibration_error = 'Needs stillness'
        self.strike('LF')
        self.assertTrue(self.strike('RF')['notes'])
        self.assertEqual(self.mapping.style_step, 1)

    def test_disconnected_foot_releases_held_chord(self):
        self.strike('RF')
        self.mapping.unavailable('RF')
        self.assertEqual(self.mapping.tick(self.now)['notes'], [])

    def test_stale_stream_cannot_change_style_or_hold_notes(self):
        self.strike('RF')
        self.now += 1
        self.assertEqual(self.mapping.tick(self.now)['notes'], [])
        self.assertFalse(self.mapping.limbs['RF'].ready)

    def test_wrong_role_and_nonfinite_packets_are_rejected(self):
        self.mapping.feed('LF', packet('RF'), self.now + .02)
        self.assertFalse(self.mapping.limbs['LF'].ready)
        self.mapping.feed('RF', packet('RF', magnitude=float('nan')), self.now + .02)
        self.assertFalse(self.mapping.limbs['RF'].ready)

    def test_brief_settle_after_reconnect_is_enough(self):
        self.mapping.unavailable('LF')
        self.advance(.14)
        self.strike('LF')
        self.assertEqual(self.mapping.style_step, 1)

    def test_sensitivity_bounds(self):
        self.mapping.set_step_threshold(0)
        self.assertEqual(self.mapping.step_threshold, 1.3)
        self.mapping.set_step_threshold(10)
        self.assertEqual(self.mapping.step_threshold, 3)


if __name__ == '__main__':
    unittest.main()
