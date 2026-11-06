import csv
import json
import math
import tempfile
import time
import unittest
import wave
from unittest.mock import Mock, patch

import mido
import numpy as np

from helo import MotionPacket
from motion_music.instrument import Instrument, GATE_CLOSE, GATE_OPEN, SCALES
from motion_music.motion import Motion, MotionMapper, demo_packet, duo_demo_packet
from motion_music.runtime import Runtime
from motion_music.session import Recorder, render_wav
from motion_music.synth import Synth


def packet(x=0.0, y=0.0, z=1.0, buttons=0, role=0):
    return MotionPacket(x, y, z, 0, 0, 0, 1000, 2, role, buttons, 75)


class MotionTests(unittest.TestCase):
    def test_stillness_is_not_movement(self):
        mapper = MotionMapper()
        for i in range(110):
            motion = mapper.update(packet(), i / 55)
            self.assertFalse(motion.impact)
        self.assertAlmostEqual(motion.energy, 0)
        self.assertAlmostEqual(motion.roll, 0)

    def test_calibration_accepts_tilted_still_wrist(self):
        mapper = MotionMapper()
        mapper.calibrate(0)
        for i in range(100):
            motion = mapper.update(packet(0.5, 0, math.sqrt(0.75)), i / 55)
        self.assertIsNone(mapper.calibration_until)
        self.assertEqual(mapper.calibration_error, '')
        self.assertTrue(mapper.calibrated)
        self.assertAlmostEqual(motion.roll, 0, places=5)

    def test_calibration_rejects_moving_wrist(self):
        mapper = MotionMapper()
        mapper.calibrate(0)
        for i in range(100):
            mapper.update(packet(x=(-1) ** i), i / 55)
        self.assertIn('stillness', mapper.calibration_error)
        self.assertFalse(mapper.calibrated)

    def test_recalibration_is_unavailable_until_success(self):
        mapper = MotionMapper()
        mapper.calibrate(0)
        for i in range(100):
            mapper.update(packet(), i / 55)
        self.assertTrue(mapper.calibrated)
        mapper.calibrate(2)
        self.assertFalse(mapper.calibrated)

    def test_impacts_are_debounced(self):
        mapper = MotionMapper()
        mapper.update(packet(), 0)
        self.assertTrue(mapper.update(packet(z=3), 0.018).impact)
        self.assertFalse(mapper.update(packet(z=3), 0.036).impact)
        self.assertFalse(mapper.update(packet(z=3), 0.054).impact)

    def test_demo_clocks_are_monotonic_and_roles_are_distinct(self):
        for hand in ('L', 'R'):
            samples = [duo_demo_packet(i / 55, hand) for i in range(300)]
            self.assertEqual([s.timestamp_ms for s in samples], sorted(s.timestamp_ms for s in samples))
            self.assertEqual({s.role for s in samples}, {0 if hand == 'L' else 1})
        times = [demo_packet(i / 55).timestamp_ms for i in range(300)]
        self.assertEqual(times, sorted(times))


class InstrumentTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.inst = Instrument(lambda t, kind, **data: self.events.append((t, kind, data)))
        for hand in ('L', 'R'):
            self.inst.set_available(hand, True, 0)

    def notes(self, channel=None):
        return [(kind, data) for _, kind, data in self.events
                if kind in ('note_on', 'note_off') and (channel is None or data['channel'] == channel)]

    def gesture(self, hand, pitch, roll=0, now=0, buttons=0):
        self.inst.update_motion(hand, Motion(roll=roll, pitch=pitch, buttons=buttons), now)

    def play(self, hand, roll=0, now=0):
        self.gesture(hand, 0, roll, now)
        self.gesture(hand, 0.6, roll, now + 0.1)

    def test_sideways_selection_and_energy_never_start_music(self):
        for i in range(200):
            for hand in ('L', 'R'):
                self.inst.update_motion(hand, Motion(roll=math.sin(i / 10), pitch=0,
                                                    energy=1, impact=True), i / 50)
        self.assertFalse(self.notes())
        self.assertFalse(self.inst.parts['L'].active)
        self.assertFalse(self.inst.parts['R'].active)

    def test_forward_gate_needs_neutral_first(self):
        self.gesture('L', 0.8)
        self.assertFalse(self.notes())
        self.gesture('L', 0, now=0.1)
        self.gesture('L', 0.8, now=0.2)
        self.assertEqual(len([kind for kind, _ in self.notes() if kind == 'note_on']), 1)

    def test_each_hand_has_its_own_gate_and_midi_channel(self):
        self.play('R')
        chord = self.inst.parts['R'].active
        self.assertEqual(len(chord), 3)
        self.assertFalse(self.inst.parts['L'].active)
        self.play('L', now=1)
        melody = self.inst.parts['L'].active
        self.assertEqual(len(melody), 1)
        self.assertEqual(self.inst.parts['R'].active, chord)
        self.gesture('L', 0, now=2)
        self.assertFalse(self.inst.parts['L'].active)
        self.assertEqual(self.inst.parts['R'].active, chord)
        self.assertEqual({data['channel'] for kind, data in self.notes() if kind == 'note_on'}, {0, 1})

    def test_holding_a_pose_does_not_retrigger_or_advance_chords(self):
        self.play('L')
        self.play('R')
        before = list(self.notes())
        held = {h: p.active for h, p in self.inst.parts.items()}
        for i in range(1000):
            for hand in ('L', 'R'):
                self.gesture(hand, 0.6, now=0.2 + i / 55)
        self.assertEqual(self.notes(), before)
        self.assertEqual({h: p.active for h, p in self.inst.parts.items()}, held)

    def test_gate_hysteresis_prevents_chatter(self):
        self.gesture('L', 0)
        self.gesture('L', GATE_OPEN - 0.01, now=0.1)
        self.assertFalse(self.inst.parts['L'].active)
        self.gesture('L', GATE_OPEN + 0.01, now=0.2)
        held = self.inst.parts['L'].active
        self.assertTrue(held)
        self.gesture('L', (GATE_OPEN + GATE_CLOSE) / 2, now=0.3)
        self.assertEqual(self.inst.parts['L'].active, held)
        self.gesture('L', GATE_CLOSE - 0.01, now=0.4)
        self.assertFalse(self.inst.parts['L'].active)

    def test_selection_requires_a_stable_zone_crossing(self):
        self.play('L', roll=-1)
        low = self.inst.parts['L'].active
        self.gesture('L', 0.6, roll=1, now=0.2)
        self.assertEqual(self.inst.parts['L'].active, low)
        self.gesture('L', 0.6, roll=1, now=0.26)
        self.assertGreater(self.inst.parts['L'].active[0], low[0])
        self.assertEqual([kind for kind, _ in self.notes()], ['note_on', 'note_off', 'note_on'])

    def test_visible_major_and_minor_choices_match_the_score(self):
        self.assertEqual(self.inst.labels('L'), ['C4', 'D4', 'E4', 'F4', 'G4', 'A4', 'B4', 'C5'])
        self.assertEqual(self.inst.labels('R'), ['C', 'Dm', 'Em', 'F', 'G', 'Am', 'Bdim'])
        self.inst.configure(0, 'scale')
        self.assertEqual(self.inst.labels('L'), ['C4', 'D4', 'D#4', 'F4', 'G4', 'G#4', 'A#4', 'C5'])
        self.assertEqual(self.inst.labels('R'), ['Cm', 'Ddim', 'D#', 'Fm', 'Gm', 'G#', 'A#'])

    def test_all_chosen_notes_stay_in_key(self):
        now = 0
        for scale in ('MAJOR', 'MINOR'):
            self.inst.scale = scale
            for hand in ('L', 'R'):
                self.inst.parts[hand].index = -1
                for roll in np.linspace(-1, 1, 30):
                    self.gesture(hand, 0, float(roll), now)
                    self.gesture(hand, 0, float(roll), now + 0.06)
                    self.assertTrue(all((n - self.inst.root) % 12 in SCALES[scale]
                                        for n in self.inst.selection(hand)))
                    now += 0.1

    def test_chord_type_and_inversion_are_player_choices(self):
        self.play('R', roll=-1)
        self.assertEqual(self.inst.parts['R'].active, (48, 52, 55))
        self.inst.configure(1, 'inversion')
        self.assertEqual(self.inst.parts['R'].active, (52, 55, 60))
        self.inst.configure(2, 'seventh')
        self.assertEqual(self.inst.parts['R'].active, (48, 52, 55, 59))
        self.assertEqual(self.inst.labels('R')[0], 'Cmaj7')
        self.assertEqual(self.inst.labels('R')[4], 'G7')

    def test_disconnect_releases_only_the_missing_hand_and_requires_neutral(self):
        self.play('L')
        self.play('R')
        right = self.inst.parts['R'].active
        self.inst.set_available('L', False, 1)
        self.assertFalse(self.inst.parts['L'].active)
        self.assertEqual(self.inst.parts['R'].active, right)
        self.inst.set_available('L', True, 2)
        self.gesture('L', 0.6, now=2.1)
        self.assertFalse(self.inst.parts['L'].active)
        self.gesture('L', 0, now=2.2)
        self.gesture('L', 0.6, now=2.3)
        self.assertTrue(self.inst.parts['L'].active)

    def test_panic_and_resume_require_a_fresh_neutral_gesture(self):
        self.play('L')
        self.play('R')
        self.inst.toggle(1)
        self.assertFalse(any(p.active for p in self.inst.parts.values()))
        self.inst.toggle(2)
        self.gesture('L', 0.6, now=2.1)
        self.assertFalse(self.inst.parts['L'].active)
        self.gesture('L', 0, now=2.2)
        self.gesture('L', 0.6, now=2.3)
        self.assertTrue(self.inst.parts['L'].active)

    def test_off_control_does_not_change_octave_or_chord_voicing(self):
        for hand in ('L', 'R'):
            self.play(hand)
            self.gesture(hand, 0.6, now=1, buttons=0x1B)
            self.assertFalse(self.inst.parts[hand].active)
        self.assertEqual(self.inst.parts['L'].octave, 0)
        self.assertEqual(self.inst.parts['R'].inversion, 0)
        self.assertFalse(self.inst.parts['R'].seventh)

    def test_buttons_are_local_to_their_part(self):
        self.gesture('L', 0, buttons=0x08)
        self.assertEqual(self.inst.parts['L'].octave, 1)
        self.assertEqual(self.inst.parts['R'].inversion, 0)
        self.gesture('R', 0, buttons=0x08)
        self.assertEqual(self.inst.parts['R'].inversion, 1)
        self.gesture('R', 0, buttons=0x10)
        self.assertTrue(self.inst.parts['R'].seventh)
        self.assertEqual(self.inst.parts['L'].octave, 1)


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


