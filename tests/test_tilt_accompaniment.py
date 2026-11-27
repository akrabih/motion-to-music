import unittest

from motion_music.sticks.accompaniment import AccompanimentGuide


class AccompanimentTests(unittest.TestCase):
    def test_guide_follows_releases_and_retriggers_repeated_note(self):
        guide = AccompanimentGuide()
        self.assertFalse(guide.state(0, 80)['playing'])
        guide.play(67, 1.0)
        self.assertEqual(guide.state(1.02, 80)['notes'], [55, 67])
        guide.play(64, 1.1)
        self.assertEqual(guide.state(1.12, 80)['notes'], [64])
        guide.play(64, 1.2)
        self.assertEqual(guide.state(1.22, 80)['notes'], [])
        self.assertEqual(guide.state(1.28, 80)['notes'], [64])

    def test_beat_uses_a_recent_melody_pitch_and_expires(self):
        guide = AccompanimentGuide()
        guide.play(67, 1.0)
        self.assertEqual(guide.state(1.1, 100)['notes'], [55, 67])
        self.assertEqual(guide.state(1.27, 100)['notes'], [67])
        self.assertFalse(guide.state(2.21, 100)['playing'])

    def test_beat_tempo_combines_note_spacing_and_left_motion(self):
        guide = AccompanimentGuide()
        for when in (1.0, 1.5, 2.0):
            guide.play(67, when)
        self.assertAlmostEqual(guide.tempo(2.0, 80), 108)
        self.assertGreater(guide.tempo(2.0, 120), guide.tempo(2.0, 80))
        guide.state(2.0, 80)
        self.assertAlmostEqual(guide.next_beat, 2.0 + 60 / 108)
        self.assertEqual(guide.tempo(3.3, 90), 90)

    def test_clear_silences_all_guidance(self):
        guide = AccompanimentGuide()
        guide.play(67, 1.0)
        guide.state(1.05, 80)
        guide.clear()
        state = guide.state(1.06, 80)
        self.assertEqual(state['notes'], [])
        self.assertFalse(state['playing'])
