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
                import motion_music.four_watch.__main__ as performance
                from motion_music.four_watch.__main__ import main
                from motion_music.four_watch.mapping import FourWatchMapping
                diagnostics = []
                original_tick = FourWatchMapping.tick
                def observe(mapping, now):
                    state = original_tick(mapping, now)
                    diagnostics.append((state, mapping.enabled, {r: (l.ready, l.status, l.pitch, l.armed) for r, l in mapping.limbs.items()}))
                    return state
                original_demo = performance.demo_packet
                gesture_started = None
                def calibrated_demo(role, _elapsed):
                    nonlocal gesture_started
                    from dataclasses import replace
                    # Calibrate first, then send actual acceleration gestures
                    # through the rendered controller and UDP snapshots.
                    ready = diagnostics and all(limb[0] and limb[3] for limb in diagnostics[-1][2].values())
                    if not ready:
                        return original_demo(role, 0)
                    if gesture_started is None:
                        gesture_started = time.monotonic()
                    elapsed = time.monotonic() - gesture_started
                    if role in ('LH', 'RH'):
                        return original_demo(role, 2 + elapsed if elapsed > 0.2 else 0)
                    magnitude = 1.0
                    if role == 'LF' and 0.30 <= elapsed < 0.34:
                        magnitude = 1.9
                    elif role == 'RF' and 0.80 <= elapsed < 0.84:
                        magnitude = 2.8
                    elif role == 'RF' and 1.30 <= elapsed < 1.34:
                        magnitude = 1.9
                    return replace(original_demo(role, 0), az=magnitude)
                def finish():
                    deadline = time.monotonic() + 8
                    while not pygame.display.get_init() and time.monotonic() < deadline:
                        time.sleep(0.01)
                    import json
                    # Finish only after the jump style change reaches transport.
                    while time.monotonic() < deadline:
                        try:
                            if any({45, 48, 52}.issubset(json.loads(line).get('notes', [])) for line in capture.read_text().splitlines()):
                                break
                        except (OSError, ValueError):
                            pass
                        time.sleep(0.05)
                    pygame.event.post(pygame.event.Event(pygame.QUIT))
                thread = threading.Thread(target=finish, daemon=True)
                thread.start()
                args = ['four-watch', '--demo', '--app', str(app), '--model', str(root / 'model'), '--resources', str(root)]
                with patch.object(sys, 'argv', args), patch.object(FourWatchMapping, 'tick', observe), \
                        patch.object(performance, 'demo_packet', calibrated_demo), \
                        patch.object(performance, 'SETTINGS', root / 'test-settings.json'):
                    self.assertEqual(main(), 0)
                thread.join(timeout=5)
            import json
            snapshots = [json.loads(line) for line in capture.read_text().splitlines()]
            self.assertGreater(len(snapshots), 25)
            self.assertFalse(snapshots[0]['playing'])
            self.assertTrue(any(p['playing'] for p in snapshots))
            self.assertTrue(any(p['notes'] for p in snapshots), diagnostics[-3:])
            self.assertTrue(any({48, 52, 55}.issubset(p['notes']) for p in snapshots), 'C foot chord missing')
            self.assertTrue(any({45, 48, 52}.issubset(p['notes']) for p in snapshots), 'Am foot chord missing')
            self.assertTrue(any(any(60 <= n <= 72 for n in p['notes']) for p in snapshots if len(p['notes']) == 1), 'Hand melody missing')
            self.assertTrue(any(p['guidance_active'] for p in snapshots), 'Conductor expression missing')
            self.assertTrue(all(not p['volume_active'] for p in snapshots))
            self.assertEqual(max(p['style_step'] for p in snapshots), 1)
            self.assertEqual(sorted(set(p['seq'] for p in snapshots)), [p['seq'] for p in snapshots])


if __name__ == '__main__':
    unittest.main()
