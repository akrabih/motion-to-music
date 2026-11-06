"""Portable MIDI, sensor CSV, and reproducible local audio exports."""

import csv
from datetime import datetime
import json
from pathlib import Path
import wave

import mido
import numpy as np

from motion_music.synth import Synth


class Recorder:
    def __init__(self):
        self.started = None
        self.events = []
        self.samples = []
        self.source = ""

    @property
    def active(self):
        return self.started is not None

    def start(self, now, source):
        self.started = now
        self.source = source
        self.events = []
        self.samples = []

    def event(self, now, kind, **data):
        if self.active:
            self.events.append(dict(t=max(0, now - self.started), kind=kind, **data))

    def sample(self, now, packet, hand=None, device=""):
        if self.active:
            self.samples.append((now - self.started, packet.timestamp_ms, packet.ax, packet.ay,
                                 packet.az, packet.gx, packet.gy, packet.gz, packet.role,
                                 packet.buttons, packet.battery,
                                 hand or ("L" if packet.role == 0 else "R"), device))

    def stop(self, now, directory="recordings"):
        if not self.active:
            return None
        duration = max(0, now - self.started)
        for channel in (0, 1, 2, 9):
            self.event(now, "control_change", channel=channel, control=123, value=0)
        self.started = None
        folder = Path(directory) / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        folder.mkdir(parents=True, exist_ok=False)
        session = dict(version=2, source=self.source, duration=duration,
                       timebase="seconds", events=self.events)
        (folder / "session.json").write_text(json.dumps(session, indent=2) + "\n")
        with (folder / "motion.csv").open("w", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(("elapsed_s", "watch_epoch_ms", "ax_g", "ay_g", "az_g", "gx", "gy", "gz",
                             "role", "buttons", "battery", "hand", "device"))
            writer.writerows(self.samples)
        save_midi(session, folder / "performance.mid")
        return folder


def save_midi(session, destination):
    # Constant 120-BPM metadata gives an exact seconds-to-ticks conversion.
    # Performed note timing already incorporates the instrument's tempo changes.
    midi = mido.MidiFile(ticks_per_beat=480)
    track = mido.MidiTrack()
    midi.tracks.append(track)
    track.append(mido.MetaMessage("track_name", name="Motion to Music"))
    track.append(mido.MetaMessage("set_tempo", tempo=500000))
    last_tick = 0
    for event in sorted(session["events"], key=lambda e: e["t"]):
        tick = int(round(event["t"] * 960))
        data = {k: v for k, v in event.items() if k not in ("kind", "t")}
        track.append(mido.Message(event["kind"], time=max(0, tick - last_tick), **data))
        last_tick = tick
    track.append(mido.MetaMessage("end_of_track", time=max(0, int(session["duration"] * 960) - last_tick)))
    midi.save(str(destination))


def render_wav(session, destination, sample_rate=48000):
    synth = Synth(sample_rate)
    events = sorted(session["events"], key=lambda e: e["t"])
    total_frames = int((session["duration"] + 1) * sample_rate)
    cursor = index = 0
    with wave.open(str(destination), "wb") as audio:
        audio.setnchannels(2)
        audio.setsampwidth(2)
        audio.setframerate(sample_rate)
        while cursor < total_frames:
            while index < len(events) and round(events[index]["t"] * sample_rate) <= cursor:
                event = events[index]
                synth.send(event["kind"], **{k: v for k, v in event.items() if k not in ("kind", "t")})
                index += 1
            boundary = round(events[index]["t"] * sample_rate) if index < len(events) else total_frames
            frames = min(512, total_frames - cursor, max(1, boundary - cursor))
            block = synth.render(frames)
            audio.writeframesraw((np.clip(block, -1, 1) * 32767).astype("<i2").tobytes())
            cursor += frames
