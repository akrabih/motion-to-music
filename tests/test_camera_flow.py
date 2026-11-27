"""Exercise continuous music controls with deterministic pose trajectories."""

from dataclasses import replace
import math
from statistics import mean
import unittest

from motion_music.camera.flow import ARMS, LEGS, STEP_FLASH_TIME, TORSO, FlowInstrument, flow_demo_pose


class FlowTests(unittest.TestCase):
    def test_stillness_and_tracking_loss_stop_sound(self):
        instrument = FlowInstrument()
        for frame in range(30):
            instrument.observe(flow_demo_pose(0.), frame / 30.)
            self.assertFalse(instrument.tick(frame / 30.)['playing'])
        for frame in range(45):
            now = 1. + frame / 30.
            instrument.observe(flow_demo_pose(now), now)
        self.assertTrue(instrument.tick(now)['playing'])
        self.assertEqual(instrument.local_notes(now + .30), ())
        self.assertEqual(instrument.tick(now + .30)['volume'], -60.)
        instrument.observe(flow_demo_pose(0.), now + .50)
        self.assertFalse(instrument.tick(now + .50)['playing'])

    def test_arms_legs_and_torso_each_contribute_to_the_same_music(self):
        base = flow_demo_pose(0.)
        for moving in (ARMS, LEGS, TORSO):
            with self.subTest(moving=moving):
                instrument = FlowInstrument()
                seen = False
                for frame in range(90):
                    now = frame / 30.
                    points = list(base.points)
                    for i in moving:
                        x, y = points[i]
                        points[i] = (x + .047 * math.sin(4. * now), y)
                    instrument.observe(replace(base, points=tuple(points)), now)
                    seen |= instrument.tick(now)['playing'] and bool(instrument.local_notes(now))
                self.assertTrue(seen)

    def test_opening_changes_pitch_and_harmony_without_a_required_order(self):
        base = flow_demo_pose(0.)
        instrument = FlowInstrument()
        heard = []
        for index, reach in enumerate((0., .13, .0)):
            for frame in range(45):
                now = (index * 45 + frame) / 30.
                sway = .035 * math.sin(6. * now)
                points = [(point[0] + sway, point[1]) if point is not None else None
                          for point in base.points]
                for wrist, sign in ((15, -1), (16, 1)):
                    x, y = points[wrist]
                    points[wrist] = (x + sign * reach, y)
                instrument.observe(replace(base, points=tuple(points)), now)
                if frame >= 30 and instrument.local_notes(now):
                    heard.append((index, instrument.local_notes(now)[0], tuple(instrument.tick(now)['notes'])))
        low = next(state for state in heard if state[0] == 0)
        high = next(state for state in heard if state[0] == 1)
        returned = next(state for state in heard if state[0] == 2)
        self.assertGreater(high[1], low[1])
        self.assertNotEqual(high[2], low[2])
        self.assertEqual(returned[1:], low[1:])

    def test_accented_motion_is_brighter_and_less_constrained_than_flow(self):
        instrument = FlowInstrument()
        flowing, accented = [], []
        for frame in range(300):
            now = frame / 30.
            instrument.observe(flow_demo_pose(now), now)
            state = instrument.tick(now)
            if 1.2 < now < 4.3:
                flowing.append((state, instrument.local_controls()[1]))
            if 5.2 < now < 8.1:
                accented.append((state, instrument.local_controls()[1]))
        self.assertGreater(mean(state['chaos'] for state, _ in accented),
                           mean(state['chaos'] for state, _ in flowing) + .10)
        self.assertGreater(mean(bright for _, bright in accented), mean(bright for _, bright in flowing) + 10)
        self.assertGreater(mean(state['volume'] for state, _ in accented),
                           mean(state['volume'] for state, _ in flowing) + 7)
        self.assertFalse(instrument.tick(now)['playing'])

    def test_either_foot_plays_a_pitched_bass_pattern_at_the_landing(self):
        base = flow_demo_pose(0.)
        for toe in (31, 32):
            for width, expected_note in ((.04, 48), (.075, 43), (.13, 36)):
                with self.subTest(toe=toe, width=width):
                    instrument = FlowInstrument()
                    hits = set()
                    for frame in range(75):
                        now = frame * .02
                        points = list(base.points)
                        for foot in ((27, 29, 31), (28, 30, 32)):
                            side = -1 if foot[0] == 27 else 1
                            for joint in foot:
                                _, y = points[joint]
                                points[joint] = (.5 + side * width, y)
                        x, y = points[toe]
                        for start in (15, 42):
                            phase = frame - start
                            if 0 <= phase <= 12:
                                points[toe] = (x, y - .018 * math.sin(math.pi * phase / 12))
                        instrument.observe(replace(base, points=tuple(points)), now)
                        hit = instrument.bass_hit(now)
                        if hit and hit not in hits:
                            self.assertGreaterEqual(points[toe][1], y - .006)
                            self.assertAlmostEqual(hit.leg[-1][0], x)
                            self.assertAlmostEqual(hit.leg[-1][1], y, delta=.004)
                            self.assertEqual(len(hit.leg), 3)
                            self.assertEqual(instrument.step_feedback(now), hit)
                            hits.add(hit)
                    self.assertEqual(len(hits), 2)
                    self.assertEqual({hit.note for hit in hits}, {expected_note})
                    self.assertIsNone(instrument.bass_hit(now))

    def test_step_highlight_outlasts_the_bass_note_and_clears(self):
        instrument = FlowInstrument()
        for frame in range(85):
            now = frame * .02
            instrument.observe(flow_demo_pose(now), now)
        hit = instrument.step_feedback(now)
        self.assertIsNotNone(hit)
        self.assertIsNone(instrument.bass_hit(now))
        for frame in range(85, 108):
            now = frame * .02
            instrument.observe(flow_demo_pose(now), now)
            if now - hit.time >= STEP_FLASH_TIME:
                self.assertIsNone(instrument.step_feedback(now))
        instrument.set_enabled(False)
        self.assertIsNone(instrument.step_feedback(now))

    def test_flow_demo_twist_changes_style_once_during_music(self):
        instrument = FlowInstrument()
        changed = False
        heard_bass = set()
        for frame in range(315):
            now = frame / 30.
            before = instrument.style_step
            instrument.observe(flow_demo_pose(now), now)
            state = instrument.tick(now)
            if instrument.style_step != before:
                self.assertTrue(state['playing'])
                changed = True
            hit = instrument.bass_hit(now)
            if hit:
                heard_bass.add(hit.note)
                if state['playing']:
                    self.assertIn(hit.note, state['notes'])
        self.assertTrue(changed)
        self.assertEqual(instrument.style_step, 1)
        self.assertGreaterEqual(len(heard_bass), 2)
        self.assertIsNone(instrument.bass_hit(now))

    def test_partial_tracking_and_pause(self):
        instrument = FlowInstrument()
        heard = False
        for frame in range(90):
            now = frame / 30.
            pose = flow_demo_pose(now)
            points = list(pose.points)
            points[15] = points[27] = None
            instrument.observe(replace(pose, points=tuple(points)), now)
            heard |= bool(instrument.local_notes(now))
        self.assertTrue(heard)
        instrument.set_enabled(False)
        self.assertFalse(instrument.tick(now)['playing'])
        self.assertEqual(instrument.local_notes(now), ())
