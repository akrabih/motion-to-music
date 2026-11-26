import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from motion_music.sticks.tilt import TiltInstrument, load_degrees


class TiltTests(unittest.TestCase):
    def setUp(self):
        self.instrument = TiltInstrument(degrees=8)

    def send(self, when, button=0, gyro=0, accel=1, hand='RH'):
        packet = SimpleNamespace(buttons=button, gx=gyro, ax=accel, ay=0, az=0)
        return self.instrument.feed(hand, packet, when)

    def test_do_mi_mi_then_back_to_do(self):
        self.send(0)
        self.send(.02, 1)
        self.assertEqual(self.send(.04), 60)
        self.send(.06, 1, 110)
        self.send(.16, 1, 110)
        self.assertIsNone(self.send(.21, 1, 110))
        self.assertEqual(self.instrument.preview, 2)
        self.assertEqual(self.send(.22, gyro=110), 64)
        self.send(.25, gyro=-160)
        self.send(.27, 1)
        self.assertEqual(self.send(.30), 64)
        self.send(.32, 1, -110)
        self.send(.43, 1, -110)
        self.assertEqual(self.send(.48, gyro=-110), 60)

    def test_nearest_step_in_both_directions(self):
        for angle, steps in ((0, 0), (3.99, 0), (4, 1), (11.99, 1),
                             (12, 2), (14, 2), (16, 2), (19.99, 2), (20, 3)):
            for direction in (-1, 1):
                with self.subTest(angle=angle * direction):
                    self.instrument.angle = angle * direction
                    self.assertEqual(self.instrument.preview, steps * direction)

    def test_load_tunable_step(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'tilt.yaml'
            path.write_text('degrees_per_step: 9.25\n', encoding='utf-8')
            self.assertEqual(load_degrees(path), 9.25)
            path.write_text('degrees_per_step: true\n', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'degrees_per_step'):
                load_degrees(path)

    def test_key_wheel_and_tempo(self):
        self.send(0, hand='LH')
        for tick, (key, pitches) in enumerate(((1, (64, 66, 67)), (2, (65, 67, 68)), (0, (60, 62, 64)))):
            at = .06 * tick
            self.send(at + .02, 1, hand='LH', accel=1.5)
            self.send(at + .04, 1, hand='LH', accel=1.5)
            self.assertEqual(self.instrument.key, key)
            self.assertEqual(tuple(self.instrument.pitch(i) for i in range(3)), pitches)
            self.send(at + .06, hand='LH', accel=1.5)
        self.assertEqual(self.instrument.backing(.19, .19), 48)
        self.assertGreater(self.instrument.bpm, 80)

    def test_lost_gesture_does_not_trigger_on_release(self):
        self.send(0)
        self.send(.03, 1)
        self.send(.5, 1)
        self.send(.52, 1)
        self.assertIsNone(self.send(.55))
        self.send(.57, 1)
        self.assertEqual(self.send(.59), 60)


if __name__ == '__main__':
    unittest.main()
