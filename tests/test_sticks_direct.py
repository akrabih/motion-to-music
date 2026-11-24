"""Test the sound itself: silence, causal motion, spectrum, latency and dropout."""
import math
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import numpy as np
from helo import MotionPacket
from motion_music.sticks.direct import MovementSynth, movement_controls
from motion_music.sticks.mapping import StickMapping, STICKS


class DirectAudioTests(unittest.TestCase):
    def control(self, energy=.5, register=.3, texture=.2, at=0, enabled=True):
        return dict(energy=energy,register=register,texture=texture,at=at,enabled=enabled)

    def render(self, synth, seconds, controls):
        blocks=[]
        for i in range(round(seconds*48000/256)):
            now=i*256/48000
            synth.update(dict(controls,at=now))
            blocks.append(synth.render(256,now))
        return np.concatenate(blocks)

    def test_no_motion_is_exactly_silent(self):
        audio=self.render(MovementSynth(),1,self.control(energy=0))
        self.assertEqual(np.max(np.abs(audio)),0)

    def test_sound_responds_within_50ms_without_waiting_for_notes(self):
        synth=MovementSynth()
        audio=self.render(synth,.05,self.control())
        self.assertGreater(np.max(np.abs(audio)),.02)
        self.assertTrue(np.isfinite(audio).all())
        self.assertLess(np.max(np.abs(audio)),.5)

    def test_register_changes_spectrum_not_just_volume(self):
        def centroid(register):
            audio=self.render(MovementSynth(),1,self.control(register=register))[-24000:,0]
            power=abs(np.fft.rfft(audio*np.hanning(len(audio))))**2
            frequencies=np.fft.rfftfreq(len(audio),1/48000)
            return np.sum(power*frequencies)/np.sum(power)
        self.assertGreater(centroid(.85),2*centroid(.1))

    def test_texture_changes_waveform_at_same_energy(self):
        smooth=self.render(MovementSynth(),1,self.control(texture=0))
        rough=self.render(MovementSynth(),1,self.control(texture=1))
        self.assertGreater(np.sqrt(np.mean((smooth-rough)**2)),.005)

    def test_input_timeout_and_pause_decay_to_silence(self):
        synth=MovementSynth()
        self.render(synth,.5,self.control())
        synth.update(self.control(at=0))
        for i in range(200):
            audio=synth.render(256,1+i*256/48000)
        self.assertLess(np.max(np.abs(audio)),.00001)

    def test_same_controls_produce_identical_audio(self):
        controls=self.control()
        np.testing.assert_array_equal(self.render(MovementSynth(),.5,controls),
                                      self.render(MovementSynth(),.5,controls))

    def test_sensor_swap_is_identical_and_sample_loss_stops_output(self):
        def run(moving_role):
            mapping=StickMapping()
            result=[]
            for i in range(125):
                now=i*.02
                for role in STICKS:
                    gyro=100*math.sin((now-.6)*3) if now>.6 and role==moving_role else 0
                    mapping.feed(role,MotionPacket(0,0,1,0,0,gyro,i*20,2,0 if role=='LH' else 1,0,80),now)
                result.append(movement_controls(mapping,now))
            return mapping,result
        mapping,left=run('LH')
        _,right=run('RH')
        self.assertEqual(left,right)
        self.assertGreater(max(c['energy'] for c in left),.1)
        self.assertEqual(movement_controls(mapping,2.7)['energy'],0)
        mapping.pause()
        self.assertFalse(movement_controls(mapping,2.72)['enabled'])

    def test_direct_dashboard_demo_publishes_sound_controls(self):
        from motion_music.sticks import __main__ as app
        import pygame
        values=[]
        original=MovementSynth.update
        def capture(synth,controls):
            values.append(controls)
            original(synth,controls)
        def finish():
            deadline=time.monotonic()+5
            while time.monotonic()<deadline:
                if values and values[-1]['energy']>.15:
                    break
                time.sleep(.02)
            pygame.event.post(pygame.event.Event(pygame.QUIT))
        with tempfile.TemporaryDirectory() as temp, \
                patch.object(app,'INSTANCE_LOCK',Path(temp)/'test.lock'), \
                patch.dict(os.environ,{'SDL_VIDEODRIVER':'dummy'}), \
                patch.object(sys,'argv',['direct','--demo']), \
                patch.object(MovementSynth,'start'), \
                patch.object(MovementSynth,'update',capture), \
                patch('sounddevice.query_devices',return_value={'name':'Test output'}):
            thread=threading.Thread(target=finish,daemon=True)
            thread.start()
            self.assertEqual(app.main(),0)
            thread.join(1)
        self.assertTrue(any(c['energy']>.15 for c in values))


if __name__=='__main__':
    unittest.main()
