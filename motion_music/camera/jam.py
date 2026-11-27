"""Webcam instrument for Magenta Jam, with an explicit camera-free demo."""
import argparse
from contextlib import contextmanager
import fcntl
import math
import os
from pathlib import Path
import plistlib
import signal
import socket
import subprocess
import time

from motion_music.camera.instrument import CameraInstrument, CHORDS, CHORD_BOUNDS, Hand, NOTE_NAMES
from motion_music.camera.vision import BodyTracker, CONNECTIONS, HandTracker, Webcam
from motion_music.camera.body import BodyInstrument, POSE_TIMEOUT, demo_pose
from motion_music.camera.body_view import draw_body
from motion_music.camera.flow import FlowInstrument, flow_demo_pose
from motion_music.camera.leg_styles import LegReceiver, LegStyles
from motion_music.sticks.bridge import Bridge

LOCK = Path(__file__).resolve().parents[2] / '.sticks.lock'
COLORS = {'Left': (247, 174, 103), 'Right': (105, 235, 192)}


@contextmanager
def native_jam(app, model, resources):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as reservation:
        reservation.bind(('127.0.0.1', 0))
        port = reservation.getsockname()[1]
    bridge = Bridge(port)
    log_path = app.parent / 'camera-app.log'
    try:
        info = plistlib.loads((app / 'Contents/Info.plist').read_bytes())
        env = dict(os.environ, MOTION_WATCH_PORT=str(port), MOTION_WATCH_TOKEN=bridge.token,
                   MOTION_WATCH_MODEL=str(model), MOTION_WATCH_RESOURCES=str(resources))
        with log_path.open('w') as log:
            process = subprocess.Popen([str(app / 'Contents/MacOS' / info['CFBundleExecutable'])],
                                       env=env, stdout=log, stderr=log)
            print(f'MRT2 startup log: {log_path}', flush=True)
            try:
                yield bridge, process, log_path
            finally:
                # On exit, send silence even when the last frame was a held pinch.
                try:
                    bridge.send(dict(notes=[], playing=False, style_step=0, volume=-60.,
                                     volume_active=False, guidance=0., guidance_active=False))
                finally:
                    if process.poll() is None:
                        process.terminate()
                        try:
                            process.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait()
    finally:
        bridge.close()


def demo_hands(elapsed):
    phase = elapsed % 8.
    if phase >= 6.8:
        return {}
    chord_x = (.24, .36, .50, .12)[int(elapsed / 8.) % 4]
    y = .51 + .27 * math.cos(max(0., phase - 1.5) * .95)
    return {'Left': Hand(chord_x, .54, .14 if .8 < phase < 1.45 else .7),
            'Right': Hand(.75, y, .15 if 1.5 < phase < 6.0 else .7)}


def draw(pygame, screen, fonts, instrument, hands, rgb, now, ack, status, demo, setup):
    title, font, small = fonts
    ink, muted = (236, 241, 246), (160, 179, 195)
    screen.fill((19, 25, 35))

    def text(label, x, y, face=font, color=ink):
        screen.blit(face.render(str(label), True, color), (x, y))

    text('Motion to Music  /  Camera', 24, 20, title)
    text(status, 24, 62, small, muted)
    if setup:
        text(setup, 24, 85, small, COLORS['Right'])
    panel = pygame.Rect(24, 112, 690, 468)
    pygame.draw.rect(screen, (30, 39, 52), panel, border_radius=12)
    view = panel
    if rgb is not None:
        height, width = rgb.shape[:2]
        source = pygame.image.frombuffer(rgb.tobytes(), (width, height), 'RGB')
        view = pygame.Rect(0, 0, width, height).fit(panel)
        view.center = panel.center
        screen.blit(pygame.transform.smoothscale(source, view.size), view)
    elif demo:
        text('SIMULATED HANDS', 40, 129, small, muted)

    def xy(x, y):
        return view.left + round(x * view.width), view.top + round(y * view.height)

    step = (instrument.low - instrument.high) / len(NOTE_NAMES)
    for index, name in enumerate(reversed(NOTE_NAMES)):
        y = instrument.high + index * step
        start, end = xy(.64, y), xy(.98, y)
        pygame.draw.line(screen, (88, 136, 120), start, end)
        text(name, end[0] - 23, end[1] + 2, small, COLORS['Right'])
    for index, (name, _) in enumerate(CHORDS):
        left, right = CHORD_BOUNDS
        x = left + index * (right - left) / len(CHORDS)
        begin = xy(x, .92)
        pygame.draw.line(screen, COLORS['Left'], begin, xy(x, .98))
        text(name, begin[0] + 8, begin[1] + 3, small, COLORS['Left'])

    for side, hand in hands.items():
        color = COLORS[side]
        if hand.points:
            points = [xy(*point) for point in hand.points]
            for a, b in CONNECTIONS:
                pygame.draw.line(screen, color, points[a], points[b], 2)
            for x, y in points:
                pygame.draw.circle(screen, color, (x, y), 3)
        center = xy(hand.x, hand.y)
        pygame.draw.circle(screen, color, center, 10, 2)
        text(side, center[0] + 13, center[1] - 14, small, color)

    for side, y in (('Right', 112), ('Left', 286)):
        pygame.draw.rect(screen, (30, 39, 52), (736, y, 290, 154), border_radius=12)
        text('RIGHT  /  MELODY' if side == 'Right' else 'LEFT  /  HARMONY', 754, y + 18, font, COLORS[side])
        gesture = instrument.gestures[side]
        lane = instrument.pitch_lane if side == 'Right' else instrument.chord_lane
        choices = NOTE_NAMES if side == 'Right' else tuple(name for name, _ in CHORDS)
        choice = choices[lane.index] if lane.index is not None else '—'
        if side == 'Left':
            choice = f'{CHORDS[instrument.chord][0]}   (aim: {choice})'
        text(choice, 754, y + 52, title)
        if not gesture.fresh(now):
            action = 'Show your hand'
        elif not gesture.armed:
            action = 'Open your fingers first'
        elif side == 'Left':
            action = 'Move sideways, then pinch'
        else:
            action = 'Playing — move up or down' if gesture.down else 'Pinch thumb and index to play'
        text(action, 754, y + 111, small, muted)
    prompt = ack.get('prompt') or 'Loading…'
    text('JAM STYLE', 754, 472, small, muted)
    # Preset names sometimes run long; clip by rendered width.
    while font.size(prompt)[0] > 268:
        prompt = prompt[:-2] + '…'
    text(prompt, 754, 497)
    text('1 Low pitch  ·  2 High pitch  ·  S Swap hands  ·  , / . Style  ·  Space Pause  ·  Esc Quit',
         24, 607, small, muted)
    pygame.display.flip()


