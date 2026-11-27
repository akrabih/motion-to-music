"""Local stereo synthesizer shared by live playback and WAV rendering."""

from dataclasses import dataclass
import math
import queue

import numpy as np


@dataclass
class Voice:
    channel: int
    note: int
    velocity: float
    program: int
    age: int = 0
    released: int = -1


class Synth:
    def __init__(self, sample_rate=48000):
        self.sample_rate = sample_rate
        self.commands = queue.SimpleQueue()
        self.voices = []
        self.programs = {0: 80, 1: 89, 2: 38}
        self.brightness = [0.6] * 16
        self.expression = [0.85] * 16
        self.pan = [0.0] * 16
        self.wet = 0.0
        self.volume = 0.65
        self.muted = False
        self.delay = np.zeros((int(sample_rate * 0.37), 2), dtype=np.float32)
        self.delay_cursor = 0
        self.random = np.random.default_rng(7)
        self.peak = 0.0
        self.underflows = 0
        self.stream = None

    def send(self, kind, **data):
        self.commands.put((kind, data))

    def _drain(self):
        while True:
            try:
                kind, data = self.commands.get_nowait()
            except queue.Empty:
                break
            channel = data.get("channel", 0)
            if kind == "test_tone":
                self.voices = [v for v in self.voices if v.channel != 15]
                self.voices.append(Voice(15, 72, 0.65, 11,
                                         released=int(self.sample_rate * 0.35)))
            elif kind == "note_on" and data.get("velocity", 0) > 0:
                self.voices.append(Voice(channel, data["note"], data["velocity"] / 127,
                                         self.programs.get(channel, 11)))
                self.voices = self.voices[-48:]
            elif kind in ("note_off", "note_on"):
                for voice in self.voices:
                    if voice.channel == channel and voice.note == data["note"] and voice.released < 0:
                        voice.released = voice.age
            elif kind == "program_change":
                self.programs[channel] = data["program"]
            elif kind == "control_change":
                control, value = data["control"], data["value"]
                if control in (120, 123):
                    self.voices = [v for v in self.voices if v.channel != channel]
                    self.delay.fill(0)
                else:
                    if control == 74:
                        self.brightness[channel] = value / 127
                    elif control == 11:
                        self.expression[channel] = value / 127
                    elif control == 10:
                        self.pan[channel] = (value - 64) / 64

    def render(self, frames):
        self._drain()
        output = np.zeros((frames, 2), dtype=np.float32)
        alive = []
        sr = self.sample_rate
        for voice in self.voices:
            t = (voice.age + np.arange(frames, dtype=np.float64)) / sr
            frequency = 440 * 2 ** ((voice.note - 69) / 12)
            if voice.channel == 9:
                if voice.note == 36:
                    signal = np.sin(2 * np.pi * (48 * t + 5 * (1 - np.exp(-t * 30))))
                    envelope = np.exp(-t * 16)
                elif voice.note == 38:
                    signal = 0.7 * self.random.uniform(-1, 1, frames) + 0.3 * np.sin(2 * np.pi * 180 * t)
                    envelope = np.exp(-t * 22)
                elif voice.note == 45:
                    phase = 2 * np.pi * (95 * t + 2.1 * (1 - np.exp(-t * 23)))
                    signal = 0.85 * np.sin(phase) + 0.15 * np.sin(1.57 * phase)
                    envelope = np.minimum(t / .003, 1) * np.exp(-t * 15)
                elif voice.note == 49:
                    noise = self.random.uniform(-1, 1, frames + 1)
                    ring = np.sin(2 * np.pi * 2710 * t) + np.sin(2 * np.pi * 4133 * t)
                    signal = .33 * np.diff(noise) + .10 * ring
                    envelope = np.minimum(t / .005, 1) * np.exp(-t * 11)
                else:
                    noise = self.random.uniform(-1, 1, frames + 1)
                    signal = np.diff(noise) * 0.45
                    envelope = np.exp(-t * 75)
                gain, pan, lifetime = 0.25, 0.0, 0.65
            elif voice.channel == 1:
                signal = (np.sin(2 * np.pi * frequency * t) +
                          0.35 * np.sin(2 * np.pi * frequency * 1.003 * t) +
                          0.13 * np.sin(2 * np.pi * frequency * 2 * t))
                envelope = (1 - np.exp(-t * 18)) * 0.85
                gain, pan, lifetime = 0.09, self.pan[voice.channel], math.inf
            elif voice.channel == 2:
                signal = np.sin(2 * np.pi * frequency * t) + 0.18 * np.sin(2 * np.pi * frequency * 2 * t)
                envelope = np.minimum(t / 0.008, 1) * np.exp(-t * 3)
                gain, pan, lifetime = 0.23, 0.0, 2.0
            elif voice.program == 80:
                signal = np.sin(2 * np.pi * frequency * t)
                for harmonic in (2, 3, 4, 5):
                    if frequency * harmonic < sr * 0.45:
                        signal += self.brightness[voice.channel] ** (harmonic / 2) / harmonic * np.sin(2 * np.pi * frequency * harmonic * t)
                envelope = np.minimum(t / 0.01, 1) * 0.85
                gain, pan, lifetime = 0.15, self.pan[voice.channel], math.inf
            else:
                phase = 2 * np.pi * frequency * t
                signal = np.sin(phase + (0.5 + 2 * self.brightness[voice.channel]) * np.exp(-t * 5) * np.sin(phase * 2))
                signal += 0.15 * np.sin(phase * 3) * np.exp(-t * 6)
                envelope = np.minimum(t / 0.004, 1) * np.exp(-t * (3 if voice.program == 11 else 5))
                gain, pan, lifetime = 0.19, self.pan[voice.channel], 3.0
            if voice.released >= 0 and voice.channel != 9:
                release_time = (voice.age + np.arange(frames) - voice.released) / sr
                envelope *= np.exp(-np.maximum(release_time, 0) * 35)
            signal *= envelope * gain * voice.velocity
            signal *= self.expression[voice.channel]
            angle = (pan + 1) * math.pi / 4
            output[:, 0] += signal * math.cos(angle)
            output[:, 1] += signal * math.sin(angle)
            voice.age += frames
            if t[-1] < lifetime and (voice.age < int(0.02 * sr) or envelope[-1] > 0.0001):
                alive.append(voice)
        self.voices = alive
        indices = (self.delay_cursor + np.arange(frames)) % len(self.delay)
        echo = self.delay[indices].copy()
        self.delay[indices] = output + echo[:, ::-1] * 0.35
        self.delay_cursor = (self.delay_cursor + frames) % len(self.delay)
        output += echo * self.wet
        output = (np.tanh(output * 1.35) * 0.7 * (0 if self.muted else self.volume)).astype(np.float32)
        self.peak = float(np.max(np.abs(output)))
        return output

    def start(self, device=None):
        import sounddevice as sd

        def callback(outdata, frames, _time, status):
            if status:
                self.underflows += 1
            outdata[:] = self.render(frames)

        self.stream = sd.OutputStream(samplerate=self.sample_rate, blocksize=256,
                                      channels=2, dtype="float32", device=device,
                                      callback=callback, latency="low")
        self.stream.start()

    def close(self):
        if self.stream is not None:
            self.stream.stop()
            self.stream.close()
            self.stream = None