class SessionTests(unittest.TestCase):
    def test_portable_exports_keep_timing_and_hand_identity(self):
        recorder = Recorder()
        recorder.start(10, 'watch')
        recorder.event(10, 'note_on', channel=0, note=69, velocity=100)
        recorder.sample(10.1, packet(), 'L', 'watch-left')
        recorder.sample(10.2, packet(role=1), 'R', 'watch-right')
        recorder.event(10.5, 'note_off', channel=0, note=69, velocity=0)
        with tempfile.TemporaryDirectory() as temp:
            folder = recorder.stop(11, temp)
            midi = mido.MidiFile(str(folder / 'performance.mid'))
            self.assertAlmostEqual(midi.length, 1.0)
            with (folder / 'motion.csv').open() as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual([(r['hand'], r['device'], r['role']) for r in rows],
                             [('L', 'watch-left', '0'), ('R', 'watch-right', '1')])
            session = json.loads((folder / 'session.json').read_text())
            self.assertEqual(session['source'], 'watch')
            render_wav(session, folder / 'audio.wav', sample_rate=8000)
            with wave.open(str(folder / 'audio.wav')) as w:
                self.assertEqual(w.getnchannels(), 2)
                self.assertEqual(w.getnframes(), 16000)
                pcm = np.frombuffer(w.readframes(w.getnframes()), dtype='<i2')
                self.assertGreater(abs(pcm).max(), 100)


