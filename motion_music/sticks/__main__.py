"""Direct movement instrument for two equal M5Stick sensors."""
import argparse
import fcntl
from pathlib import Path
import queue
import time

from motion_music.bluetooth import BluetoothPair
from motion_music.sticks.mapping import STICKS, StickMapping
from motion_music.sticks.direct import MovementSynth, movement_controls
from motion_music.sticks.jam import demo_packet

INSTANCE_LOCK = Path(__file__).resolve().parents[2] / '.sticks.lock'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--demo', action='store_true', help='Explicitly simulated movement')
    parser.add_argument('--audio-device', help='Output device name or index')
    parser.add_argument('--list-audio', action='store_true')
    args = parser.parse_args()
    import sounddevice as sd
    if args.list_audio:
        print(sd.query_devices())
        return 0
    device = args.audio_device
    if device and device.isdigit():
        device = int(device)
    lock = INSTANCE_LOCK.open('a+')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        raise RuntimeError('A stick receiver is already running. Close it before starting again.')
    import pygame
    mapping = StickMapping()
    synth = MovementSynth()
    receiver = None
    incoming = queue.Queue(maxsize=2048)
    def enqueue(*event):
        try:
            incoming.put_nowait(event)
        except queue.Full:
            pass
    def connect():
        return BluetoothPair(STICKS, lambda r,p: enqueue('packet',r,p,time.monotonic()),
                             lambda r,s: enqueue('status',r,s), lambda r: enqueue('lost',r))
    try:
        synth.start(device)
        output_name = sd.query_devices(device, 'output')['name']
        print('DIRECT MOVEMENT AUDIO — output: {}'.format(output_name), flush=True)
        pygame.display.init()
        pygame.font.init()
        screen = pygame.display.set_mode((1050, 650))
        pygame.display.set_caption('Motion to Music — Direct Movement' + (' — DEMO' if args.demo else ''))
        font, small, title = (pygame.font.Font(None, size) for size in (27, 23, 40))
        if not args.demo:
            receiver = connect()
        clock = pygame.time.Clock()
        started = time.monotonic()
        running = True
        reported = {}
        while running:
            now = time.monotonic()
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        mapping.pause()
                        synth.test_until = -float('inf')
                    elif event.key == pygame.K_SPACE:
                        if mapping.enabled:
                            mapping.pause()
                        else:
                            mapping.enabled = True
                    elif event.key == pygame.K_c:
                        for role in STICKS:
                            mapping.calibrate(role, now)
                    elif event.key == pygame.K_t:
                        synth.test_until = now+.35
                    elif event.key == pygame.K_w and not args.demo:
                        if receiver:
                            receiver.stop()
                        while not incoming.empty():
                            incoming.get_nowait()
                        for role in STICKS:
                            mapping.unavailable(role)
                        receiver = connect()
            if args.demo:
                for role in STICKS:
                    mapping.feed(role, demo_packet(role, now-started), now)
            for _ in range(2048):
                try:
                    event = incoming.get_nowait()
                except queue.Empty:
                    break
                kind, role = event[:2]
                if kind == 'packet':
                    mapping.feed(role,event[2],event[3])
                elif kind == 'lost':
                    mapping.unavailable(role)
                else:
                    mapping.limbs[role].status = event[2].split('\n')[0]
            controls = movement_controls(mapping, now)
            synth.update(controls)
            screen.fill((17,23,34))
            def text(label, x, y, face=font, color=(227,235,246)):
                screen.blit(face.render(str(label), True, color), (x,y))
            text('YOUR MOVEMENT IS THE INSTRUMENT',28,24,title)
            text('No backing track. No hand roles. No pose commands.',28,69)
            text('PAUSED — Space to enable' if not mapping.enabled else
                 ('SOUNDING FROM MOVEMENT' if synth.peak > .001 else 'SETTLE BRIEFLY, THEN MOVE'),28,111,
                 color=(109,224,189))
            labels = [('Movement energy',controls['energy']), ('Sound register',controls['register']),
                      ('Sound texture',controls['texture'])]
            for i,(label,value) in enumerate(labels):
                x = 28+i*335
                text('{} {:.0%}'.format(label,value),x,161,small)
                pygame.draw.rect(screen,(40,53,70),(x,194,305,16),border_radius=6)
                pygame.draw.rect(screen,(109,224,189),(x,194,int(305*value),16),border_radius=6)
            for i,(role,name) in enumerate(STICKS.items()):
                hand=mapping.limbs[role]
                x=28+i*510
                pygame.draw.rect(screen,(32,44,61),(x,243,485,166),border_radius=12)
                text(name,x+14,258)
                text(hand.status[:48],x+14,299,small)
                rate=hand.count/max(.1,now-hand.started) if hand.started is not None else 0
                text('{:.0f} packets/s | Gyro {:.0f} deg/s'.format(rate,hand.rotation),x+14,335,small)
                text('Translation {:.2f} g | Contribution {:.0%}'.format(hand.dynamic,hand.mapper.drive),x+14,371,small)
                if reported.get(role)!=hand.status:
                    print('{}: {}'.format(name,hand.status),flush=True)
                    reported[role]=hand.status
            text('Move faster: rise through the sound. Change movement quality: change its colour.',28,440,small)
            text('Your movement timing creates the swells. Stop moving: the sound fades.',28,474,small)
            text('Output: {} | Audio peak {:.4f}'.format(output_name,synth.peak),28,522,small)
            text('Space Pause/enable   Esc Silence   C Reset   W Reconnect   T Test sound',28,568,small)
            text('Two equal sensors | Direct local synthesis'+(' | SIMULATED INPUT' if args.demo else ''),28,605,small)
            pygame.display.flip()
            clock.tick(60)
        return 0
    finally:
        synth.close()
        if receiver:
            receiver.stop()
        pygame.quit()
        lock.close()


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (RuntimeError, OSError) as error:
        raise SystemExit('Movement instrument stopped: {}'.format(error))
