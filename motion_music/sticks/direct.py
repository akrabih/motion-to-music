"""Immediate continuous movement synthesis. No model, score, tempo, or sequencer."""
import math
import time
import numpy as np
from motion_music.motion import clamp


def movement_controls(mapping, now):
    mapping.tick(now)  # Handles stale input and pause.
    hands = [h for h in mapping.limbs.values() if mapping.enabled and h.ready and h.armed
             and h.last_sample is not None and now-h.last_sample <= .12]
    energy = math.sqrt(sum(h.mapper.drive**2 for h in hands)/2)
    translation = math.sqrt(sum(clamp((h.dynamic-.04)/.65)**2 for h in hands)/2)
    rotation = math.sqrt(sum(clamp((h.rotation-8)/220)**2 for h in hands)/2)
    weight = sum(h.mapper.drive**2 for h in hands)
    texture = sum(h.roughness*h.mapper.drive**2 for h in hands)/weight if weight > .001 else 0.
    # Motion speeds, not wrist angles, determine the spectral register.
    register = clamp(.65*translation+.35*rotation)
    return dict(energy=clamp(energy), register=register, texture=clamp(texture),
                enabled=bool(hands), at=now)


class MovementSynth:
    def __init__(self, sample_rate=48000):
        self.sample_rate = sample_rate
        self.controls = dict(energy=0., register=0., texture=0., enabled=False, at=-math.inf)
        self.frequencies = 440*2**((np.array([48, 50, 52, 55, 57, 60, 64, 67, 72])-69)/12)
        self.phase = np.zeros(len(self.frequencies))
        self.weights = np.zeros(len(self.frequencies))
        self.amplitude = self.texture = 0.
        self.peak = 0.
        self.underflows = 0
        self.stream = None
        self.test_until = -math.inf
        self.test_phase = 0.

    def update(self, controls):
        # Assignment publishes a complete immutable-by-convention snapshot.
        self.controls = dict(controls)

    def render(self, frames, now=None):
        now = time.monotonic() if now is None else now
        c = self.controls
        live = c['enabled'] and now-c['at'] < .20
        energy = c['energy'] if live else 0.
        amplitude = .30*clamp((energy-.025)/.65)**.7
        centre = 1.+6.*c['register']
        width = .8+1.4*c['texture']
        desired = np.exp(-.5*((np.arange(len(self.weights))-centre)/width)**2)
        desired /= max(1., np.sum(desired))
        sample = np.arange(1, frames+1)/self.sample_rate
        # Per-sample envelopes prevent clicks when BLE controls arrive.
        amplitude_tau = .025 if amplitude > self.amplitude else .085
        amp = amplitude+(self.amplitude-amplitude)*np.exp(-sample/amplitude_tau)
        weights = desired[:,None]+(self.weights-desired)[:,None]*np.exp(-sample[None,:]/.055)
        texture = c['texture']+(self.texture-c['texture'])*np.exp(-sample/.06)
        phase = self.phase[:,None]+2*np.pi*self.frequencies[:,None]*sample[None,:]
        # Motion roughness changes harmonic content; register changes the blend
        # of consonant resonances. Neither runs a timed melody in the background.
        tone = np.sin(phase)+(.08+.32*texture[None,:])*np.sin(2*phase)
        mono = np.sum(tone*weights, axis=0)*amp
        output = np.column_stack((mono, mono))
        self.phase = np.mod(phase[:,-1], 2*np.pi)
        self.weights = weights[:,-1]
        self.amplitude, self.texture = amp[-1], texture[-1]
        if now < self.test_until:
            test_phase = self.test_phase+2*np.pi*440*sample
            output += (.06*np.sin(test_phase))[:,None]
            self.test_phase = test_phase[-1] % (2*np.pi)
        output = np.tanh(output).astype(np.float32)
        self.peak = float(np.max(np.abs(output)))
        return output

    def start(self, device=None):
        import sounddevice as sd
        def callback(outdata, frames, _time, status):
            if status:
                self.underflows += 1
            outdata[:] = self.render(frames)
        self.stream = sd.OutputStream(samplerate=self.sample_rate, blocksize=256,
                                      channels=2, dtype='float32', device=device,
                                      latency='low', callback=callback)
        self.stream.start()

    def close(self):
        if self.stream:
            self.stream.stop()
            self.stream.close()
            self.stream = None
