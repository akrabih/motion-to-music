"""Versioned, acknowledged loopback snapshots; lost packets cannot stick notes."""
import json
import secrets
import socket
import time

PROTOCOL = 1


class Bridge:
    def __init__(self, port, token=None):
        self.token = token or secrets.token_hex(24)
        self.address = ('127.0.0.1', port)
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind(('127.0.0.1', 0))
        self.socket.setblocking(False)
        self.seq = 0
        self.ack = {}
        self.last_ack = None
        self.last_ack_seq = -1

    def send(self, state):
        self.seq += 1
        payload = dict(state, v=PROTOCOL, token=self.token, seq=self.seq)
        self.socket.sendto(json.dumps(payload, allow_nan=False, separators=(',', ':')).encode(), self.address)

    def poll(self, now=None):
        now = time.monotonic() if now is None else now
        for _ in range(128):
            try:
                data, source = self.socket.recvfrom(8192)
            except BlockingIOError:
                break
            if source != self.address:
                continue
            try:
                ack = json.loads(data)
                if (not isinstance(ack, dict) or ack.get('v') != PROTOCOL
                        or ack.get('token') != self.token):
                    continue
                seq = ack.get('seq')
                if type(seq) is not int or not self.last_ack_seq < seq <= self.seq:
                    continue
            except (ValueError, UnicodeError):
                continue
            self.ack, self.last_ack, self.last_ack_seq = ack, now, seq
        return self.healthy(now)

    def healthy(self, now=None):
        now = time.monotonic() if now is None else now
        return (self.last_ack is not None and now - self.last_ack < 0.8
                and self.ack.get('ready') is True)

    def close(self):
        self.socket.close()