def run(args):
    import pygame

    body = args.body
    flow = body and not args.practice
    if flow:
        instrument = FlowInstrument()
    elif body:
        instrument = BodyInstrument(practice=True)
    else:
        instrument = CameraInstrument()
    legs = LegStyles() if body and not args.no_legs else None
    receiver = None
    pygame.display.init()
    screen = pygame.display.set_mode((1050, 650))
    pygame.display.set_caption('' if body else 'Motion to Music — Hands')
    if not body or args.practice:
        pygame.font.init()
        fonts = tuple(pygame.font.Font(None, size) for size in (38, 25, 21))
    clock = pygame.time.Clock()
    webcam = None
    synth = None
    sounding_notes = set()
    sounding_bass = None
    local_controls = None
    demo = flow_demo_pose if flow else demo_pose if body else demo_hands
    try:
        if body:
            from sounddevice import PortAudioError
            from motion_music.synth import Synth

            synth = Synth()
            synth.volume = .62 if flow else .9
            try:
                synth.start()
            except PortAudioError as error:
                raise RuntimeError(f'Could not open the output for the camera instrument: {error}') from error
        with native_jam(args.app, args.model, args.resources) as (bridge, process, log_path):
            if not args.demo:
                webcam = Webcam(args.camera_index, args.tracking_model, BodyTracker if body else HandTracker)
                if legs is not None:
                    receiver = LegReceiver()
            deadline = time.monotonic() + 180.
            ready_since = None
            last_ready = False
            last_frame_time = None
            transport_seq = request_seq = 0
            swapped = False
            setup = ''
            while True:
                now = time.monotonic()
                for event in pygame.event.get():
                    if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE):
                        return 0
                    if event.type != pygame.KEYDOWN:
                        continue
                    if event.key == pygame.K_SPACE:
                        instrument.set_enabled(not instrument.enabled)
                        request_seq += 1
                    elif event.key == pygame.K_w and legs is not None and not args.demo:
                        if receiver is not None:
                            receiver.close()
                        legs = LegStyles()
                        receiver = LegReceiver()
                    elif not body and event.key == pygame.K_s:
                        swapped = not swapped
                        instrument.reset_gestures()
                        setup = 'Left and right swapped' if swapped else 'Original hand assignment'
                    elif not body and event.key in (pygame.K_1, pygame.K_2):
                        setup = instrument.calibrate(event.key == pygame.K_2, now)
                    elif event.key in (pygame.K_COMMA, pygame.K_PERIOD):
                        instrument.style_step += 1 if event.key == pygame.K_PERIOD else -1
                if process.poll() is not None:
                    code = process.returncode
                    reason = f'signal {signal.Signals(-code).name} ({-code})' if code < 0 else f'exit status {code}'
                    raise RuntimeError(f'Magenta Jam stopped ({reason}). See {log_path}')
                if webcam and webcam.error:
                    raise RuntimeError(webcam.error)
                ready = bridge.poll(now)
                ack = bridge.ack
                if ack.get('transport_seq', 0) > transport_seq:
                    transport_seq = ack['transport_seq']
                    if ack.get('controller_request_seq', 0) >= request_seq:
                        instrument.set_enabled(bool(ack.get('transport_playing')))
                if ready and not last_ready:
                    ready_since = now
                    instrument.reset_gestures()
                    print('MAGENTA READY — camera controls enabled', flush=True)
                if last_ready and not ready:
                    instrument.reset_gestures()
                last_ready = ready
                if ready:
                    deadline = now + 180.
                elif now > deadline:
                    raise RuntimeError(f'Magenta Jam did not become ready. See {log_path}')

                frame = webcam.latest if webcam else None
                timeout = POSE_TIMEOUT if body else .18
                elapsed = now - ready_since if ready_since is not None else None
                if args.demo:
                    observations = demo(elapsed) if elapsed is not None else None
                    frame_time = now
                else:
                    frame_time = frame.timestamp if frame else None
                    observations = frame.observations if frame and now - frame.timestamp <= timeout else None
                if not body:
                    observations = observations or {}
                    if swapped:
                        observations = {('Left' if key == 'Right' else 'Right'): hand for key, hand in observations.items()}
                if ready and frame_time != last_frame_time and frame_time is not None and now - frame_time <= timeout:
                    instrument.observe(observations, frame_time)
                    last_frame_time = frame_time
                if legs is not None:
                    if receiver is not None:
                        receiver.drain(legs, instrument.enabled and ready)
                    leg_turn = legs.tick(now, instrument.enabled and ready)
                    if leg_turn and not (instrument.tracked(now) and instrument.turn.available):
                        instrument.advance_style(now)
                state = instrument.tick(now)
                if synth is not None:
                    notes = set(instrument.local_notes(now)) if ready else set()
                    if flow and notes:
                        controls = instrument.local_controls()
                        if controls != local_controls:
                            expression, brightness = controls
                            synth.send('control_change', channel=0, control=11, value=expression)
                            synth.send('control_change', channel=0, control=74, value=brightness)
                            local_controls = controls
                    for note in sounding_notes - notes:
                        synth.send('note_off', channel=0, note=note)
                    for note in notes - sounding_notes:
                        synth.send('note_on', channel=0, note=note, velocity=89 if flow else 92)
                    sounding_notes = notes
                    bass = instrument.bass_hit(now) if flow and ready else None
                    if bass != sounding_bass:
                        if sounding_bass is not None:
                            synth.send('note_off', channel=2, note=sounding_bass.note)
                        if bass is not None:
                            synth.send('note_on', channel=2, note=bass.note, velocity=bass.velocity)
                        sounding_bass = bass
                bridge.send(dict(state, playing=state['playing'] and ready, notes=state['notes'] if ready else [],
                                 transport_request_seq=request_seq, transport_request_playing=instrument.enabled))
                rgb = frame.rgb if frame else None
                if body:
                    draw_body(pygame, screen, observations if args.demo else None, rgb,
                              practice=instrument.practice if args.practice else None,
                              step=instrument.step_feedback(now) if flow and ready else None, now=now,
                              fonts=fonts if args.practice else None, paused=not instrument.enabled)
                else:
                    source = 'Demo' if args.demo else webcam.status
                    transport = 'Paused' if not instrument.enabled else 'Jam ready' if ready else 'Loading Magenta…'
                    draw(pygame, screen, fonts, instrument, observations, rgb, now, ack,
                         f'{source}  ·  {transport}  ·  {len(observations)}/2 hands', args.demo, setup)
                clock.tick(50)
    finally:
        if receiver is not None:
            receiver.close()
        if webcam:
            webcam.close()
        if synth is not None:
            synth.close()
        pygame.quit()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--app', type=Path, required=True)
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--resources', type=Path, required=True)
    parser.add_argument('--tracking-model', '--hand-model', type=Path)
    parser.add_argument('--body', action='store_true', help='Track full-body movement')
    parser.add_argument('--no-legs', action='store_true', help='Skip 01 leg-stick Bluetooth')

    parser.add_argument('--camera-index', type=int, default=0)
    parser.add_argument('--demo', action='store_true')
    parser.add_argument('--practice', action='store_true', help='Show a guided full-body practice phrase')
    args = parser.parse_args()
    if args.practice and not args.body:
        parser.error('--practice requires --body')
    if not args.demo and (args.tracking_model is None or not args.tracking_model.is_file()):
        parser.error('--tracking-model must point to the MediaPipe Landmarker model')
    with LOCK.open('a+') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('Close the other Motion to Music window before starting camera mode.')
        return run(args)


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
    except (RuntimeError, OSError) as error:
        raise SystemExit(f'Camera mode stopped: {error}')
