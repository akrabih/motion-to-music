"""Six-axis dance gestures, filtering and independent connection safety."""
import math
import unittest
from dataclasses import replace

from helo import MotionPacket
from motion_music.sticks.mapping import StickMapping, STICKS
from motion_music.sticks.motion import HandMotion


def packet(role='RH', **values):
    return replace(MotionPacket(0, 0, 1, 0, 0, 0, 0, 2,
                               0 if role == 'LH' else 1, 0, 70), **values)


class MappingTests(unittest.TestCase):
    def setUp(self):
        self.mapping = StickMapping()
        self.now = 0.
        self.history = []
        self.advance(.5)

    def advance(self, seconds, right=None, left=None):
        for _ in range(round(seconds/.02)):
            self.now += .02
            for role, fn in (('LH', left), ('RH', right)):
                self.mapping.feed(role, fn(self.now) if fn else packet(role), self.now)
            state = self.mapping.tick(self.now)
            self.history.append(state)
        return state

    def wave(self, t, role='RH'):
        return packet(role, gz=140*math.sin(t*2))

    def test_stillness_is_silent_and_no_notes_ever(self):
        self.advance(3)
        self.assertTrue(all(h.armed for h in self.mapping.limbs.values()))
        self.assertTrue(all(not s['playing'] and not s['notes'] for s in self.history))
        self.advance(3, right=self.wave)
        self.assertTrue(any(s['playing'] for s in self.history))
        self.assertTrue(all(s['notes'] == [] for s in self.history))

    def test_either_sensor_has_identical_musical_effect(self):
        self.advance(3, right=self.wave)
        expected = [(s['volume'], s['chaos'], s['playing']) for s in self.history]
        self.setUp()
        self.advance(3, left=lambda t: self.wave(t, 'LH'))
        self.assertEqual(expected, [(s['volume'], s['chaos'], s['playing']) for s in self.history])

    def test_motion_fades_then_stops(self):
        self.advance(3, right=self.wave)
        loud = self.mapping.volume
        state = self.advance(4)
        self.assertLess(state['volume'], loud-15)
        self.assertFalse(state['playing'])

    def test_translation_without_twisting_works(self):
        state = self.advance(3, right=lambda t: packet(ax=.3*math.sin(t*3)))
        self.assertTrue(state['playing'])
        self.assertGreater(self.mapping.energy, .08)

    def test_noise_and_single_impulse_do_not_start_music(self):
        self.advance(2, right=lambda t: packet(ax=.008*math.sin(t*40), gz=.8))
        self.advance(.02, right=lambda t: packet(ax=2, gz=300))
        self.advance(2)
        self.assertFalse(any(s['playing'] for s in self.history))

    def test_constant_activity_is_continuous_without_note_triggers(self):
        self.advance(3, right=lambda t: packet(gz=110))
        self.assertTrue(self.history[-1]['playing'])
        self.assertTrue(all(s['notes'] == [] for s in self.history))
        volumes = [s['volume'] for s in self.history[-25:]]
        self.assertLess(max(volumes)-min(volumes), 1)

    def test_pause_and_disconnect_silence(self):
        self.advance(2, right=self.wave)
        self.mapping.pause()
        state = self.mapping.tick(self.now)
        self.assertFalse(state['playing'])
        self.assertEqual(state['volume'], -60)
        self.mapping.enabled = True
        self.advance(.5)
        self.assertFalse(self.history[-1]['playing'])
        self.advance(2, right=self.wave)
        state = self.mapping.tick(self.now+1)
        self.assertFalse(state['playing'])
        self.assertEqual(state['volume'], -60)

    def test_disconnect_cannot_boost_remaining_sensor(self):
        self.advance(2, right=self.wave)
        energy = self.mapping.energy
        self.mapping.unavailable('LH')
        self.mapping.tick(self.now+.02)
        self.assertLessEqual(self.mapping.energy, energy+.01)
        self.assertTrue(self.mapping.limbs['RH'].armed)

    def test_gap_invalid_data_and_role_require_calibration(self):
        self.mapping.feed('RH', packet(gz=110), self.now+.2)
        self.assertFalse(self.mapping.limbs['RH'].ready)
        self.mapping.feed('LH', packet('LH', gx=float('nan')), self.now+.02)
        self.assertFalse(self.mapping.limbs['LH'].ready)
        self.mapping.feed('RH', packet('LH'), self.now+.3)
        self.assertFalse(self.mapping.limbs['RH'].ready)

    def test_bounds_and_zero_note_constraints(self):
        self.mapping.sync_controls({'guidance': 1.25, 'volume': 0, 'chaos': 1})
        self.advance(4, right=self.wave)
        self.assertTrue(all(-60 <= s['volume'] <= -10 for s in self.history))
        self.assertTrue(all(.1 <= s['chaos'] <= .45 for s in self.history))
        self.assertTrue(all(s['volume_active'] and s['guidance_active'] for s in self.history))
        self.assertEqual(self.mapping.guidance, 0.)

    def test_pose_is_not_a_command(self):
        self.advance(3, right=lambda t: packet(ax=.5, az=math.sqrt(.75)))
        self.assertTrue(all(s['notes'] == [] for s in self.history))
        self.assertEqual(self.mapping.style_step, 0)


class FusionTests(unittest.TestCase):
    def test_known_rotation_tracks_gravity_without_false_translation(self):
        m = HandMotion()
        for i in range(26):
            m.update(packet(), i*.02)
        for i in range(1, 51):
            angle = math.radians(60)*i*.02
            m.update(packet(ax=math.sin(angle), az=math.cos(angle), gy=-60), .5+i*.02)
        self.assertAlmostEqual(m.roll, math.radians(60), delta=.1)
        self.assertLess(m.linear, .03)
        self.assertGreater(m.energy, .15)

    def test_linear_acceleration_does_not_immediately_become_tilt(self):
        m = HandMotion()
        for i in range(26):
            m.update(packet(), i*.02)
        for i in range(1, 11):
            m.update(packet(ax=.7), .5+i*.02)
        self.assertLess(abs(m.roll), .03)
        self.assertGreater(m.linear, .6)

    def test_stationary_bias_is_removed(self):
        m = HandMotion()
        for i in range(200):
            m.update(packet(gx=2, gy=-1, gz=3), i*.02)
        self.assertTrue(m.calibrated)
        self.assertEqual(m.bias, (2, -1, 3))
        self.assertAlmostEqual(m.rotation, 0.)
        self.assertLess(m.energy, .01)


if __name__ == '__main__':
    unittest.main()
