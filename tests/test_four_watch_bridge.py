"""Actual UDP round-trip: authentication, sequence and heartbeat expiry."""
import json
import select
import socket
import unittest

from motion_music.four_watch.bridge import Bridge, PROTOCOL


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.native = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.native.bind(('127.0.0.1', 0))
        self.native.settimeout(1)
        self.bridge = Bridge(self.native.getsockname()[1])

    def tearDown(self):
        self.bridge.close()
        self.native.close()

    def reply(self, ready=True, token=None, seq=None):
        packet, peer = self.native.recvfrom(8192)
        p = json.loads(packet)
        self.native.sendto(json.dumps(dict(v=PROTOCOL, token=token or p['token'],
                            seq=p['seq'] if seq is None else seq, ready=ready)).encode(), peer)
        # UDP delivery can finish after sendto returns, even on loopback.
        # Wait for delivery without changing the bridge's nonblocking poll.
        readable, _, _ = select.select([self.bridge.socket], [], [], 1)
        self.assertTrue(readable, 'Timed out waiting for the test acknowledgement')
        return p

    def test_snapshot_round_trip_and_expiry(self):
        state = {'notes': [60], 'guidance': 3.4, 'volume': -12,
                 'style_step': 1, 'volume_active': False, 'guidance_active': True, 'playing': True}
        self.bridge.send(state)
        p = self.reply()
        self.assertEqual(p['notes'], [60])
        self.assertTrue(self.bridge.poll(100))
        self.assertTrue(self.bridge.healthy(100.79))
        self.assertFalse(self.bridge.healthy(100.81))

    def test_reject_wrong_token_and_future_sequence(self):
        self.bridge.send({})
        self.reply(token='other-session')
        self.assertFalse(self.bridge.poll())
        self.bridge.send({})
        self.reply(seq=900)
        self.assertFalse(self.bridge.poll())

    def test_duplicate_ack_does_not_extend_heartbeat(self):
        self.bridge.send({})
        self.reply()
        self.assertTrue(self.bridge.poll(1))
        self.bridge.send({})
        self.reply(seq=1)
        self.assertFalse(self.bridge.poll(2))

    def test_loading_model_not_ready(self):
        self.bridge.send({})
        self.reply(ready=False)
        self.assertFalse(self.bridge.poll())

    def test_nonfinite_snapshot_rejected(self):
        with self.assertRaises(ValueError):
            self.bridge.send({'guidance': float('nan')})


if __name__ == '__main__':
    unittest.main()