class RuntimeTests(unittest.TestCase):
    def wait_until(self, condition, timeout=1):
        deadline = time.monotonic() + timeout
        while not condition() and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertTrue(condition(), 'runtime did not reach the expected state')

    def prepare(self, runtime):
        runtime.source = 'watch'
        now = time.monotonic()
        for hand, state in runtime.hands.items():
            state.last_sample = now
            state.mapper.calibrated = True
            state.mapper.update = Mock(return_value=Motion(pitch=0))
            runtime.incoming.put((runtime.generation, hand, 'packet', packet(), now))
        self.wait_until(lambda: all(s.get('ready') for s in runtime.snapshot.get('hands', {}).values())
                        and len(runtime.snapshot.get('hands', {})) == 2)
        for hand, state in runtime.hands.items():
            state.mapper.update.return_value = Motion(pitch=0.6)
            runtime.incoming.put((runtime.generation, hand, 'packet', packet(), time.monotonic()))
        self.wait_until(lambda: all(s['active'] for s in runtime.snapshot['hands'].values()))

    def test_diagnostic_sound_stays_local_and_does_not_enable_paused_parts(self):
        runtime = Runtime(midi_name=None, audio=False)
        try:
            self.wait_until(lambda: 'hands' in runtime.snapshot)
            runtime.synth.stream = Mock()
            runtime.audio_device_name = 'Test output'
            runtime.port = Mock()
            runtime.instrument.enabled = False
            runtime.recorder.start(time.monotonic(), 'test')
            with patch.object(runtime.synth, 'send', wraps=runtime.synth.send) as send:
                runtime.command('test_sound')
                self.wait_until(lambda: runtime.snapshot['status'].startswith('Test tone sent'))
                send.assert_called_once_with('test_tone')
            runtime.port.send.assert_not_called()
            self.assertFalse(runtime.recorder.events)
            self.assertFalse(runtime.recorder.samples)
            self.assertFalse(runtime.instrument.enabled)
            self.assertTrue(all(not p.active for p in runtime.instrument.parts.values()))
        finally:
            runtime.recorder.started = None
            runtime.close()

    def test_diagnostic_sound_respects_mute_zero_volume_and_disabled_audio(self):
        runtime = Runtime(midi_name=None, audio=False)
        try:
            self.wait_until(lambda: 'hands' in runtime.snapshot)
            for muted, volume, stream, message in ((True, 0.65, Mock(), 'muted'),
                                                   (False, 0.0, Mock(), 'zero'),
                                                   (False, 0.65, None, 'disabled')):
                with self.subTest(blocked_by=message):
                    runtime.synth.muted = muted
                    runtime.synth.volume = volume
                    runtime.synth.stream = stream
                    with patch.object(runtime.synth, 'send', wraps=runtime.synth.send) as send:
                        runtime.command('test_sound')
                        self.wait_until(lambda: message in runtime.snapshot['status'].lower())
                        self.assertFalse(any(call.args[0] == 'test_tone' for call in send.call_args_list))
        finally:
            runtime.close()

    def test_panic_stops_diagnostic_tone_immediately(self):
        runtime = Runtime(midi_name=None, audio=False)
        try:
            self.wait_until(lambda: 'hands' in runtime.snapshot)
            runtime.synth.stream = Mock()
            runtime.command('test_sound')
            self.wait_until(lambda: runtime.snapshot['status'].startswith('Test tone sent'))
            runtime.synth.render(256)
            self.assertTrue(any(v.channel == 15 for v in runtime.synth.voices))
            runtime.command('panic')
            self.wait_until(lambda: not runtime.snapshot['enabled'])
            silent = runtime.synth.render(256)
            self.assertFalse(any(v.channel == 15 for v in runtime.synth.voices))
            self.assertFalse(np.any(silent))
        finally:
            runtime.close()

    def test_disconnect_event_silences_only_affected_part(self):
        runtime = Runtime(midi_name=None, audio=False)
        try:
            self.prepare(runtime)
            right = runtime.snapshot['hands']['R']['active']
            runtime.incoming.put((runtime.generation, 'L', 'unavailable', None, time.monotonic()))
            self.wait_until(lambda: not runtime.snapshot['hands']['L']['active'])
            self.assertEqual(runtime.snapshot['hands']['R']['active'], right)
            self.assertFalse(runtime.snapshot['hands']['L']['ready'])
        finally:
            runtime.close()

    def test_stale_hand_silences_while_other_hand_keeps_receiving(self):
        runtime = Runtime(midi_name=None, audio=False)
        try:
            self.prepare(runtime)
            deadline = time.monotonic() + 0.9
            while time.monotonic() < deadline:
                runtime.incoming.put((runtime.generation, 'R', 'packet', packet(role=1), time.monotonic()))
                time.sleep(0.05)
            self.wait_until(lambda: not runtime.snapshot['hands']['L']['ready'])
            self.assertFalse(runtime.snapshot['hands']['L']['active'])
            self.assertTrue(runtime.snapshot['hands']['R']['ready'])
            self.assertTrue(runtime.snapshot['hands']['R']['active'])
        finally:
            runtime.close()

    def test_old_source_packets_cannot_restart_sound(self):
        runtime = Runtime(midi_name=None, audio=False)
        try:
            self.prepare(runtime)
            runtime.incoming.put((runtime.generation - 1, 'L', 'unavailable', None, time.monotonic()))
            time.sleep(0.03)
            self.assertTrue(runtime.snapshot['hands']['L']['ready'])
            self.assertTrue(runtime.snapshot['hands']['L']['active'])
        finally:
            runtime.close()

    def test_stale_queued_packets_are_discarded_before_mapping(self):
        runtime = Runtime(midi_name=None, audio=False)
        try:
            self.wait_until(lambda: 'hands' in runtime.snapshot)
            with patch.object(runtime, '_sample', wraps=runtime._sample) as sample:
                now = time.monotonic()
                runtime.incoming.put((runtime.generation, 'L', 'packet', packet(), now - 1))
                # A following marker proves the stale event was processed, rather than
                # merely waiting an arbitrary time before checking the callback.
                runtime.incoming.put((runtime.generation, 'L', 'status', 'stale event processed', now))
                self.wait_until(lambda: runtime.snapshot['hands']['L']['status'] == 'stale event processed')
                sample.assert_not_called()
            self.assertFalse(runtime.snapshot['hands']['L']['active'])
        finally:
            runtime.close()

    def test_unavailable_event_clears_in_progress_calibration(self):
        runtime = Runtime(midi_name=None, audio=False)
        try:
            self.wait_until(lambda: 'hands' in runtime.snapshot)
            state = runtime.hands['L']
            now = time.monotonic()
            state.last_sample = now
            state.mapper.calibrate(now)
            self.wait_until(lambda: runtime.snapshot['hands']['L']['calibrating'])
            runtime.incoming.put((runtime.generation, 'L', 'unavailable', None, time.monotonic()))
            self.wait_until(lambda: not runtime.snapshot['hands']['L']['calibrating'])
            self.assertIsNone(state.mapper.calibration_until)
            self.assertFalse(state.mapper.calibrated)
            self.assertIsNone(state.last_sample)
        finally:
            runtime.close()

    def test_recording_captures_initial_programs_without_changing_live_sound(self):
        runtime = Runtime(midi_name=None, audio=False)
        original_stop = runtime.recorder.stop
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(runtime.recorder, 'stop', side_effect=lambda now: original_stop(now, directory)):
            try:
                self.prepare(runtime)
                with patch.object(runtime.synth, 'send', wraps=runtime.synth.send) as send:
                    runtime.command('record')
                    self.wait_until(lambda: runtime.snapshot.get('recording', False))
                    self.assertFalse(any(call.args[0] == 'program_change' for call in send.call_args_list))
                programs = {(e['channel'], e['program']) for e in runtime.recorder.events
                            if e['kind'] == 'program_change'}
                self.assertEqual(programs, {(0, 80), (1, 89)})
                held_notes = {(e['channel'], e['note']) for e in runtime.recorder.events
                              if e['kind'] == 'note_on'}
                expected = {(p.channel, note) for p in runtime.instrument.parts.values() for note in p.active}
                self.assertEqual(held_notes, expected)
            finally:
                runtime.close()


if __name__ == '__main__':
    unittest.main()
