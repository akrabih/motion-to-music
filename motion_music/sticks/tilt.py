"""Button-controlled scale instrument for two M5StickC Plus2 devices."""
import argparse
import math
import queue
import time
from pathlib import Path

KEYS = (
    ('C major', 60, (0, 2, 4, 5, 7, 9, 11), ('C', 'D', 'E', 'F', 'G', 'A', 'B')),
    ('E minor', 64, (0, 2, 3, 5, 7, 8, 10), ('E', 'F#', 'G', 'A', 'B', 'C', 'D')),
    ('F minor', 65, (0, 2, 3, 5, 7, 8, 10), ('F', 'G', 'Ab', 'Bb', 'C', 'Db', 'Eb')),
)
SAMPLE_GAP = 0.20
A_HELD = 1
MIN_STEP, MAX_STEP = -7, 14

CONFIG_PATH = Path(__file__).resolve().parents[2] / 'tilt.yaml'


def load_degrees(path):
    import yaml

    try:
        config = yaml.safe_load(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, yaml.YAMLError) as error:
        raise ValueError(f'Could not read {path}: {error}') from error
    degrees = config.get('degrees_per_step') if isinstance(config, dict) else None
    if type(degrees) not in (int, float) or not math.isfinite(degrees) or degrees <= 0:
        raise ValueError(f'{path}: degrees_per_step must be a finite positive number')
    return degrees


class TiltInstrument:
    def __init__(self, degrees, axis='x', direction=1):
        self.degrees = degrees
        self.gyro = 'g' + axis
        self.direction = direction
        self.key = 0
        self.step = 0
        self.angle = 0.0
        self.previous = {}
        self.motion = 0.0
        self.bpm = 80.0
        self.beat = 0
        self.next_beat = 0.0

    @property
    def preview(self):
        offset = math.floor(abs(self.angle) / self.degrees + 0.5)
        return min(MAX_STEP, max(MIN_STEP, self.step + int(math.copysign(offset, self.angle))))

    def pitch(self, step):
        _, root, intervals, _ = KEYS[self.key]
        octave, degree = divmod(step, 7)
        return root + 12 * octave + intervals[degree]

    def label(self, step):
        return f'{KEYS[self.key][3][step % 7]}{self.pitch(step) // 12 - 1}'

    def disconnect(self, role):
        self.previous.pop(role, None)
        if role == 'RH':
            self.angle = 0.0
        else:
            self.motion = 0.0

    def feed(self, role, packet, now):
        held = bool(packet.buttons & A_HELD)
        if role == 'LH':
            value = math.sqrt(packet.ax ** 2 + packet.ay ** 2 + packet.az ** 2)
        else:
            value = self.direction * getattr(packet, self.gyro)
            if abs(value) < 2:
                value = 0.0
        if not math.isfinite(value):
            self.disconnect(role)
            return None
        previous = self.previous.get(role)
        if previous and now <= previous[0]:
            return None
        self.previous[role] = (now, held, value)
        if previous is None or now - previous[0] > SAMPLE_GAP:
            # Require a fresh press after a gap, even if the stick reconnects held.
            self.previous[role] = (now, None if held else False, value)
            if role == 'RH':
                self.angle = 0.0
            else:
                self.motion = 0.0
            return None
        before, was_held, last = previous
        dt = now - before
        if held and was_held is None:
            self.previous[role] = (now, None, value)
            return None
        if role == 'LH':
            target = min(1.0, max(0.0, (abs(value - 1.0) - 0.04) / 0.45))
            self.motion += (target - self.motion) * (1 - math.exp(-dt / 0.35))
            if held and was_held is False:
                self.key = (self.key + 1) % len(KEYS)
            return None
        if held and was_held is False:
            self.angle = 0.0
        if was_held:
            self.angle += (last + value) * dt / 2
            if not held:
                self.step = self.preview
                self.angle = 0.0
                return self.pitch(self.step)
        return None

    def backing(self, now, dt):
        previous = self.previous.get('LH')
        if previous is None or now - previous[0] > SAMPLE_GAP:
            self.motion = 0.0
        target = 80 + 48 * self.motion
        self.bpm += (target - self.bpm) * (1 - math.exp(-dt / 0.45))
        if now < self.next_beat:
            return None
        self.next_beat = now + 60 / self.bpm
        degrees = (0, 4, 2, 4)
        note = self.pitch(degrees[self.beat] - 7)
        self.beat = (self.beat + 1) % len(degrees)
        return note


