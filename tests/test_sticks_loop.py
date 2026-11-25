"""Run the real GUI/controller loop against a separate UDP test process.

This verifies the Python path only; the fixture is not an MRT2 inference engine.
"""
import os
import math
from pathlib import Path
import plistlib
import shlex
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch


class LoopTests(unittest.TestCase):
    def test_demo_loop_handshake_snapshots_and_clean_exit(self):
        with tempfile.TemporaryDirectory(prefix='motion test ') as tmp:
            root = Path(tmp)
            app = root / 'Fake Jam.app'
            (app / 'Contents/MacOS').mkdir(parents=True)
            (app / 'Contents/Info.plist').write_bytes(plistlib.dumps({'CFBundleExecutable': 'fake'}))
            target = app / 'Contents/MacOS/fake'
            fixture = root / 'fixture.py'
            fixture.write_text('''
import json, os, socket
from pathlib import Path
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.bind(('127.0.0.1', int(os.environ['MOTION_WATCH_PORT'])))
with Path(os.environ['MOTION_TEST_CAPTURE']).open('w', buffering=1) as log:
    while True:
        data, peer = s.recvfrom(8192)
        p = json.loads(data)
        log.write(json.dumps(p) + '\\n')
        s.sendto(json.dumps(dict(v=2, token=p['token'], seq=p['seq'], ready=True)).encode(), peer)
''')
            target.write_text('#!/bin/sh\nexec {} {}\n'.format(shlex.quote(sys.executable), shlex.quote(str(fixture))))
            target.chmod(0o755)
            capture = root / 'snapshots.jsonl'
            # SDL dummy exercises rendering without opening a test window.
            with patch.dict(os.environ, {'SDL_VIDEODRIVER': 'dummy', 'MOTION_TEST_CAPTURE': str(capture)}):
                import pygame
                import motion_music.sticks.jam as performance
                from motion_music.sticks.jam import main
                from motion_music.sticks.mapping import StickMapping
                diagnostics = []
                original_tick = StickMapping.tick
                def observe(mapping, now):
                    state = original_tick(mapping, now)
                    diagnostics.append((state, mapping.enabled, {r: (l.ready, l.status, l.pitch, l.armed) for r, l in mapping.devices.items()}))
                    return state
                original_demo = performance.demo_packet
                gesture_started = None
                play_gestures = threading.Event()
                def calibrated_demo(role, _elapsed):
                    nonlocal gesture_started
                    from dataclasses import replace
                    # Calibrate first, then send actual acceleration gestures
                    # through the rendered controller and UDP snapshots.
                    ready = play_gestures.is_set() and diagnostics and all(
                        limb[0] and limb[3] for limb in diagnostics[-1][2].values())
                    if not ready:
                        return original_demo(role, 0)
                    if gesture_started is None:
                        gesture_started = time.monotonic()
                    elapsed = time.monotonic() - gesture_started
                    if role == 'LH':
                        return replace(original_demo(role,0),az=1.3 if .2<elapsed<.65 else 1.)
                    if role == 'RH':
                        return original_demo(role,2+elapsed if elapsed>.2 else 0)
                    foot=.3*math.sin(elapsed*9+(math.pi if role=='SR' else 0))
                    return replace(original_demo(role,0), az=1+foot, gz=120 if elapsed>.7 else 0)
                def finish():
                    deadline = time.monotonic() + 15
                    while not pygame.display.get_init() and time.monotonic() < deadline:
                        time.sleep(0.01)
                    # Test the current chord through the same bridge while all sticks are still.
                    while time.monotonic() < deadline:
                        if diagnostics and diagnostics[-1][2]['SL'][3]:
                            break
                        time.sleep(.02)
                    pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(930, 35)))
                    time.sleep(4.2)
                    play_gestures.set()
                    import json
                    # Still samples calibrate automatically before gesture notes reach the transport.
                    while time.monotonic() < deadline:
                        try:
                            if any({50,53,57}.issubset(json.loads(line).get('notes',[])) for line in capture.read_text().splitlines()) and any(json.loads(line).get('style_step') == 1 for line in capture.read_text().splitlines()):
                                break
                        except (OSError, ValueError):
                            pass
                        time.sleep(0.05)
                    pygame.event.post(pygame.event.Event(pygame.QUIT))
                thread = threading.Thread(target=finish, daemon=True)
                thread.start()
                args = ['sticks', '--demo', '--app', str(app), '--model', str(root / 'model'), '--resources', str(root)]
                with patch.object(sys, 'argv', args), patch.object(StickMapping, 'tick', observe), \
                        patch.object(performance, 'demo_packet', calibrated_demo), \
                        patch.object(performance, 'SETTINGS', root / 'test-settings.json'):
                    self.assertEqual(main(), 0)
                thread.join(timeout=5)
            import json
            snapshots = [json.loads(line) for line in capture.read_text().splitlines()]
            self.assertGreater(len(snapshots), 25)
            self.assertFalse(snapshots[0]['playing'])
            self.assertTrue(any(p['notes'] == [48, 52, 55] and p['volume'] == -18. for p in snapshots))
            self.assertTrue(any(p['playing'] for p in snapshots))
            self.assertTrue(any(any(n>=60 for n in p['notes']) for p in snapshots))
            self.assertTrue(any({50,53,57}.issubset(p['notes']) for p in snapshots))
            self.assertTrue(any(p['volume'] > -35 for p in snapshots))
            self.assertTrue(any(p['volume_active'] for p in snapshots))
            self.assertTrue(all(p['volume_active'] for p in snapshots if p['playing']))
            self.assertTrue(any(p['chaos_active'] for p in snapshots))
            self.assertTrue(any(p['guidance'] > 2 for p in snapshots))
            self.assertEqual(max(p['style_step'] for p in snapshots), 1)
            self.assertTrue(all(p.get('transport_request_seq', 0) == 0 for p in snapshots))
            self.assertEqual(sorted(set(p['seq'] for p in snapshots)), [p['seq'] for p in snapshots])


if __name__ == '__main__':
    unittest.main()
