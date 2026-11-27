"""Verify the full-body gestures and optional paired leg sensor backup."""
from dataclasses import replace
import math
import unittest

from helo import MotionPacket
from motion_music.camera.body import (
    ANKLES, HIPS, LEFT_WRIST, RIGHT_WRIST, SHOULDERS,
    BodyInstrument, Pose, demo_pose,
)
from motion_music.camera.instrument import SCALE
from motion_music.camera.leg_styles import LegStyles, demo_legs


class BodyModeTests(unittest.TestCase):
    def test_rest_and_cropped_pose_do_not_start_music(self):
        instrument = BodyInstrument()
        standing = demo_pose(0.)
        cropped = list(standing.points)
        cropped[27] = cropped[28] = None
        for frame in range(60):
            now = frame * .02
            instrument.observe(standing, now)
            self.assertFalse(instrument.tick(now)['playing'])
        for frame in range(60, 85):
            now = frame * .02
            instrument.observe(Pose(tuple(cropped), standing.aspect), now)
            self.assertFalse(instrument.tick(now)['playing'])
        self.assertFalse(instrument.tracked(now))

    def test_dance_plays_local_notes_and_backing_then_stops(self):
        instrument = BodyInstrument()
        pitches, drums = set(), set()
        backing_levels = []
        for frame in range(450):
            now = frame * .02
            instrument.observe(demo_pose(now), now)
            state = instrument.tick(now)
            melody = instrument.melody(now)
            drums.update(note for note, _ in instrument.drum_hits)
            if melody is not None:
                pitches.add(melody)
            if state['playing']:
                self.assertEqual(state['notes'], [] if melody is None else [melody])
            backing_levels.append(instrument.backing_level(now))
        self.assertGreaterEqual(len(pitches), 4)
        self.assertEqual(drums, {45, 36, 42, 38, 49})
        self.assertEqual(max(backing_levels), 1.)
        self.assertEqual(state['style_step'], 1)
        self.assertFalse(state['playing'])
        self.assertEqual(state['volume'], -60.)
        self.assertIsNone(instrument.melody(now))

    def test_leg_strokes_work_above_the_floor_without_the_other_ankle(self):
        standing = demo_pose(0.)
        for foot, expected in zip(ANKLES, ([45, 36], [42, 38])):
            with self.subTest(foot=foot):
                instrument = BodyInstrument()
                points = list(standing.points)
                other = next(i for i in ANKLES if i != foot)
                points[other] = None
                hits = []
                now = 0.
                x, floor = points[foot]
                for position in ([floor] * 10
                                 + [floor - .009 * i for i in range(1, 11)]
                                 + [floor - .09] * 15
                                 + [floor - .09 + .009 * i for i in range(1, 6)]
                                 + [floor - .045] * 25):
                    self.assertLessEqual(position, floor)
                    points[foot] = (x, position)
                    instrument.observe(replace(standing, points=tuple(points)), now)
                    hits.extend(note for note, _ in instrument.drum_hits)
                    self.assertFalse(instrument.tick(now)['playing'])
                    now += .02
                self.assertEqual(hits, expected)
                instrument.set_enabled(False)
                self.assertEqual(instrument.tick(now)['notes'], [])

    def test_both_legs_can_stroke_in_the_same_frame(self):
        instrument = BodyInstrument()
        standing = demo_pose(0.)
        points = list(standing.points)
        hits = []
        for frame in range(55):
            lift = max(0., min(10, frame - 10, 36 - frame)) * .009
            for foot in ANKLES:
                x, y = standing.points[foot]
                points[foot] = (x, y - lift)
            now = frame * .02
            instrument.observe(replace(standing, points=tuple(points)), now)
            if instrument.drum_hits:
                hits.append({note for note, _ in instrument.drum_hits})
        self.assertEqual(hits, [{45, 42}, {36, 38, 49}])

    def test_downsteps_add_bass_below_melody_without_enabling_backing(self):
        instrument = BodyInstrument()
        standing = demo_pose(0.)
        points = list(standing.points)
        bass_states = []
        for frame in range(58):
            lift = max(0., min(10, frame - 10, 36 - frame)) * .009
            for foot in ANKLES:
                x, y = standing.points[foot]
                points[foot] = (x, y - lift)
            points[RIGHT_WRIST] = (points[RIGHT_WRIST][0], .58 - .01 * max(0, min(35, frame - 14)))
            now = frame * .02
            instrument.observe(replace(standing, points=tuple(points)), now)
            bass = instrument.bass_notes(now)
            self.assertEqual(instrument.tick(now)['volume'], -60.)
            if bass:
                melody = instrument.melody(now)
                self.assertIsNotNone(melody)
                self.assertLess(max(bass), melody)
                bass_states.append(bass)
        self.assertIn({43, 48}, bass_states)
        self.assertEqual(instrument.bass_notes(now), set())
        instrument.set_enabled(False)
        self.assertEqual(instrument.bass_notes(now), set())

    def test_cymbal_pairs_nearby_downstrokes_once(self):
        standing = demo_pose(0.)
        for delay, cymbals in ((5, 1), (11, 0)):
            with self.subTest(delay=delay):
                instrument = BodyInstrument()
                notes = []
                for frame in range(75):
                    points = list(standing.points)
                    for foot, offset in zip(ANKLES, (0, delay)):
                        x, y = standing.points[foot]
                        lift = min(10, max(0, frame - 10), max(0, 36 + offset - frame))
                        points[foot] = (x, y - lift * .009)
                    instrument.observe(replace(standing, points=tuple(points)), frame * .02)
                    notes.extend(note for note, _ in instrument.drum_hits)
                self.assertEqual([note for note in notes if note != 49], [45, 42, 36, 38])
                self.assertEqual(notes.count(49), cymbals)

    def test_faster_downstroke_plays_louder(self):
        standing = demo_pose(0.)
        velocities = []
        for speed in (.004, .020):
            instrument = BodyInstrument()
            points = list(standing.points)
            x, y = points[ANKLES[0]]
            for frame in range(100):
                lift = min(.1, max(0, (frame - 10) * .01), max(0, .1 - (frame - 45) * speed))
                points[ANKLES[0]] = (x, y - lift)
                instrument.observe(replace(standing, points=tuple(points)), frame * .02)
                velocities.extend(velocity for note, velocity in instrument.drum_hits if note == 36)
        self.assertEqual(len(velocities), 2)
        self.assertGreater(velocities[1], velocities[0])

    def test_right_hand_scale_plays_with_backing_muted(self):
        instrument = BodyInstrument()
        standing = demo_pose(0.)
        heard = []
        for frame in range(140):
            points = list(standing.points)
            fraction = min(1., frame / 100.)
            points[RIGHT_WRIST] = (points[RIGHT_WRIST][0], .58 - .44 * fraction)
            now = frame * .02
            instrument.observe(replace(standing, points=tuple(points)), now)
            note = instrument.melody(now)
            self.assertFalse(instrument.tick(now)['playing'])
            if note is not None and (not heard or note != heard[-1]):
                heard.append(note)
        self.assertEqual(heard, list(SCALE))

    def test_left_hand_controls_only_backing_gain(self):
        instrument = BodyInstrument()
        standing = demo_pose(0.)
        points = list(standing.points)
        volumes = []
        now = 0.
        for height in (.60, .44, .24, .60):
            points[LEFT_WRIST] = (points[LEFT_WRIST][0], height)
            pose = replace(standing, points=tuple(points))
            for _ in range(50):
                instrument.observe(pose, now)
                self.assertIsNone(instrument.melody(now))
                self.assertFalse(instrument.drum_hits)
                now += .02
            state = instrument.tick(now)
            self.assertEqual(state['notes'], [])
            self.assertEqual(state['style_step'], 0)
            volumes.append(state['volume'])
        self.assertEqual(volumes[0], -60.)
        self.assertEqual(volumes[3], -60.)
        self.assertGreater(volumes[1], volumes[0])
        self.assertGreater(volumes[2], volumes[1])
        self.assertEqual(volumes[2], -12.)

    def test_held_body_turn_advances_once_and_rearms_facing_front(self):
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

        self.assertEqual(hold(50, 50), 0)
        self.assertEqual(hold(0, 0), 0)
        self.assertEqual(hold(50, 0), 0)
        self.assertEqual(hold(50, 50, frames=100), 1)
        self.assertEqual(hold(-50, -50), 1)
        self.assertEqual(hold(0, 0), 1)
        self.assertEqual(hold(-50, -50), 2)
        self.assertEqual(hold(-50, -50, frames=100), 2)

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
