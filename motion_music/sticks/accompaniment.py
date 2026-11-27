"""Guide Magenta Jam with the notes played by Tilt to Tune."""
from contextlib import contextmanager
import os
import plistlib
import socket
import subprocess

from motion_music.sticks.bridge import Bridge

ACOUSTIC_PROMPT = (
    'Acoustic cinematic accompaniment. Warm piano chords and soft bass follow the live melody. '
    'Legato strings harmonize with the piano and answer in the gaps. '
    'Brushed percussion supports the pulse. Develop simple motifs with chord inversions and dynamics. '
    'If a phrase suggests a familiar song, echo its harmonic feel. Keep the live melody in front.'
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

    def play(self, pitch, now):
        repeated = pitch == self.pitch and now < self.note_on + NOTE_LENGTH
        self.pitch = pitch
        self.last_release = now
        self.note_on = now + RETRIGGER_GAP if repeated else now

    def state(self, now, bpm, beat=False):
        active = self.last_release is not None and now - self.last_release < 2 * 60 / bpm
        notes = []
        if active:
            if beat:
                self.bass_pitch = self.pitch - 12
                self.bass_until = now + BEAT_PULSE
            if self.note_on <= now < self.note_on + NOTE_LENGTH:
                notes.append(self.pitch)
            if self.bass_pitch is not None and now < self.bass_until:
                notes.append(self.bass_pitch)
        return dict(notes=sorted(set(notes)), playing=active, volume=-26.0,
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
