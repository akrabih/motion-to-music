"""Verify coordinated gestures and optional leg sensor style changes."""
from dataclasses import replace
import math
import unittest

from motion_music.imu import MotionPacket
from motion_music.camera.body import ANKLES, HIPS, SHOULDERS, WRISTS, BodyInstrument, Pose, demo_pose
from motion_music.camera.controls import CHORDS
from motion_music.camera.leg_styles import LegStyles, demo_legs


class BodyModeTests(unittest.TestCase):
    def test_demo_performs_each_phrase_once(self):
        instrument = BodyInstrument()
        changes = []
        heard = set()
        for frame in range(470):
            now = frame * .02
            instrument.observe(demo_pose(now), now)
            state = instrument.tick(now)
            change = (state['playing'], instrument.chord_index, state['style_step'])
            if not changes or changes[-1] != change:
                changes.append(change)
            chord = instrument.local_notes(now)
            if chord:
                heard.add(chord)
                if state['playing']:
                    self.assertEqual(state['notes'], list(chord))

        self.assertEqual(changes, [
            (False, -1, 0), (True, -1, 0), (True, 0, 0),
            (True, 0, 1), (True, 1, 1), (False, 1, 1),
        ])
        self.assertEqual(heard, {CHORDS[0][1], CHORDS[1][1]})
        self.assertFalse(instrument.local_notes(now))

    def test_practice_advances_only_after_the_cued_movement(self):
        instrument = BodyInstrument(practice=True)
        for frame in range(110):
            now = frame * .02
            instrument.observe(demo_pose(2. + now), now)
        self.assertEqual(instrument.practice.current.action, 'open')
        self.assertEqual(instrument.chord_index, -1)

        changes = []
        for frame in range(470):
            now = 4. + frame * .02
            instrument.observe(demo_pose(frame * .02), now)
            index = instrument.practice.index
            if not changes or changes[-1] != index:
                changes.append(index)
        self.assertEqual(changes, [0, 1, 2, 3, 4, 0])
        self.assertTrue(instrument.practice.completed_phrase)
        self.assertFalse(instrument.tick(now)['playing'])

    def test_pausing_practice_resets_the_cue(self):
        instrument = BodyInstrument(practice=True)
        for frame in range(90):
            now = frame * .02
            instrument.observe(demo_pose(now), now)
        self.assertEqual(instrument.practice.current.action, 'sweep')
        instrument.set_enabled(False)
        self.assertEqual(instrument.practice.current.action, 'open')
        self.assertFalse(instrument.tick(now)['playing'])

    def test_open_requires_an_opening_step_and_both_arms(self):
        standing = demo_pose(0.)
        for missing in (ANKLES, WRISTS, (WRISTS[0],), (WRISTS[1],)):
            instrument = BodyInstrument()
            for frame in range(80):
                now = frame * .02
                pose = demo_pose(now)
                points = list(pose.points)
                for joint in missing:
                    points[joint] = standing.points[joint]
                instrument.observe(replace(pose, points=tuple(points)), now)
                self.assertFalse(instrument.tick(now)['playing'], missing)

    def test_chord_requires_rising_with_both_arms_and_works_without_backing(self):
        for disabled in ((), (WRISTS[0],), (WRISTS[1],), HIPS + SHOULDERS):
            with self.subTest(disabled=disabled):
                instrument = BodyInstrument()
                standing = demo_pose(2.)
                heard = set()
                for frame in range(100):
                    elapsed = 2. + frame * .02
                    pose = demo_pose(elapsed)
                    points = list(pose.points)
                    for joint in disabled:
                        points[joint] = standing.points[joint]
                    now = frame * .02
                    instrument.observe(replace(pose, points=tuple(points)), now)
                    chord = instrument.local_notes(now)
                    if chord:
                        heard.add(chord)
                    self.assertFalse(instrument.tick(now)['playing'])
                self.assertEqual(heard, set() if disabled else {CHORDS[0][1]})

    def test_pause_requires_a_fresh_opening(self):
        instrument = BodyInstrument()
        for frame in range(90):
            now = frame * .02
            instrument.observe(demo_pose(now), now)
        self.assertTrue(instrument.tick(now)['playing'])
        instrument.set_enabled(False)
        self.assertFalse(instrument.tick(now)['playing'])
        instrument.set_enabled(True)
        open_pose = demo_pose(now)
        for frame in range(35):
            now += .02
            instrument.observe(open_pose, now)
        self.assertFalse(instrument.tick(now)['playing'])

    def test_held_twist_advances_once_and_rearms_facing_front(self):
        instrument = BodyInstrument()
        standing = demo_pose(0.)
        now = 0.

        def hold(shoulders, hips, frames=35):
            nonlocal now
            world = list(standing.world_points)
            for pair, angle in ((SHOULDERS, shoulders), (HIPS, hips)):
                for joint, sign in zip(pair, (1, -1)):
                    x, y, _ = world[joint]
                    yaw = math.radians(angle)
                    world[joint] = (x * math.cos(yaw), y, sign * abs(x) * math.sin(yaw))
            pose = replace(standing, world_points=tuple(world))
            for _ in range(frames):
                instrument.observe(pose, now)
                now += .02
            return instrument.tick(now)['style_step']

        self.assertEqual(hold(0, 0), 0)
        self.assertEqual(hold(50, 0), 0)
        self.assertEqual(hold(50, 50, frames=100), 1)
        self.assertEqual(hold(-50, -50), 1)
        self.assertEqual(hold(0, 0), 1)
        self.assertEqual(hold(-50, -50), 2)

    def test_optional_leg_sensor_turn_requires_both_sensors(self):
        legs = LegStyles()
        changes = 0
        for frame in range(220):
            now = frame * .02
            demo_legs(legs, now, now, True)
            changes += legs.tick(now, True)
        self.assertEqual(changes, 1)

        legs = LegStyles()
        changes = 0
        for frame in range(115):
            now = frame * .02
            yaw = 125. if now >= 1.5 else 0.
            legs.feed('SL', MotionPacket(0., 0., 1., 0., 0., yaw, frame * 20, 2, 0, 0, 75), now, True)
            changes += legs.tick(now, True)
        self.assertEqual(changes, 0)
