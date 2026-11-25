"""Statistical filter checks and wrist calibration/recovery under sensor noise."""
import math
import random
import statistics
import unittest
from helo import MotionPacket
from motion_music.sticks.kalman import KalmanAxis, WristKalmanMotion


def packet(a=(0,0,1),g=(0,0,0),buttons=0):
    return MotionPacket(*a,*g,0,2,1,buttons,80)


class KalmanTests(unittest.TestCase):
    def test_filter_reduces_stationary_noise_without_changing_mean(self):
        rng=random.Random(17)
        f=KalmanAxis(1.,.05**2,2.)
        raw=[1+rng.gauss(0,.05) for _ in range(2000)]
        filtered=[f.update(v,.02) for v in raw]
        self.assertLess(statistics.pstdev(filtered[100:]),statistics.pstdev(raw[100:])*.75)
        self.assertAlmostEqual(statistics.mean(filtered[100:]),1.,delta=.01)
        self.assertGreater(f.p00,0.)
        self.assertGreater(f.p11,0.)
        self.assertGreaterEqual(f.p00*f.p11-f.p01*f.p01,-1e-10)

    def test_constant_rate_prediction_tracks_a_known_ramp(self):
        f=KalmanAxis(0.,.01,10.)
        for i in range(200):
            target=i*.02*.5
            estimate=f.update(target,.02)
        self.assertAlmostEqual(estimate,target,delta=.01)
        self.assertAlmostEqual(f.rate,.5,delta=.02)

    def test_all_axes_calibrate_bias_and_rest_without_false_movement(self):
        rng=random.Random(23)
        motion=WristKalmanMotion()
        moving=[]
        for i in range(600):
            a=tuple(v+rng.gauss(0,.004) for v in (.2,0,math.sqrt(.96)))
            g=tuple(v+rng.gauss(0,.3) for v in (2.,-1.5,.7))
            motion.update(packet(a,g),i*.02)
            moving.append(motion.moving)
        self.assertTrue(motion.ready)
        self.assertTrue(motion.armed)
        self.assertEqual(len(motion.filters),6)
        self.assertFalse(any(moving))
        self.assertAlmostEqual(motion.bias[0],2.,delta=.2)
        self.assertAlmostEqual(motion.bias[1],-1.5,delta=.2)

    def test_motion_during_calibration_does_not_arm(self):
        motion=WristKalmanMotion()
        for i in range(100):
            motion.update(packet(g=(0,0,100)),i*.02)
        self.assertFalse(motion.ready)
        self.assertFalse(motion.moving)

    def test_pause_and_sample_gap_require_fresh_settle(self):
        motion=WristKalmanMotion()
        for i in range(60):
            motion.update(packet(),i*.02)
        self.assertTrue(motion.ready)
        for i in range(60,85):
            motion.update(packet(g=(0,0,100)),i*.02,enabled=False)
        self.assertFalse(motion.moving)
        self.assertFalse(motion.armed)
        motion.update(packet(),2.)
        self.assertFalse(motion.ready)
        for i in range(1,60):
            motion.update(packet(),2.+i*.02)
        self.assertTrue(motion.ready)
        self.assertFalse(motion.moving)

    def test_strong_swing_and_low_g_are_valid_without_recalibration(self):
        motion=WristKalmanMotion()
        for i in range(60):
            motion.update(packet(),i*.02)
        # Captured dance gestures included >4 g and brief near-zero g.
        for i in range(60,70):
            a=(0,0,4.5) if i<65 else (0,0,.1)
            motion.update(packet(a=a,g=(0,0,600)),i*.02)
            self.assertTrue(motion.ready)
        for i in range(70,120):
            motion.update(packet(),i*.02)
            self.assertTrue(motion.ready)
        self.assertFalse(motion.moving)
        self.assertEqual(motion.activity,0.)

    def test_nonfinite_or_out_of_range_samples_remove_ready_state(self):
        for invalid in (packet(a=(float('nan'),0,1)),packet(g=(5000,0,0)),packet(a=(0,0,40))):
            motion=WristKalmanMotion()
            for i in range(60):
                motion.update(packet(),i*.02)
            motion.update(invalid,1.2)
            self.assertFalse(motion.ready)
            self.assertFalse(motion.moving)


if __name__=='__main__':
    unittest.main()
