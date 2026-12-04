"""Webcam instrument for Magenta Jam, with an explicit camera-free demo."""
import argparse
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import plistlib
import signal
import socket
import subprocess
import time

from motion_music.camera.vision import Webcam
from motion_music.camera.body import BodyInstrument, POSE_TIMEOUT, demo_pose
from motion_music.camera.body_view import draw_body
from motion_music.camera.flow import FlowInstrument, flow_demo_pose
from motion_music.camera.leg_styles import LegReceiver, LegStyles
from motion_music.sticks.bridge import Bridge

LOCK = Path(__file__).resolve().parents[2] / '.sticks.lock'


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
                # On exit, send silence even when a gesture is still active.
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


def run(args):
    import pygame

    flow = not args.practice
    instrument = FlowInstrument() if flow else BodyInstrument(practice=True)
    legs = None if args.no_legs else LegStyles()
    receiver = None
    pygame.display.init()
    screen = pygame.display.set_mode((1050, 650))
    pygame.display.set_caption('')
    fonts = None
    if args.practice:
        pygame.font.init()
        fonts = tuple(pygame.font.Font(None, size) for size in (38, 25, 21))
    clock = pygame.time.Clock()
    webcam = None
    synth = None
    sounding_notes = set()
    sounding_bass = None
    local_controls = None
    demo = flow_demo_pose if flow else demo_pose
    try:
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
                webcam = Webcam(args.camera_index, args.tracking_model)
                if legs is not None:
                    receiver = LegReceiver()
            deadline = time.monotonic() + 180.
            ready_since = None
            last_ready = False
            last_frame_time = None
            transport_seq = request_seq = 0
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
                elapsed = now - ready_since if ready_since is not None else None
                if args.demo:
                    observations = demo(elapsed) if elapsed is not None else None
                    frame_time = now
                else:
                    frame_time = frame.timestamp if frame else None
                    observations = frame.observations if frame and now - frame.timestamp <= POSE_TIMEOUT else None
                if ready and frame_time != last_frame_time and frame_time is not None and now - frame_time <= POSE_TIMEOUT:
                    instrument.observe(observations, frame_time)
                    last_frame_time = frame_time
                if legs is not None:
                    if receiver is not None:
                        receiver.drain(legs, instrument.enabled and ready)
                    leg_turn = legs.tick(now, instrument.enabled and ready)
                    if leg_turn and not (instrument.tracked(now) and instrument.turn.available):
                        instrument.advance_style(now)
                state = instrument.tick(now)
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
                draw_body(pygame, screen, observations if args.demo else None, rgb,
                          practice=instrument.practice if args.practice else None,
                          step=instrument.step_feedback(now) if flow and ready else None, now=now,
                          fonts=fonts, paused=not instrument.enabled)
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
    parser.add_argument('--tracking-model', type=Path)
    parser.add_argument('--no-legs', action='store_true', help='Skip 01 leg-stick Bluetooth')

    parser.add_argument('--camera-index', type=int, default=0)
    parser.add_argument('--demo', action='store_true')
    parser.add_argument('--practice', action='store_true', help='Show a guided full-body practice phrase')
    args = parser.parse_args()
    if args.camera_index < 0:
        parser.error('--camera-index must be nonnegative')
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
