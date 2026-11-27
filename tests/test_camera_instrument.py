"""Test camera gestures through the same mapping sent to native Jam."""
import unittest

from motion_music.camera.instrument import CameraInstrument, Hand
from motion_music.camera.jam import demo_hands
from motion_music.camera.vision import hand_from_points


class CameraInstrumentTests(unittest.TestCase):
    def setUp(self):
        self.instrument = CameraInstrument()
        self.now = 0.

    def frames(self, left=None, right=None, count=10):
        hands = {side: hand for side, hand in (('Left', left), ('Right', right)) if hand is not None}
        for _ in range(count):
            self.now += .02
            self.instrument.observe(hands, self.now)
            state = self.instrument.tick(self.now)
        return state

    def test_right_pitch_tracks_height_while_pinched(self):
        self.assertEqual(self.frames(right=Hand(.7, .73, .7))['notes'], [])
        self.assertEqual(self.frames(right=Hand(.7, .73, .15))['notes'], [48, 52, 55, 60])
        higher = self.frames(right=Hand(.7, .24, .15), count=18)
        self.assertEqual(higher['notes'], [48, 52, 55, 72])
        released = self.frames(right=Hand(.7, .24, .7))
        self.assertEqual(released['notes'], [])
        self.assertTrue(released['playing'])
        silent = self.frames(count=40)
        self.assertFalse(silent['playing'])

    def test_left_selects_chord_only_on_new_pinch(self):
        self.frames(left=Hand(.26, .5, .7))
        audition = self.frames(left=Hand(.26, .5, .15))
        self.assertEqual(audition['notes'], [45, 48, 52])
        self.frames(left=Hand(.52, .5, .15), count=25)
        self.assertEqual(self.instrument.chord, 1)
        self.frames(left=Hand(.52, .5, .7), count=12)
        self.assertEqual(self.frames(left=Hand(.52, .5, .15))['notes'], [43, 47, 50])

    def test_lost_hand_releases_and_must_open_before_retriggering(self):
        self.frames(right=Hand(.8, .73, .7))
        self.frames(right=Hand(.8, .73, .15))
        fade = self.frames(count=15)
        self.assertTrue(fade['playing'])
        self.assertEqual(fade['notes'], [])
        self.assertLess(fade['volume'], -22)
        self.assertEqual(self.frames(right=Hand(.8, .73, .15))['notes'], [])
        self.frames(right=Hand(.8, .73, .7))
        self.assertTrue(self.frames(right=Hand(.8, .73, .15))['notes'])
        self.instrument.set_enabled(False)
        self.assertFalse(self.instrument.tick(self.now)['playing'])

    def test_pinch_distance_is_independent_of_hand_scale(self):
        points = [(.4, .5)] * 21
        points[9] = (.4, .3)
        points[4] = (.40, .40)
        points[8] = (.44, .40)
        hand = hand_from_points(points, 1.5)
        scaled = hand_from_points([(x * .5, y * .5) for x, y in points], 1.5)
        self.assertAlmostEqual(hand.pinch, .3)
        self.assertAlmostEqual(hand.pinch, scaled.pinch)

    def test_demo_exercises_chord_and_melody_changes(self):
        seen = set()
        for frame in range(410):
            now = frame * .02
            self.instrument.observe(demo_hands(now), now)
            seen.add(tuple(self.instrument.tick(now)['notes']))
        self.assertIn((45, 48, 52), seen)
        self.assertIn((45, 48, 52, 72), seen)
        self.assertGreater(len(seen), 5)
