"""Verify local audio output using rendered samples."""
import unittest

import numpy as np

from motion_music.synth import Synth


class AudioTests(unittest.TestCase):
    def test_diagnostic_tone_is_audible_then_stops_without_note_off(self):
        synth = Synth(8000)
        synth.send('test_tone')
        first = synth.render(256)
        self.assertGreater(float(abs(first).max()), 0.01)
        self.assertEqual({v.channel for v in synth.voices}, {15})
        for _ in range(40):
            tail = synth.render(256)
        self.assertFalse(synth.voices)
        self.assertLess(float(abs(tail).max()), 0.0001)

    def test_diagnostic_tone_does_not_interrupt_held_musical_channels(self):
        synth = Synth(8000)
        for channel, note in ((0, 72), (1, 48)):
            synth.send('note_on', channel=channel, note=note, velocity=100)
        synth.render(256)
        musical_voices = tuple(synth.voices)
        synth.send('test_tone')
        synth.render(256)
        for voice in musical_voices:
            self.assertIn(voice, synth.voices)
            self.assertEqual(voice.released, -1)
        for _ in range(40):
            synth.render(256)
        self.assertEqual(set(v.channel for v in synth.voices), {0, 1})

    def test_silence_note_release_and_amplitude_bounds(self):
        synth = Synth(8000)
        self.assertFalse(np.any(synth.render(256)))
        synth.send('note_on', channel=0, note=69, velocity=120)
        block = synth.render(256)
        self.assertGreater(float(abs(block).max()), 0.01)
        self.assertLess(float(abs(block).max()), 0.7)
        synth.send('note_off', channel=0, note=69, velocity=0)
        for _ in range(140):
            tail = synth.render(256)
        self.assertLess(float(abs(tail).max()), 0.0001)
        self.assertTrue(np.isfinite(tail).all())

    def test_one_frame_attack_is_not_discarded(self):
        synth = Synth(8000)
        synth.send('note_on', channel=1, note=60, velocity=100)
        synth.render(1)
        self.assertEqual(len(synth.voices), 1)
        self.assertGreater(float(abs(synth.render(512)).max()), 0.001)

    def test_two_parts_sustain_until_release(self):
        synth = Synth(8000)
        for channel, note in ((0, 72), (1, 48)):
            synth.send('note_on', channel=channel, note=note, velocity=100)
        for _ in range(300):
            held = synth.render(256)
        self.assertEqual({v.channel for v in synth.voices}, {0, 1})
        self.assertGreater(float(abs(held).max()), 0.005)
        synth.send('control_change', channel=0, control=120, value=0)
        synth.render(256)
        self.assertEqual({v.channel for v in synth.voices}, {1})
