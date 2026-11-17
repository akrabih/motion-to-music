"""Four-watch Jam controls; run through run-four-watch.command."""
import argparse
import fcntl
import json
import math
import os
import plistlib
from pathlib import Path
import queue
import subprocess
import time

from motion_music.bluetooth import BluetoothPair
from motion_music.four_watch.bridge import Bridge
from motion_music.four_watch.mapping import FourWatchMapping, WATCHES
from helo import MotionPacket

SETTINGS = Path(__file__).resolve().parents[2] / '.four-watch.json'


def demo_packet(role, t):
    # Explicit simulation: conducting waves, left-foot style, right-foot chord changes.
    roll = pitch = 0.0
    magnitude = 1.0
    swing = 0.0
    if t > 2:
        phase = t - 2
        if role in ('LH', 'RH'):
            roll = 0.8 * math.sin(phase * 1.8)
        else:
            cycle = phase % 8
            for at, peak, foot in ((0.8, 1.9, 'LF'), (2.0, 2.8, 'RF'), (3.2, 4.1, 'LF')):
                if role == foot:
                    magnitude += (peak - 1) * math.exp(-((cycle - at) / 0.035) ** 2)
    return MotionPacket(swing + magnitude * math.sin(roll) * math.cos(pitch), -magnitude * math.sin(pitch),
                        magnitude * math.cos(roll) * math.cos(pitch), 0, 0, 0, int(t * 1000),
                        2, 0 if WATCHES[role].endswith('-L') else 1, 0, 75)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--app', type=Path, required=True)
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--resources', type=Path, required=True)
    parser.add_argument('--demo', action='store_true', help='SIMULATED watches; never substituted for real data')
    parser.add_argument('--step-threshold', type=float, help='Foot impact threshold in g, 1.3–3.0 (default 1.3)')
    args = parser.parse_args()
    if args.step_threshold is not None and not 1.3 <= args.step_threshold <= 3.0:
        parser.error('--step-threshold must be between 1.3 and 3.0 g')
    # Watches can belong to only one receiver. Keep the lock open for this
    # session; the OS releases it even if the process is interrupted.
    instance_lock = SETTINGS.with_suffix('.lock').open('a+')
    try:
        fcntl.flock(instance_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        instance_lock.close()
        raise RuntimeError('Motion Music is already running. Use the existing watch dashboard and press W to reconnect, or close it before launching again.')
    import pygame
    pygame.display.init()
    pygame.font.init()
    screen = pygame.display.set_mode((1100, 730))
    pygame.display.set_caption('Motion to Music — Jam · Four Watches' + (' — DEMO' if args.demo else ''))
    font = pygame.font.Font(None, 25)
    small = pygame.font.Font(None, 21)
    title = pygame.font.Font(None, 36)
    mapping = FourWatchMapping()
    try:
        settings = json.loads(SETTINGS.read_text())
        mapping.set_step_threshold(settings.get('step_threshold', 1.3))
    except (OSError, ValueError, AttributeError):
        pass
    if args.step_threshold is not None:
        mapping.set_step_threshold(args.step_threshold)
    def save_settings():
        settings = {'step_threshold': mapping.step_threshold}
        SETTINGS.write_text(json.dumps(settings, indent=2))
    incoming = queue.Queue(maxsize=4096)
    def enqueue(*event):
        try:
            incoming.put_nowait(event)
        except queue.Full:
            # Preserve the bounded queue. Fresh subsequent data resumes mapping;
            # the main-loop stale timer still releases a blocked stream.
            pass
    receiver = None
    bridge = None
    child = None
    log = None
    selected = 'LH'
    started = time.monotonic()
    last_ready = False
    transport_seq = 0
    reported_status = {}
    reported_steps = {role: 0 for role in ('LF', 'RF')}
    demo_started = None
    model_deadline = started + 180
    try:
        import socket
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as reserve:
            reserve.bind(('127.0.0.1', 0))
            port = reserve.getsockname()[1]
        bridge = Bridge(port)
        env = dict(os.environ, MOTION_WATCH_PORT=str(port), MOTION_WATCH_TOKEN=bridge.token,
                   MOTION_WATCH_MODEL=str(args.model), MOTION_WATCH_RESOURCES=str(args.resources))
        log_path = args.app.parent / 'four-watch-app.log'
        log = log_path.open('w')
        info = plistlib.loads((args.app / 'Contents/Info.plist').read_bytes())
        executable = args.app / 'Contents/MacOS' / info['CFBundleExecutable']
        child = subprocess.Popen([str(executable)], env=env, stdout=log, stderr=log)
        print('MRT2 startup log: {}'.format(log_path), flush=True)
        if not args.demo:
            receiver = BluetoothPair(WATCHES, lambda role, packet: enqueue('packet', role, packet, time.monotonic()),
                                     lambda role, status: enqueue('status', role, status),
                                     lambda role: enqueue('lost', role))
        clock = pygame.time.Clock()
        running = True
        fatal = ''
        while running:
            now = time.monotonic()
            if child.poll() is not None:
                fatal = 'MRT2 closed or failed. See {}'.format(log_path)
                running = False
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.KEYDOWN:
                    if event.key in (pygame.K_ESCAPE, pygame.K_SPACE):
                        if event.key == pygame.K_ESCAPE or mapping.enabled:
                            mapping.pause()
                        else:
                            mapping.enabled = True
                    elif event.unicode in '1234' and event.unicode:
                        selected = tuple(WATCHES)[int(event.unicode) - 1]
                    elif event.key == pygame.K_c:
                        for role in WATCHES:
                            mapping.calibrate(role, now)
                    elif event.key == pygame.K_r:
                        mapping.calibrate(selected, now)
                    elif event.key in (pygame.K_LEFTBRACKET, pygame.K_RIGHTBRACKET):
                        mapping.set_step_threshold(mapping.step_threshold + (0.1 if event.key == pygame.K_RIGHTBRACKET else -0.1))
                        save_settings()
            if args.demo:
                if demo_started is None:
                    demo_started = now
                for role in WATCHES:
                    mapping.feed(role, demo_packet(role, now - demo_started), now)
            for _ in range(4096):
                try:
                    event = incoming.get_nowait()
                except queue.Empty:
                    break
                kind, role = event[:2]
                if kind == 'packet':
                    mapping.feed(role, event[2], event[3])
                elif kind == 'lost':
                    mapping.unavailable(role)
                    mapping.limbs[role].status = 'Disconnected — W retries all watches'
                else:
                    mapping.limbs[role].status = event[2].split('\n')[0]
            keys = pygame.key.get_pressed()
            # Retry is edge-based via event queue below, not continuously held.
            if keys[pygame.K_w] and not args.demo and not getattr(main, '_w_down', False):
                if receiver:
                    receiver.stop()
                while not incoming.empty():
                    incoming.get_nowait()
                for role in WATCHES:
                    mapping.unavailable(role)
                receiver = BluetoothPair(WATCHES, lambda r, p: enqueue('packet', r, p, time.monotonic()),
                                         lambda r, s: enqueue('status', r, s), lambda r: enqueue('lost', r))
            main._w_down = bool(keys[pygame.K_w])
            healthy = bridge.poll(now)
            ack = bridge.ack
            if ack.get('transport_seq', 0) > transport_seq:
                transport_seq = ack['transport_seq']
                if ack.get('transport_playing'):
                    mapping.enabled = True
                else:
                    mapping.pause()
            if healthy and not last_ready:
                print('JAM MODEL + BRIDGE READY — four-watch controls are ready.', flush=True)
            if last_ready and not healthy:
                print('MRT2 bridge interrupted; performance paused. Press Space after recovery.', flush=True)
                mapping.pause()
            if not healthy:
                mapping.disarm()
            last_ready = healthy
            if healthy:
                model_deadline = now + 180
            if not healthy and now > model_deadline:
                fatal = 'MRT2 did not become ready within 180s. See {}'.format(log_path)
                running = False
            mapping.sync_controls(ack)
            state = mapping.tick(now)
            for role, limb in mapping.limbs.items():
                if reported_status.get(role) != limb.status:
                    print('{}: {}'.format(WATCHES[role], limb.status), flush=True)
                    reported_status[role] = limb.status
                if role in reported_steps and reported_steps[role] != limb.strikes:
                    print('{}: STEP — {}'.format(WATCHES[role], mapping.selection_label(role)), flush=True)
                    reported_steps[role] = limb.strikes
            # Startup sends silent snapshots until BOTH UI and model acknowledge.
            bridge.send(dict(state, notes=state['notes'] if healthy else [],
                             playing=state['playing'] and healthy))
            screen.fill((17, 23, 34))
            def text(label, pos, color=(227, 235, 246), face=font, width=None):
                label = str(label)
                if width is not None:
                    while label and face.size(label)[0] > width:
                        label = label[:-2] + '…'
                screen.blit(face.render(label, True, color), pos)
            text('Motion to Music  |  JAM · FOUR WATCHES' + ('  |  DEMO' if args.demo else ''), (28, 22), face=title)
            status = 'JAM MODEL + BRIDGE READY' if healthy else 'WAITING FOR JAM MODEL / UI'
            text(status + ('  |  PAUSED' if not mapping.enabled else ''), (28, 65), (109, 224, 189))
            text('Style: {}  |  Volume {:.1f} dB  |  Notes {:.2f}/5'.format(
                ack.get('prompt') or 'Loading…', mapping.volume, mapping.guidance), (28, 98), width=1040)
            for i, (role, name) in enumerate(WATCHES.items()):
                limb = mapping.limbs[role]
                x, y = 28 + (i % 2) * 540, 143 + (i // 2) * 210
                rect = pygame.Rect(x, y, 514, 190)
                pygame.draw.rect(screen, (32, 44, 61), rect, border_radius=12)
                if role == selected:
                    pygame.draw.rect(screen, (109, 224, 189), rect, 2, border_radius=12)
                names = {'LH': '01-L — CONDUCTOR EXPRESSION', 'RH': '01-R — CONDUCTOR MELODY',
                         'LF': '00-L — STEP TO CHANGE STYLE', 'RF': '00-R — RIGHT FOOT CHORDS'}
                text('{}  {}'.format(i + 1, names[role]), (x + 16, y + 13))
                text(name, (x + 16, y + 43), face=small)
                text(limb.status[:66], (x + 16, y + 70), (109, 224, 189) if limb.ready else (255, 197, 121), small, width=480)
                label = mapping.selection_label(role)
                text(('Playing: ' if limb.held else '') + label, (x + 16, y + 102), face=small, width=480)
                battery = '?' if limb.battery == 255 else '{}%'.format(limb.battery)
                detail = ('Acceleration {:.2f} g | Battery {}'.format(limb.magnitude, battery)
                          if role in ('LF', 'RF') else 'Wave energy {:.0%} | Battery {}'.format(limb.energy, battery))
                text(detail, (x + 16, y + 132), face=small)
                rate = limb.count / max(0.1, now - limb.started) if limb.started is not None else 0
                if limb.last_sample is None or now - limb.last_sample > 0.8:
                    rate = 0
                action = 'Lift and land → next style' if role == 'LF' else ('Lift and land → next chord' if role == 'RF' else 'Wave freely; briefly settle to arm')
                text('{:.0f} packets/s | {}'.format(rate, action), (x + 16, y + 158), face=small)
            text('LEFT foot: next style. RIGHT foot: C → Am → F → G. Hands: conduct melody and expression.', (28, 580), face=small)
            text('1–4 Select   R / C Calibrate selected / all   [ / ] Lower / raise impact threshold', (28, 612), face=small)
            text('Space Pause/resume   Esc Silence + pause   W Retry Bluetooth   Close window to quit', (28, 640), face=small)
            text('01-R waves play chord-matched melody. 01-L waves shape expression. Chaos / Volume: manual.', (28, 678), face=small)
            pygame.display.flip()
            clock.tick(50)
        if fatal:
            raise RuntimeError(fatal)
        return 0
    finally:
        if bridge:
            try:
                # Full snapshots plus native 800ms watchdog cover lost final packets.
                for _ in range(3):
                    bridge.send(dict(mapping.tick(time.monotonic()), notes=[], playing=False,
                                     volume_active=False, guidance_active=False))
            finally:
                bridge.close()
        if receiver:
            receiver.stop()
        if child and child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        if log:
            log.close()
        pygame.quit()
        instance_lock.close()


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (RuntimeError, OSError) as error:
        raise SystemExit('Four-watch startup failed: {}'.format(error))
