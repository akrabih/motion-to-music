"""Wrist-only Kalman estimation. Leg sensing deliberately uses its own pipeline."""
import math
from collections import deque


def norm(values):
    return math.sqrt(sum(v*v for v in values))


class KalmanAxis:
    """Value/rate state, constant-rate prediction, scalar noisy observation.

    F=[[1,dt],[0,1]], H=[1,0]. Q is the integrated white rate-noise
    covariance; R is measured stationary sensor variance. No position state.
    """
    def __init__(self, value, measurement_variance, process_variance):
        self.r = max(1e-10,measurement_variance)
        self.q = process_variance
        self.reset(value)

    def reset(self, value):
        self.value, self.rate = value, 0.
        self.p00, self.p01, self.p11 = self.r, 0., self.q

    def update(self, observation, dt):
        dt = max(.001,min(.08,dt))
        predicted = self.value+dt*self.rate
        p00 = self.p00+2*dt*self.p01+dt*dt*self.p11+self.q*dt**3/3
        p01 = self.p01+dt*self.p11+self.q*dt*dt/2
        p11 = self.p11+self.q*dt
        innovation = observation-predicted
        s = p00+self.r
        k0, k1 = p00/s, p01/s
        self.value = predicted+k0*innovation
        self.rate += k1*innovation
        self.p00 = max(1e-12,(1-k0)*p00)
        self.p01 = (1-k0)*p01
        self.p11 = max(1e-12,p11-k1*p01)
        return self.value


class WristKalmanMotion:
    """Six filtered axes, gravity compensation, noise calibration and rest gate."""
    def __init__(self):
        self.last_time = None
        self.ready = False
        self.armed = self.moving = self.stationary = False
        self.samples = []
        self.recent = deque()
        self.filters = []
        self.bias = (0.,0.,0.)
        self.gravity = (0.,0.,1.)
        self.rest_g = 1.
        self.acceleration = (0.,0.,1.)
        self.gyro = (0.,0.,0.)
        self.linear = self.rotation = self.activity = 0.
        self.linear_on, self.rotation_on = .10, 35.
        self.accel_span = .03
        self.quiet_since = self.rise_since = None
        self.last_motion = -math.inf

    def disarm(self):
        self.armed = self.moving = False
        self.quiet_since = self.rise_since = None
        self.last_motion = -math.inf

    def calibrate(self, a, g, now):
        if not .85<norm(a)<1.15 or norm(g)>15.:
            self.samples.clear()
            return
        if self.samples and (norm(tuple(v-w for v,w in zip(a,self.samples[0][1])))>.06
                             or norm(tuple(v-w for v,w in zip(g,self.samples[0][2])))>8.):
            self.samples.clear()
        self.samples.append((now,a,g))
        if now-self.samples[0][0]<.6 or len(self.samples)<20:
            return
        observations=[sample[1]+sample[2] for sample in self.samples]
        means=tuple(sum(s[i] for s in observations)/len(observations) for i in range(6))
        variances=tuple(sum((s[i]-means[i])**2 for s in observations)/len(observations) for i in range(6))
        self.bias=means[3:]
        self.rest_g=norm(means[:3])
        self.gravity=tuple(v/self.rest_g for v in means[:3])
        self.filters=[KalmanAxis(means[i] if i<3 else 0.,max(variances[i],.000144 if i<3 else 1.),2. if i<3 else 5000.)
                      for i in range(6)]
        self.linear_on=max(.10,8*math.sqrt(sum(variances[:3])))
        self.rotation_on=max(35.,8*math.sqrt(sum(variances[3:])))
        self.accel_span=max(.03,6*math.sqrt(max(variances[:3])))
        self.ready=self.armed=self.stationary=True
        self.samples.clear()

    def update(self, packet, now, enabled=True):
        dt=.02 if self.last_time is None else now-self.last_time
        if dt<=0:
            return
        if dt>.12:
            self.__init__()
            dt=.02
        self.last_time=now
        a=(packet.ax,packet.ay,packet.az)
        g=(packet.gx,packet.gy,packet.gz)
        # Near-zero g and multi-g peaks are valid during dance. Reject only
        # corrupt/implausible readings, using the existing IMU transport limits.
        if (not all(math.isfinite(v) for v in a+g)
                or norm(a)>32. or norm(g)>3500.):
            self.__init__()
            self.last_time=now
            return
        if not self.ready:
            self.calibrate(a,g,now)
            if not enabled:
                self.disarm()
            return
        corrected=tuple(v-b for v,b in zip(g,self.bias))
        filtered=tuple(f.update(v,dt) for f,v in zip(self.filters,a+corrected))
        self.acceleration,self.gyro=filtered[:3],filtered[3:]
        self.rotation=norm(self.gyro)
        # Rotate gravity into the new body frame using the filtered gyro.
        angle=math.radians(self.rotation)*dt
        if angle>1e-9:
            axis=tuple(v/self.rotation for v in self.gyro)
            x,y,z=self.gravity
            u,v,w=axis
            cross=(v*z-w*y,w*x-u*z,u*y-v*x)
            dot=sum(k*l for k,l in zip(axis,self.gravity))
            c,s=math.cos(angle),math.sin(angle)
            self.gravity=tuple(k*c-j*s+i*dot*(1-c) for k,j,i in zip(self.gravity,cross,axis))
        self.recent.append((now,a,corrected))
        while self.recent and now-self.recent[0][0]>.3:
            self.recent.popleft()
        self.stationary=(len(self.recent)>=6 and now-self.recent[0][0]>=.24
                         and all(max(s[1][i] for s in self.recent)-min(s[1][i] for s in self.recent)<self.accel_span for i in range(3))
                         and max(norm(s[2]) for s in self.recent)<max(6.,self.rotation_on*.2)
                         and abs(norm(a)-self.rest_g)<.06)
        if self.stationary:
            mean=tuple(sum(s[1][i] for s in self.recent)/len(self.recent) for i in range(3))
            length=norm(mean)
            self.gravity=tuple(v/length for v in mean)
            self.acceleration=mean
            for f,value in zip(self.filters,mean+(0.,0.,0.)):
                f.reset(value)
            self.gyro=(0.,0.,0.)
            self.linear=self.rotation=self.activity=0.
            self.moving=False
            self.rise_since=None
            if self.quiet_since is None:
                self.quiet_since=now
            if now-self.quiet_since>=.2:
                self.armed=True
        else:
            self.quiet_since=None
            residual=tuple(v-self.rest_g*r for v,r in zip(self.acceleration,self.gravity))
            self.linear=norm(residual)
            # Slowly correct gravity only during low acceleration and rotation.
            if self.linear<.12 and self.rotation<20.:
                alpha=1-math.exp(-dt/.3)
                direction=tuple(v/norm(self.acceleration) for v in self.acceleration)
                gravity=tuple(v+alpha*(w-v) for v,w in zip(self.gravity,direction))
                length=norm(gravity)
                self.gravity=tuple(v/length for v in gravity)
            self.activity=max(self.linear/self.linear_on,self.rotation/self.rotation_on)
            raw_linear=norm(tuple(v-self.rest_g*r for v,r in zip(a,self.gravity)))
            raw_active=raw_linear>self.linear_on*.65 or norm(corrected)>self.rotation_on*.65
            if self.armed and raw_active and self.activity>=1.:
                if self.rise_since is None:
                    self.rise_since=now
                if now-self.rise_since>=.06-1e-9:
                    self.moving=True
                self.last_motion=now
            else:
                self.rise_since=None
            if self.moving and now-self.last_motion>.18:
                self.moving=False
        if not enabled:
            self.disarm()