def build_sounds(pygame):
    import numpy as np

    rate = pygame.mixer.get_init()[0]
    t = np.arange(int(rate * 0.35)) / rate
    envelope = np.minimum(t / .008, 1) * np.exp(-9 * t) * np.minimum((.35 - t) / .035, 1)
    sounds = {}
    for root in range(36, 90):
        phase = 2 * np.pi * 440 * 2 ** ((root - 69) / 12) * t
        signal = (np.sin(phase) + .22 * np.sin(2 * phase) + .09 * np.sin(3 * phase)) * envelope
        sounds[root] = pygame.sndarray.make_sound((signal * 14000).astype(np.int16))
    return sounds


def run(args, jam=None):
    import pygame
    from motion_music.sticks.accompaniment import AccompanimentGuide
    from motion_music.sticks.mapping import STICKS
    from motion_music.bluetooth import BluetoothPair

    guide = AccompanimentGuide() if jam else None
    instrument = TiltInstrument(args.degrees, args.axis, -1 if args.invert else 1)
    events = queue.SimpleQueue()
    status = {role: 'Waiting for packets' for role in STICKS}

    def connect():
        return BluetoothPair(STICKS, lambda role, packet: events.put((role, 'packet', packet, time.monotonic())),
                             lambda role, message: events.put((role, 'status', message, None)),
                             lambda role: events.put((role, 'lost', None, None)), retry=True)

    pygame.mixer.init(frequency=44100, size=-16, channels=1, buffer=256, allowedchanges=0)
    pygame.display.init()
    pygame.font.init()
    pygame.mixer.set_num_channels(8)
    pygame.mixer.set_reserved(2)
    melody = pygame.mixer.Channel(1)
    bass = pygame.mixer.Channel(0)
    bass.set_volume(.16)
    sounds = build_sounds(pygame)
    screen = pygame.display.set_mode((900, 450))
    pygame.display.set_caption('Tilt to Tune')
    title = pygame.font.Font(None, 49)
    font = pygame.font.Font(None, 27)
    clock = pygame.time.Clock()
    receiver = None
    previous_time = time.monotonic()
    playing = True
    muted = False

    def enabled_pitch(pitch):
        if pitch is not None and not muted:
            melody.play(sounds[pitch])
            if guide is not None:
                guide.play(pitch, time.monotonic())

    try:
        if not args.demo:
            receiver = connect()
        while playing:
            now = time.monotonic()
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    playing = False
                elif event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        playing = False
                    elif event.key == pygame.K_SPACE:
                        muted = not muted
                        pygame.mixer.stop()
                        if guide is not None:
                            guide.clear()
                    elif args.demo and event.key == pygame.K_k:
                        instrument.key = (instrument.key + 1) % len(KEYS)
                    elif args.demo and event.key == pygame.K_RETURN:
                        enabled_pitch(instrument.pitch(instrument.step))
                    elif args.demo and event.key in (pygame.K_LEFT, pygame.K_RIGHT):
                        offset = 1 if event.key == pygame.K_RIGHT else -1
                        instrument.step = min(MAX_STEP, max(MIN_STEP, instrument.step + offset))
                        enabled_pitch(instrument.pitch(instrument.step))
                    elif event.key == pygame.K_w and receiver:
                        receiver.stop()
                        if guide is not None:
                            guide.clear()
                        events = queue.SimpleQueue()
                        for role in STICKS:
                            instrument.disconnect(role)
                        receiver = connect()
            while not events.empty():
                role, kind, value, timestamp = events.get_nowait()
                if kind == 'lost':
                    instrument.disconnect(role)
                    if role == 'RH' and guide is not None:
                        guide.clear()
                    status[role] = 'Disconnected'
                elif kind == 'status':
                    status[role] = str(value)
                elif now - timestamp <= SAMPLE_GAP:
                    status[role] = 'Receiving'
                    enabled_pitch(instrument.feed(role, value, timestamp))
            if not playing:
                break
            now = time.monotonic()
            note = instrument.backing(now, now - previous_time)
            previous_time = now
            bpm = instrument.bpm
            if jam:
                bpm = guide.tempo(now, instrument.bpm)
                bridge, child = jam
                if child.poll() is not None:
                    backing_status = 'Magenta closed | Melody only'
                else:
                    ready = bridge.poll(now)
                    backing_status = 'Magenta accompaniment' if ready else 'Waiting for Magenta | Melody still playable'
                    bridge.send(guide.state(now, instrument.bpm))
            else:
                backing_status = 'Local accompaniment'
                if note is not None and not muted:
                    bass.play(sounds[note])

            screen.fill((19, 24, 35))
            def draw(label, x, y, face=font, color=(230, 235, 246)):
                screen.blit(face.render(label, True, color), (x, y))
            draw(KEYS[instrument.key][0], 28, 22, title)
            draw(backing_status, 290, 34)
            draw(f'{instrument.label(instrument.step)} anchor    {instrument.label(instrument.preview)} selected'
                 f'    {instrument.angle:+.1f}°    {bpm:.0f} BPM', 28, 86)
            start = min(7, max(MIN_STEP, instrument.preview - 3))
            for index in range(8):
                step = start + index
                x = 28 + 106 * index
                selected = step == instrument.preview
                pygame.draw.rect(screen, (45, 101, 94) if selected else (45, 55, 74),
                                 (x, 140, 96, 102), border_radius=8)
                draw(instrument.label(step), x + 14, 178)
            draw('Right A: hold, twist, release to play. Left A: tap to change key.', 28, 276)
            tempo_help = 'Both hands guide the beat.' if jam else 'Left movement changes backing tempo.'
            draw(f'{tempo_help} Space silences. Esc exits.', 28, 307)
            for index, (role, name) in enumerate(STICKS.items()):
                detail = 'Keyboard demo' if args.demo else status[role]
                draw(f'{name}: {detail[:56]}', 28, 344 + 27 * index)
            if args.demo:
                draw('Demo: Left/Right plays adjacent notes. Enter repeats. K changes key.', 28, 407)
            pygame.display.flip()
            clock.tick(90)
    finally:
        if receiver:
            receiver.stop()
        pygame.quit()


def main():
    import fcntl
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--demo', action='store_true', help='Play using the computer keyboard')
    parser.add_argument('--degrees', type=float, help='Override degrees_per_step from tilt.yaml')
    parser.add_argument('--axis', choices=('x', 'y', 'z'), default='x', help='Gyro axis for the twist')
    parser.add_argument('--invert', action='store_true', help='Reverse twist direction')
    parser.add_argument('--app', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--model', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--resources', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    jam_paths = (args.app, args.model, args.resources)
    if any(jam_paths) and not all(jam_paths):
        parser.error('Magenta requires an app, model, and resources together')
    if args.degrees is None:
        try:
            args.degrees = load_degrees(CONFIG_PATH)
        except ValueError as error:
            parser.error(str(error))
    if not math.isfinite(args.degrees) or args.degrees <= 0:
        parser.error('--degrees must be finite and positive')
    lock_path = Path(__file__).resolve().parents[2] / '.sticks.lock'
    with lock_path.open('a+') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.exit(1, 'Close the other stick receiver first.\n')
        if all(jam_paths):
            from motion_music.sticks.accompaniment import launch_jam

            with launch_jam(*jam_paths) as jam:
                run(args, jam)
        else:
            run(args)


if __name__ == '__main__':
    main()
