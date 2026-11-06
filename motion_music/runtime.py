"""Independent left/right streams, calibration, recording, and direct sound control."""

from collections import deque
from dataclasses import dataclass, field
import json
from pathlib import Path
import queue
import threading
import time

import mido

from motion_music.bluetooth import BluetoothPair
from motion_music.instrument import Instrument, KEYS, PROGRAMS
from motion_music.motion import Motion, MotionMapper, duo_demo_packet
from motion_music.session import Recorder
from motion_music.synth import Synth


@dataclass
class HandState:
    mapper: MotionMapper = field(default_factory=MotionMapper)
    last_sample: float = None
    arrivals: deque = field(default_factory=lambda: deque(maxlen=100))
    trace: deque = field(default_factory=lambda: deque(maxlen=180))
    status: str = 'Waiting for a connection.'
    ready: bool = False
    device: str = ''


class Runtime:
    def __init__(self, name='M5StickC-IMU-01-L', midi_name='Motion to Music', audio=True,
                 device=None, right_name='M5StickC-IMU-01-R'):
        self.names = {'L': name, 'R': right_name}
        if name == right_name:
            raise ValueError('Left and right must use different advertised names.')
        self.commands = queue.Queue()
        self.incoming = queue.Queue()
        self.stopping = threading.Event()
        self.synth = Synth()
        self.audio_error = ''
        self.audio_device_name = 'Disabled (MIDI only)'
        if audio:
            try:
                if device is None:
                    settings_file = Path(__file__).resolve().parent.parent / '.motion-music.json'
                    if settings_file.exists():
                        device = json.loads(settings_file.read_text()).get('audio_output')
                self.synth.start(device)
                import sounddevice as sd
                self.audio_device_name = sd.query_devices(device, 'output')['name']
            except Exception as error:
                self.synth.close()
                self.audio_device_name = 'Unavailable'
                self.audio_error = 'Audio unavailable: {}. MIDI still works.'.format(error)
        self.port = None
        self.midi_status = 'MIDI disabled'
        if midi_name:
            try:
                self.port = mido.open_output(midi_name, virtual=True)
                self.midi_status = 'MIDI: ' + midi_name
            except Exception as error:
                self.midi_status = 'MIDI unavailable: ' + str(error)
        self.recorder = Recorder()
        self.instrument = Instrument(self._emit)
        self.hands = {h: HandState(device=n) for h, n in self.names.items()}
        self.source = 'idle'
        self.bluetooth = None
        self.generation = 0
        self.status = 'Connect both watches. Left plays melody; right plays chords.'
        self.demo_started = 0
        self.last_demo_sample = -1
        self.saved = ''
        self.snapshot = {}
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _emit(self, now, kind, **data):
        self.synth.send(kind, **data)
        self.recorder.event(now, kind, **data)
        if self.port is not None:
            try:
                self.port.send(mido.Message(kind, **data))
            except Exception as error:
                self.midi_status = 'MIDI send failed: ' + str(error)

    def command(self, kind, value=None):
        self.commands.put((kind, value))

    def _finish_recording(self, now):
        if self.recorder.active:
            folder = self.recorder.stop(now)
            self.saved = str(folder.resolve())
            self.status = 'Saved two-hand performance to ' + str(folder)

    def _switch_source(self, source, now):
        self._finish_recording(now)
        self.generation += 1
        generation = self.generation
        if self.bluetooth is not None:
            self.bluetooth.stop()
            self.bluetooth = None
        self.instrument.panic(now)
        self.synth.send('control_change', channel=15, control=120, value=0)
        self.source = source
        for hand in self.hands:
            self.hands[hand] = HandState(device=self.names[hand])
            self.instrument.parts[hand].available = False
            self.instrument.parts[hand].index = -1
            self.instrument.parts[hand].candidate = -1
            self.instrument.parts[hand].motion = Motion()
        if source == 'demo':
            self.demo_started = now
            self.last_demo_sample = -1
            self.status = 'DEMO: two simulated hands. Real mode plays only your gestures.'
            for state in self.hands.values():
                state.status = 'Simulated input.'
        else:
            self.status = 'Connecting both watches. Hold both wrists still during calibration.'

            def enqueue(hand, kind, value):
                self.incoming.put((generation, hand, kind, value, time.monotonic()))

            self.bluetooth = BluetoothPair(
                self.names, lambda h, p: enqueue(h, 'packet', p),
                lambda h, s: enqueue(h, 'status', s),
                lambda h: enqueue(h, 'unavailable', None))

    def _handle_command(self, kind, value, now):
        inst = self.instrument
        if kind in ('watch', 'demo'):
            self._switch_source(kind, now)
        elif kind == 'play':
            inst.toggle(now)
            if not inst.enabled:
                self.synth.send('control_change', channel=15, control=120, value=0)
        elif kind == 'calibrate':
            for hand in ((value,) if value in self.hands else self.hands):
                state = self.hands[hand]
                if state.last_sample is not None and now - state.last_sample < 0.8:
                    state.mapper.calibrate(now)
                    inst.set_available(hand, False, now)
        elif kind in ('key', 'scale', 'octave_up', 'octave_down', 'inversion', 'seventh',
                      'flip_roll', 'flip_gate', 'range'):
            inst.configure(now, kind, value)
        elif kind == 'mute':
            self.synth.muted = not self.synth.muted
        elif kind == 'volume':
            self.synth.volume = max(0, min(1, self.synth.volume + value))
        elif kind == 'test_sound':
            if self.synth.stream is None:
                self.status = self.audio_error or 'Local audio is disabled. Start without --no-audio.'
            elif self.synth.muted:
                self.status = 'Local synth is muted. Click UNMUTE SYNTH, then TEST SOUND.'
            elif self.synth.volume == 0:
                self.status = 'Local volume is zero. Press ] to raise it, then TEST SOUND.'
            else:
                self.synth.send('test_tone')
                self.status = 'Test tone sent to {}. Watch input is not needed for this test.'.format(self.audio_device_name)
        elif kind == 'record':
            if self.recorder.active:
                self._finish_recording(now)
            elif self.source == 'idle':
                self.status = 'Connect the watches or start DEMO before recording.'
            else:
                self.recorder.start(now, self.source)
                for hand, program in PROGRAMS.items():
                    self.recorder.event(now, 'program_change',
                                        channel=inst.parts[hand].channel, program=program)
                # Capture currently held notes as well as subsequent changes.
                for part in inst.parts.values():
                    for control, cc_value in part.last_cc.items():
                        self.recorder.event(now, 'control_change', channel=part.channel,
                                            control=control, value=cc_value)
                    for note in part.active:
                        self.recorder.event(now, 'note_on', channel=part.channel, note=note,
                                            velocity=92 if part.channel == 0 else 78)
                self.status = 'Recording both hands. R saves MIDI + labeled sensor CSV.'
        elif kind == 'panic':
            inst.enabled = False
            inst.panic(now)
            self.synth.send('control_change', channel=15, control=120, value=0)

    def _sample(self, hand, packet, now):
        state = self.hands[hand]
        if state.last_sample is None:
            state.mapper.calibrate(now)
        state.last_sample = now
        state.arrivals.append(now)
        motion = state.mapper.update(packet, now)
        state.ready = state.mapper.calibrated
        self.instrument.set_available(hand, state.ready, now)
        self.instrument.update_motion(hand, motion, now)
        state.trace.append((motion.ax, motion.ay, motion.az))
        self.recorder.sample(now, packet, hand, state.device)

    def _run(self):
        self.instrument.setup(time.monotonic())
        try:
            while not self.stopping.is_set():
                now = time.monotonic()
                while True:
                    try:
                        kind, value = self.commands.get_nowait()
                    except queue.Empty:
                        break
                    self._handle_command(kind, value, now)
                now = time.monotonic()
                if self.source == 'demo':
                    elapsed = now - self.demo_started
                    sample = int(elapsed * 55)
                    if sample != self.last_demo_sample:
                        self.last_demo_sample = sample
                        for hand in self.hands:
                            self._sample(hand, duo_demo_packet(elapsed, hand), now)
                while True:
                    try:
                        generation, hand, kind, value, arrived = self.incoming.get_nowait()
                    except queue.Empty:
                        break
                    if generation != self.generation:
                        continue
                    state = self.hands[hand]
                    if kind == 'packet':
                        if now - arrived < 0.8:
                            self._sample(hand, value, arrived)
                    elif kind == 'status':
                        state.status = value.split('\n')[0]
                    elif kind == 'unavailable':
                        state.last_sample = None
                        state.ready = False
                        state.mapper.calibration_until = None
                        state.mapper.calibrated = False
                        self.instrument.set_available(hand, False, now)
                hand_snapshots = {}
                for hand, state in self.hands.items():
                    fresh = state.last_sample is not None and now - state.last_sample < 0.8
                    state.ready = fresh and state.mapper.calibrated
                    self.instrument.set_available(hand, state.ready, now)
                    part = self.instrument.parts[hand]
                    arrivals = list(state.arrivals)
                    rate = ((len(arrivals) - 1) / (arrivals[-1] - arrivals[0])
                            if fresh and len(arrivals) > 1 and arrivals[-1] > arrivals[0] else 0)
                    labels = self.instrument.labels(hand)
                    hand_status = state.status
                    if not fresh and state.last_sample is not None:
                        hand_status = 'No recent packets. This hand is silent; W reconnects.'
                    hand_snapshots[hand] = dict(ready=state.ready, fresh=fresh, rate=rate,
                        status=hand_status, device=state.device, motion=part.motion,
                        labels=labels, selected=labels[part.index] if part.index >= 0 else '—',
                        index=part.index, notes=self.instrument.selection(hand), active=part.active,
                        gate=part.gate, armed=part.armed,
                        calibrating=fresh and state.mapper.calibration_until is not None,
                        calibration_error=state.mapper.calibration_error, trace=list(state.trace),
                        octave=part.octave, inversion=part.inversion, seventh=part.seventh,
                        flip_roll=part.flip_roll, flip_gate=part.flip_gate)
                self.snapshot = dict(source=self.source, status=self.status, hands=hand_snapshots,
                    key=KEYS[self.instrument.key][0], scale=self.instrument.scale,
                    range=self.instrument.range_degrees, enabled=self.instrument.enabled,
                    recording=self.recorder.active, saved=self.saved, midi=self.midi_status,
                    audio_error=self.audio_error, muted=self.synth.muted, volume=self.synth.volume,
                    audio_device=self.audio_device_name,
                    peak=self.synth.peak, underflows=self.synth.underflows)
                self.stopping.wait(0.005)
        except Exception as error:
            self.snapshot = dict(self.snapshot, status='Engine stopped: ' + str(error))
        finally:
            now = time.monotonic()
            if self.bluetooth is not None:
                self.bluetooth.stop()
            self.instrument.panic(now)
            self._finish_recording(now)

    def close(self):
        self.stopping.set()
        self.thread.join(timeout=6)
        self.synth.close()
        if self.port is not None:
            self.port.reset()
            self.port.close()
