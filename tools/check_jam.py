"""Native Jam smoke test with explicit simulated controls, without Bluetooth."""
import os
from pathlib import Path
import plistlib
import socket
import subprocess
import sys
import time

from launch_four_watch import find_assets
from prepare_mrt2 import ROOT, UPSTREAM_SHA

sys.path.insert(0, str(ROOT))
from motion_music.four_watch.bridge import Bridge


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
        print('PASS: model/UI/bridge ready; style {}'.format(initial['prompt']), flush=True)
        state.update(volume=-18, volume_active=True, guidance=3.25, guidance_active=True)
        until(lambda ack: abs(ack.get('volume', 99) + 18) < 0.01 and abs(ack.get('guidance', 99) - 3.25) < 0.01)
        print('PASS: Volume and Notes strength reached the native controls.', flush=True)
        state.update(style_step=1)
        changed = until(lambda ack: ack.get('prompt') and ack['prompt'] != initial['prompt'])
        for _ in range(20):
            bridge.send(state)
            time.sleep(0.02)
            bridge.poll()
        if bridge.ack['prompt'] != changed['prompt']:
            raise RuntimeError('Repeated snapshot advanced the style more than once')
        state.update(style_step=0)
        until(lambda ack: ack.get('prompt') == initial['prompt'])
        print('PASS: next/previous style arrows and duplicate suppression.', flush=True)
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


if __name__ == '__main__':
    main()
