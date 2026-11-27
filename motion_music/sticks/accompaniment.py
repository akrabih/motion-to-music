"""Guide Magenta Jam with the notes played by Tilt to Tune."""
from collections import deque
from contextlib import contextmanager
import os
import plistlib
import socket
from statistics import median
import subprocess

from motion_music.sticks.bridge import Bridge

ACOUSTIC_PROMPT = (
    'Follow the live melody and rhythmic cues with a steady beat. Choose guitar, violin, piano, '
    'bass or a blend to fit the phrase. Keep the parts in harmony with each other and the melody. '
    'Use light percussion and fills in gaps. If a phrase feels familiar, echo its harmonic style. '
    'Keep the live melody clearly in front, with quiet backing and no competing lead.'
)
RETRIGGER_GAP = 0.06
NOTE_LENGTH = 0.28
BEAT_PULSE = 0.16


class AccompanimentGuide:
    def __init__(self):
        self.clear()

    def clear(self):
        self.pitch = None
        self.last_release = None
        self.note_on = 0.0
        self.bass_pitch = None
        self.bass_until = 0.0
        self.intervals = deque(maxlen=5)
        self.next_beat = None

    def play(self, pitch, now):
        repeated = pitch == self.pitch and now < self.note_on + NOTE_LENGTH
        if self.last_release is not None:
            interval = now - self.last_release
            if 0.18 <= interval <= 1.25:
                self.intervals.append(interval)
            elif interval > 1.25:
                self.intervals.clear()
                self.next_beat = None
        if pitch != self.pitch:
            self.bass_pitch = None
        self.pitch = pitch
        self.last_release = now
        self.note_on = now + RETRIGGER_GAP if repeated else now

    def tempo(self, now, left_bpm):
        if len(self.intervals) < 2 or now - self.last_release > 1.25:
            return left_bpm
        right_bpm = max(60, min(160, 60 / median(self.intervals)))
        return 0.7 * right_bpm + 0.3 * left_bpm

    def state(self, now, left_bpm):
        bpm = self.tempo(now, left_bpm)
        active = self.last_release is not None and now - self.last_release < 2 * 60 / bpm
        notes = []
        if active:
            if self.next_beat is None or now >= self.next_beat:
                self.next_beat = now + 60 / bpm
                self.bass_pitch = self.pitch - 12
                self.bass_until = now + BEAT_PULSE
            if self.note_on <= now < self.note_on + NOTE_LENGTH:
                notes.append(self.pitch)
            if self.bass_pitch is not None and now < self.bass_until:
                notes.append(self.bass_pitch)
        else:
            self.next_beat = None
        return dict(notes=sorted(set(notes)), playing=active, volume=-30.0,
                    guidance=2.5, volume_active=True, guidance_active=True, style_step=0)


@contextmanager
def launch_jam(app, model, resources):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as reserve:
        reserve.bind(('127.0.0.1', 0))
        port = reserve.getsockname()[1]
    bridge = Bridge(port)
    child = None
    try:
        env = dict(os.environ, MOTION_WATCH_PORT=str(port), MOTION_WATCH_TOKEN=bridge.token,
                   MOTION_WATCH_MODEL=str(model), MOTION_WATCH_RESOURCES=str(resources),
                   MOTION_ACCOMPANIMENT_PROMPT=ACOUSTIC_PROMPT)
        info = plistlib.loads((app / 'Contents/Info.plist').read_bytes())
        executable = app / 'Contents/MacOS' / info['CFBundleExecutable']
        log_path = app.parent / 'tilt-jam.log'
        with log_path.open('w') as log:
            child = subprocess.Popen([str(executable)], env=env, stdout=log, stderr=log)
        print(f'Tilt Magenta startup log: {log_path}', flush=True)
        yield bridge, child
    finally:
        try:
            bridge.send(AccompanimentGuide().state(0, 80))
        except OSError:
            # Jam may have exited before the final silence snapshot.
            pass
        finally:
            bridge.close()
            if child is not None and child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
