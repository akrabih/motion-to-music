"""Native Jam smoke test with explicit simulated controls, without Bluetooth."""
import os
from pathlib import Path
import plistlib
import socket
import subprocess
import sys
import time

from launch_camera import find_assets
from prepare_mrt2 import ROOT, UPSTREAM_SHA

sys.path.insert(0, str(ROOT))
from motion_music.camera.flow import FlowInstrument, flow_demo_pose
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
        print('PASS: controller pause/resume requests and stale-request rejection.',flush=True)
        controller = FlowInstrument()
        snapshot = None
        for frame in range(450):
            now = frame * .02
            controller.observe(flow_demo_pose(now), now)
            if snapshot is None and controller.bass_hit(now) is not None:
                candidate = controller.tick(now)
                if candidate['playing'] and len(candidate['notes']) >= 3:
                    snapshot = candidate
        if snapshot is None or controller.style_step != 1:
            raise RuntimeError('Simulated choreography did not produce a bass accent and style change')
        state.update(style_step=controller.style_step)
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
        state.update(snapshot, style_step=0)
        until(lambda ack: ack.get('playing') is True and set(ack.get('active_notes', [])) == set(snapshot['notes'])
              and abs(ack.get('volume', 99) - snapshot['volume']) < .01
              and abs(ack.get('guidance', 99) - snapshot['guidance']) < .01)
        sounding = until(lambda ack: ack.get('audio_peak', 0) > .00002, timeout=45)
        print('PASS: dance guidance reached Jam and produced audio, peak {:.6f}'.format(sounding['audio_peak']), flush=True)

        controller.set_enabled(False)
        state.update(controller.tick(now), style_step=0, transport_request_seq=4, transport_request_playing=False)
        until(lambda ack: ack.get('playing') is False and ack.get('active_notes') == [] and ack.get('volume') == -60)
        print('PASS: pause cleared note guidance and silenced the native app.', flush=True)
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
