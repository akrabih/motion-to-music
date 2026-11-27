"""Native Jam smoke test with explicit simulated controls, without Bluetooth."""
import os
from pathlib import Path
import plistlib
import socket
import subprocess
import sys
import time

from launch_sticks import find_assets
from prepare_mrt2 import ROOT, UPSTREAM_SHA

sys.path.insert(0, str(ROOT))
from motion_music.sticks.bridge import Bridge


def main():
    folder = Path.home() / 'Library/Caches/motion-to-music' / ('mrt2-' + UPSTREAM_SHA[:12]) / 'build'
    app = folder / 'Motion Jam.app'
    info = plistlib.loads((app / 'Contents/Info.plist').read_bytes())
    model, resources = find_assets()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as reserve:
        reserve.bind(('127.0.0.1', 0))
        port = reserve.getsockname()[1]
    bridge = Bridge(port)
    env = dict(os.environ, MOTION_WATCH_PORT=str(port), MOTION_WATCH_TOKEN=bridge.token,
               MOTION_WATCH_MODEL=str(model), MOTION_WATCH_RESOURCES=str(resources))
    state = dict(notes=[], volume=-12, volume_active=False, guidance=2.5,
                 guidance_active=False, style_step=0, playing=False)
    log = (folder / 'jam-check.log').open('w')
    child = subprocess.Popen([str(app / 'Contents/MacOS' / info['CFBundleExecutable'])], env=env, stdout=log, stderr=log)
    initial = None

    def until(predicate, timeout=30):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if child.poll() is not None:
                raise RuntimeError('Jam exited; see {}'.format(log.name))
            bridge.send(state)
            bridge.poll()
            if bridge.healthy() and predicate(bridge.ack):
                return dict(bridge.ack)
            time.sleep(0.02)
        raise RuntimeError('Jam check timed out; last response: {}'.format(bridge.ack))

    try:
        print('Testing real native Jam using simulated controls (Bluetooth is not exercised).', flush=True)
        initial = until(lambda ack: bool(ack.get('prompt')), timeout=180)
        if initial.get('solo_mode') is not False:
            raise RuntimeError('Continuous dance must start outside Solo mode')
        print('PASS: model/UI/bridge ready; style {}'.format(initial['prompt']), flush=True)
        # Dashboard C/Space must resume native playback after a native pause.
        state.update(playing=True, transport_request_seq=1, transport_request_playing=True)
        until(lambda ack: ack.get('controller_request_seq')==1 and ack.get('playing') is True)
        state.update(transport_request_seq=2, transport_request_playing=False)
        until(lambda ack: ack.get('controller_request_seq')==2 and ack.get('playing') is False)
        state.update(transport_request_seq=3, transport_request_playing=True)
        until(lambda ack: ack.get('controller_request_seq')==3 and ack.get('playing') is True)
        state.update(transport_request_seq=2, transport_request_playing=False)
        until(lambda ack: ack.get('controller_request_seq')==3 and ack.get('playing') is True)
        state.update(playing=False, transport_request_seq=3, transport_request_playing=True)
        until(lambda ack: ack.get('playing') is False)
        print('PASS: dashboard pause/resume requests and stale-request rejection.',flush=True)
        state.update(volume=-18, volume_active=True, guidance=3.25, guidance_active=True)
        until(lambda ack: abs(ack.get('volume', 99) + 18) < 0.01 and abs(ack.get('guidance', 99) - 3.25) < 0.01)
        print('PASS: Volume and Notes strength reached the native controls.', flush=True)
        drum_baseline = initial['drums_guidance']
        state.update(playing=True, drum_boost=3.)
        until(lambda ack: abs(ack.get('drums_guidance', -1) - min(5., drum_baseline + 3.)) < .01)
        state.update(playing=False)
        until(lambda ack: abs(ack.get('drums_guidance', -1) - drum_baseline) < .01)
        del state['drum_boost']
        print('PASS: Drum guidance responds to a stroke and returns to baseline on pause.', flush=True)
        state.update(guidance_active=False)
        for chaos, temperature, topk in ((0.1, 0.6, 28), (0.9, 1.8, 420)):
            state.update(chaos=chaos, chaos_active=True)
            until(lambda ack: abs(ack.get('temperature', 99) - temperature) < 0.01
                  and abs(ack.get('topk', 9999) - topk) < 1
                  and abs(ack.get('guidance', 99) - 3.25) < 0.01)
        print('PASS: Chaos controls temperature AND top-k without changing Notes strength.', flush=True)
        # A short mirrored twist should select a new preset without a full turn.
        import math
        from helo import MotionPacket
        from motion_music.sticks.styles import FourDeviceMapping
        style_mapping = FourDeviceMapping()
        for frame in range(100):
            t=frame*.02
            for role in ('SL','SR'):
                yaw = (120. if role=='SL' else -120.) if .8 <= t < 1.2 else 0.
                style_mapping.feed(role,MotionPacket(0,0,1,0,0,yaw,
                                   int(t*1000),2,0 if role=='SL' else 1,0,75),t)
            style_mapping.tick(t)
        if style_mapping.style_step != 1:
            raise RuntimeError('Paired leg twist did not produce one style action')
        state.update(style_step=style_mapping.style_step, chaos_active=False)
        changed = until(lambda ack: ack.get('prompt') and ack['prompt'] != initial['prompt'])
        for _ in range(20):
            bridge.send(state)
            time.sleep(0.02)
            bridge.poll()
        if bridge.ack['prompt'] != changed['prompt']:
            raise RuntimeError('Repeated snapshot advanced the style more than once')
        state.update(style_step=0)
        until(lambda ack: bool(ack.get('prompt')) and ack['prompt'] != changed['prompt'])
        print('PASS: next/previous style arrows and duplicate suppression.', flush=True)
        # Verify the actual continuous mapper through the native engine.
        from motion_music.sticks.mapping import STICKS
        from motion_music.sticks.melody import CHORDS
        mapping = FourDeviceMapping()
        saw_melody = False
        for frame in range(150):
            now = time.monotonic()
            t = frame*.02
            for role in STICKS:
                gyro = 0 if t < .6 else 120*math.sin((t-.6)*3)
                mapping.feed(role, MotionPacket(0, 0, 1, 0, 0, gyro,
                             int(t*1000), 2, 0 if role == 'LH' else 1, 0, 75), now)
            state.update(mapping.tick(now))
            bridge.send(state)
            bridge.poll()
            saw_melody = saw_melody or any(n>=60 for n in bridge.ack.get('active_notes',[]))
            time.sleep(.02)
        if not saw_melody:
            raise RuntimeError('No hand melody reached the native MIDI input')
        until(lambda ack: ack.get('playing') is True and set(CHORDS[0][1]).issubset(ack.get('active_notes', []))
              and -55 < ack.get('volume', -60) <= -10)
        # Turning footwork advances harmony while both hands feed melody.
        bass_seen = set()
        for frame in range(200):
            t=frame*.02
            now=time.monotonic()
            for role in STICKS:
                mapping.feed(role, MotionPacket(0,0,1,0,0,120,int(t*1000),2,
                             0 if role=='LH' else 1,0,75),now)
            for role in ('SL','SR'):
                phase = t*9+(math.pi if role=='SR' else 0)
                step = .3*max(0., math.sin(phase))**3 if t>.8 else 0.
                yaw=90 if t>1.5 else 0.
                mapping.feed(role,MotionPacket(0,0,1+step,0,0,yaw,int(t*1000),
                             2,0 if role=='SL' else 1,0,75),now)
            state.update(mapping.tick(now))
            bridge.send(state)
            bridge.poll()
            bass_seen.update(set(bridge.ack.get('active_notes', [])) & {36, 43})
            time.sleep(.02)
            if mapping.chord_index==1:
                break
        if mapping.chord_index != 1:
            raise RuntimeError('Coordinated turning footwork did not advance harmony to Am')
        if bass_seen != {36, 43}:
            raise RuntimeError('Bass accents from both legs did not reach native MIDI input')
        until(lambda ack: set(CHORDS[1][1]).issubset(ack.get('active_notes',[])) and ack.get('guidance',0)>2)
        print('PASS: wrist melody, both leg bass accents and harmony reach native MIDI input.',flush=True)
        # A deliberate hand tilt should play the new chord with both legs still.
        mapping = FourDeviceMapping()
        for frame in range(68):
            t = frame * .02
            tilt = math.radians(65.) if t >= .8 else 0.
            mapping.feed('LH', MotionPacket(math.sin(tilt), 0, math.cos(tilt), 0, 0, 0,
                                            frame * 20, 2, 0, 0, 75), t)
            state.update(mapping.tick(t))
        if mapping.chord_source != 'LH' or mapping.chord_index != 1:
            raise RuntimeError('Hand tilt and hold did not advance harmony to Am')
        until(lambda ack: ack.get('playing') is True and set(CHORDS[1][1]).issubset(ack.get('active_notes', [])))
        print('PASS: hand chord gesture reaches native MIDI input.', flush=True)
        # Keep the last snapshot active while waiting for generated audio.
        sounding = until(lambda ack: ack.get('audio_peak', 0) > .00002, timeout=45)
        print('PASS: generated audio reaches the output callback, peak {:.6f}'.format(sounding['audio_peak']), flush=True)
        mapping.pause()
        state.update(mapping.tick(time.monotonic()))
        until(lambda ack: ack.get('playing') is False and ack.get('volume') == -60)
        print('PASS: dance melody and harmony guide native audio; pause silences.', flush=True)
        state.update(playing=True, notes=[64])
        until(lambda ack: ack.get('playing') is True and ack.get('active_notes') == [64])
        state.update(notes=[])
        until(lambda ack: ack.get('active_notes') == [])
        print('PASS: piano note on/off in native Jam.', flush=True)
        state.update(playing=False)
        until(lambda ack: ack.get('playing') is False)
        print('PASS: pause silences the native app.', flush=True)
    finally:
        if initial and child.poll() is None:
            state.update(notes=[], playing=False, style_step=0, volume=initial['volume'],
                         guidance=initial['guidance'], volume_active=True, guidance_active=True)
            state.update(chaos=initial.get('chaos', 0.5), chaos_active=True)
            for _ in range(5):
                bridge.send(state)
                time.sleep(0.03)
        bridge.close()
        child.terminate()
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
        log.close()
        if initial and initial.get('prompt'):
            # Restore the saved style text as well as numeric controls. The
            # preset rocker may have started from a different list index.
            subprocess.run(['defaults','write','org.motiontomusic.jam','Jam_Prompt',initial['prompt']],check=True)


if __name__ == '__main__':
    main()
