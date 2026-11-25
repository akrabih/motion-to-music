"""Kalman-filtered wrist instruments with the existing leg controls."""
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
from motion_music.sticks.bridge import Bridge
from motion_music.sticks.legs import STYLE_TWIST_DEGREES
from motion_music.sticks.styles import FourDeviceMapping, DEVICES, STYLE_WATCHES
from helo import MotionPacket

SETTINGS = Path(__file__).resolve().parents[2] / '.sticks.json'


def demo_packet(role, t):
    # Physically consistent gravity + angular velocity, with translation.
    if role in STYLE_WATCHES:
        phase = max(0.,t-1.)
        step_phase = (phase + (.32 if role=='SR' else 0.)) % .64
        step = .24*math.exp(-((step_phase-.16)/.06)**2) if t>1 else 0.
        yaw = (125. if role=='SL' else -125.) if t>2 and (t-2)%5 < .4 else 0.
        return MotionPacket(0,0,1+step,0,0,yaw,int(t*1000),2,0 if role=='SL' else 1,0,75)
    phase = max(0., t-1.)
    # Explicit motion demo. Buttons have no musical role.
    frequency = 1.8
    roll = .65*(1-math.cos(phase*frequency)) if t>1 and role=='LH' else 0.
    gyro_y = -math.degrees(.65*frequency*math.sin(phase*frequency)) if t>1 and role=='LH' else 0.
    swing = .12*math.sin(phase*frequency*2) if t>1 and role=='LH' else 0.
    if role=='RH':
        vertical=.45*math.sin(phase*5.) if t>1 else 0.
        return MotionPacket(0,0,1+vertical,0,0,0,int(t*1000),2,1,0,75)
    return MotionPacket(math.sin(roll)+swing,0,math.cos(roll),0,gyro_y,0,
                        int(t*1000),2,0,0,75)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--app', type=Path, required=True)
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--resources', type=Path, required=True)
    parser.add_argument('--demo', action='store_true', help='SIMULATED sticks; never substituted for real data')
    args = parser.parse_args()
    # Sticks can belong to only one receiver. Keep the lock open for this
    # session; the OS releases it even if the process is interrupted.
    instance_lock = SETTINGS.with_suffix('.lock').open('a+')
    try:
        fcntl.flock(instance_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        instance_lock.close()
        raise RuntimeError('Motion Music is already running. Use the existing stick dashboard and press W to reconnect, or close it before launching again.')
    import pygame
    pygame.display.init()
    pygame.font.init()
    screen = pygame.display.set_mode((1100, 815))
    pygame.display.set_caption('Motion to Music — Four Devices' + (' — DEMO' if args.demo else ''))
    font = pygame.font.Font(None, 25)
    small = pygame.font.Font(None, 21)
    title = pygame.font.Font(None, 36)
    mapping = FourDeviceMapping()
    sound_button = pygame.Rect(878, 18, 194, 39)
    sound_check_until = 0.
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
    transport_request_seq = 0
    transport_request_playing = False
    reported_status = {}
    reported_streams = None
    reported_signal = False
    last_audio_signal = -math.inf
    reported_style = 0
    reported_prompt = None
    reported_chord = None
    reported_gestures = {}
    diagnostics = None
    diagnostics_at = 0.
    right_sample = None
    left_gyro = None
    left_accel = None
    if os.environ.get('MOTION_RIGHT_DIAGNOSTICS'):
        diagnostics = Path(os.environ['MOTION_RIGHT_DIAGNOSTICS']).open('w', buffering=1)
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
        log_path = args.app.parent / 'sticks-app.log'
        log = log_path.open('w')
        info = plistlib.loads((args.app / 'Contents/Info.plist').read_bytes())
        executable = args.app / 'Contents/MacOS' / info['CFBundleExecutable']
        child = subprocess.Popen([str(executable)], env=env, stdout=log, stderr=log)
        print('MRT2 startup log: {}'.format(log_path), flush=True)
        if not args.demo:
            receiver = BluetoothPair(DEVICES, lambda role, packet: enqueue('packet', role, packet, time.monotonic()),
                                     lambda role, status: enqueue('status', role, status),
                                     lambda role: enqueue('lost', role), retry=True)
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
                elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1 and sound_button.collidepoint(event.pos):
                    if last_ready and mapping.enabled:
                        sound_check_until = now + 4.
                elif event.type == pygame.KEYDOWN:
                    if event.key in (pygame.K_ESCAPE, pygame.K_SPACE):
                        sound_check_until = 0.
                        if event.key == pygame.K_ESCAPE or mapping.enabled:
                            mapping.pause()
                        else:
                            mapping.enabled = True
                        transport_request_seq += 1
                        transport_request_playing = mapping.enabled
                    elif event.key == pygame.K_t and last_ready and mapping.enabled:
                        sound_check_until = now + 4.
                    elif event.unicode in '1234' and event.unicode:
                        selected = tuple(DEVICES)[int(event.unicode) - 1]
                    elif event.key == pygame.K_c:
                        mapping.enabled = True
                        transport_request_seq += 1
                        transport_request_playing = True
                        for role in DEVICES:
                            mapping.calibrate(role, now)
                    elif event.key == pygame.K_r:
                        mapping.calibrate(selected, now)
                    elif event.key == pygame.K_COMMA:
                        mapping.style_step -= 1
                    elif event.key == pygame.K_PERIOD:
                        mapping.style_step += 1
            if args.demo:
                if not last_ready or not mapping.enabled:
                    demo_started = None
                elif demo_started is None:
                    demo_started = now
                for role in DEVICES:
                    mapping.feed(role, demo_packet(role, now-demo_started if demo_started is not None else 0.), now)
            for _ in range(4096):
                try:
                    event = incoming.get_nowait()
                except queue.Empty:
                    break
                kind, role = event[:2]
                if kind == 'packet':
                    mapping.feed(role, event[2], event[3])
                    if role == 'LH':
                        left_gyro = [event[2].gx,event[2].gy,event[2].gz]
                        left_accel = [event[2].ax,event[2].ay,event[2].az]
                    if role == 'RH':
                        right_sample = event[2]
                elif kind == 'lost':
                    mapping.unavailable(role)
                    mapping.devices[role].status = 'Disconnected — W retries all four devices'
                else:
                    mapping.devices[role].status = event[2].split('\n')[0]
            keys = pygame.key.get_pressed()
            # Retry is edge-based via event queue below, not continuously held.
            if keys[pygame.K_w] and not args.demo and not getattr(main, '_w_down', False):
                if receiver:
                    receiver.stop()
                while not incoming.empty():
                    incoming.get_nowait()
                for role in DEVICES:
                    mapping.unavailable(role)
                receiver = BluetoothPair(DEVICES, lambda r, p: enqueue('packet', r, p, time.monotonic()),
                                         lambda r, s: enqueue('status', r, s), lambda r: enqueue('lost', r), retry=True)
            main._w_down = bool(keys[pygame.K_w])
            healthy = bridge.poll(now)
            ack = bridge.ack
            if ack.get('transport_seq', 0) > transport_seq:
                transport_seq = ack['transport_seq']
                if ack.get('controller_request_seq',0) >= transport_request_seq:
                    if ack.get('transport_playing'):
                        mapping.enabled = True
                    else:
                        mapping.pause()
            if healthy and not last_ready:
                print('JAM MODEL + BRIDGE READY — sensors enable automatically after settling.', flush=True)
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
            if diagnostics and right_sample is not None and now-diagnostics_at >= .05:
                diagnostics_at = now
                hand = mapping.limbs['RH']
                voice = mapping.melody.voices.get('RH')
                diagnostics.write(json.dumps(dict(t=now, ready=healthy,
                    enabled=mapping.enabled, status=hand.status, calibrated=mapping.wrist_motion['RH'].ready,
                    armed=mapping.wrist_motion['RH'].armed, count=hand.count,
                    a=[right_sample.ax,right_sample.ay,right_sample.az],
                    gyro=[right_sample.gx,right_sample.gy,right_sample.gz],
                    index=mapping.melody.index,
                    active=getattr(voice,'active',False), left_active=mapping.left_active,
                    attacks=mapping.melody.attacks, chord=mapping.chord_name, accel_ready=mapping.left_chord_motion.armed, left_accel_strength=mapping.wrist_motion['LH'].linear,
                    filtered_a=mapping.wrist_motion['RH'].acceleration, filtered_gyro=mapping.wrist_motion['RH'].gyro,
                    left_ready=mapping.wrist_motion['LH'].ready, left_activity=mapping.wrist_motion['LH'].activity, right_activity=mapping.wrist_motion['RH'].activity, left_gyro=left_gyro, left_accel=left_accel, notes=state['notes'],
                    native_notes=ack.get('active_notes'), peak=ack.get('audio_peak'))) + '\n')
            if mapping.style_step != reported_style:
                print('STYLE CHANGE: {:+d} requested'.format(mapping.style_step-reported_style), flush=True)
                reported_style = mapping.style_step
            prompt = ack.get('prompt')
            if healthy and prompt and prompt != reported_prompt:
                print('MAGENTA STYLE: {}'.format(prompt), flush=True)
                reported_prompt = prompt
            if mapping.chord_name != reported_chord:
                source = DEVICES.get('LH' if mapping.manual_chord is not None else mapping.chord_source, 'turning steps')
                print('CHORD: {} ({})'.format(mapping.chord_name, source), flush=True)
                reported_chord = mapping.chord_name
            for role, limb in mapping.devices.items():
                if reported_status.get(role) != limb.status:
                    print('{}: {}'.format(DEVICES[role], limb.status), flush=True)
                    reported_status[role] = limb.status
            for role, hand in mapping.limbs.items():
                label = mapping.selection_label(role)
                voice = mapping.melody.voices.get(role)
                report = (voice.active, getattr(voice, 'index', None), mapping.chord_name) if voice else None
                if reported_gestures.get(role) != report:
                    print('{}: {}'.format(DEVICES[role],label),flush=True)
                    reported_gestures[role] = report
            streams = {
                role for role, limb in mapping.devices.items()
                if limb.last_sample is not None and now - limb.last_sample <= .8
            }
            if streams != reported_streams:
                names = ', '.join(DEVICES[role] for role in DEVICES if role in streams)
                print('Live motion data ({}/4): {}'.format(len(streams), names or 'waiting'), flush=True)
                reported_streams = streams
            audio_peak = ack.get('audio_peak', 0.) if healthy else 0.
            if audio_peak > .00002:
                last_audio_signal = now
            signal = healthy and now - last_audio_signal < .5
            if signal and not reported_signal:
                print('MAGENTA AUDIO SIGNAL — peak {:.5f}, active notes {}'.format(
                    audio_peak, ack.get('active_notes', [])), flush=True)
            reported_signal = signal
            # The sound check goes through the same Magenta engine and output.
            checking_sound = healthy and mapping.enabled and now < sound_check_until
            if checking_sound:
                state = dict(state, notes=list(mapping.harmony), playing=True,
                             volume=-18., guidance=2.5)
            bridge.send(dict(state, notes=state['notes'] if healthy else [],
                             playing=state['playing'] and healthy, transport_request_seq=transport_request_seq,
                             transport_request_playing=transport_request_playing))
            screen.fill((17, 23, 34))
            def text(label, pos, color=(227, 235, 246), face=font, width=None):
                label = str(label)
                if width is not None:
                    while label and face.size(label)[0] > width:
                        label = label[:-2] + '…'
                screen.blit(face.render(label, True, color), pos)
            text('Motion to Music  |  JAM · FOUR DEVICES' + ('  |  DEMO' if args.demo else ''), (28, 22), face=title)
            pygame.draw.rect(screen, (39, 71, 81) if healthy and mapping.enabled else (32, 44, 61),
                             sound_button, border_radius=8)
            text('Testing Magenta…' if checking_sound else 'Test Magenta sound', (891, 29), face=small)
            if not mapping.enabled:
                status = 'PAUSED — press Space to resume'
            elif not healthy:
                status = 'WAITING FOR MAGENTA'
            elif not streams:
                status = 'WAITING FOR STICK DATA — W reconnects'
            elif not any(limb.armed for limb in mapping.devices.values()):
                status = 'HOLD STILL BRIEFLY — calibrating'
            else:
                status = 'MAGENTA READY — {} of 4 sticks sending data'.format(len(streams))
            text(status, (28, 65), (109, 224, 189))
            text('Style: {} | Chord: {} | Phrase: {}'.format(
                prompt or 'Loading…', mapping.chord_name, mapping.melody.mode.upper()), (28, 98), width=1040)
            for i, (role, name) in enumerate(DEVICES.items()):
                limb = mapping.devices[role]
                x, y = 28 + (i % 2) * 540, 143 + (i // 2) * 240
                rect = pygame.Rect(x, y, 514, 230)
                pygame.draw.rect(screen, (32, 44, 61), rect, border_radius=12)
                if role == selected:
                    pygame.draw.rect(screen, (109, 224, 189), rect, 2, border_radius=12)
                names = {'LH': '00-L — KALMAN CHORDS', 'RH': '00-R — KALMAN MELODY',
                         'SL': '01-L — LEFT LEG', 'SR': '01-R — RIGHT LEG'}
                text('{}  {}'.format(i + 1, names[role]), (x + 16, y + 13))
                text(name, (x + 16, y + 43), face=small)
                text(limb.status[:66], (x + 16, y + 70), (109, 224, 189) if limb.ready else (255, 197, 121), small, width=480)
                label = mapping.selection_label(role)
                text(label, (x + 16, y + 102), face=small, width=480)
                battery = '?' if limb.battery == 255 else '{}%'.format(limb.battery)
                if role in mapping.wrist_motion:
                    motion=mapping.wrist_motion[role]
                    detail='Kalman {:.2f} g | {:.0f} deg/s | Battery {}'.format(motion.linear,motion.rotation,battery)
                else:
                    detail = 'Motion {:.0%} | Gyro {:.0f} deg/s | Battery {}'.format(limb.energy, limb.rotation, battery)
                text(detail, (x + 16, y + 132), face=small)
                rate = limb.count / max(0.1, now - limb.started) if limb.started is not None else 0
                if limb.last_sample is None or now - limb.last_sample > 0.8:
                    rate = 0
                text('{:.0f} packets/s | Linear motion {:.2f} g'.format(rate, limb.dynamic), (x + 16, y + 158), face=small)
                if role in STYLE_WATCHES:
                    angle = mapping.leg_turns.leg_degrees[i - len(mapping.limbs)]
                    pygame.draw.rect(screen,(62,76,93),(x+16,y+215,470,6))
                    pygame.draw.rect(screen, (109,224,189),
                                     (x+16,y+215,int(470*min(1,abs(angle)/STYLE_TWIST_DEGREES)),6))
                    instruction = 'Twist {:+.0f}° / {:.0f}°   |   {}'.format(
                        angle, STYLE_TWIST_DEGREES, 'STEP ACCENT' if now < limb.step_until else 'Step to play bass')
                else:
                    instruction = ('Move: play chord | settle, sweep: next chord' if role == 'LH'
                                   else 'Gentle: lower notes | strong: higher notes')
                text(instruction, (x + 16, y + 187), face=small)
            text('{} | Chord turn {:.0f}°'.format(
                mapping.leg_turns.status, abs(mapping.leg_turns.chord_degrees)),
                (28, 623), face=small)
            text('Left: motion selects chords. Right: motion selects notes. Rest: silence.',
                 (28, 647), face=small)
            text('1–4 Select   R / C Reset selected / all   , / . Style', (28, 679), face=small)
            text('Space Pause/resume   Esc Silence + pause   W Retry Bluetooth   Close window to quit', (28, 711), face=small)
            audio_status = 'AUDIO SIGNAL PRESENT' if signal else ('WAITING FOR GENERATED AUDIO' if state['playing'] else 'WAITING FOR MOVEMENT')
            text('{} | Level {:.5f} | {:.1f} dB | Output follows Mac audio settings'.format(audio_status, audio_peak, state['volume']), (28, 751), face=small)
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
        if diagnostics:
            diagnostics.close()
        pygame.quit()
        instance_lock.close()


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (RuntimeError, OSError) as error:
        raise SystemExit('Four-device startup failed: {}'.format(error))
