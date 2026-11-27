"""Continuous musical guidance from the dancer's whole-body motion."""

from dataclasses import dataclass
import math

from motion_music.camera.body import (
    ANKLES, HIPS, POSE_TIMEOUT, SHOULDERS, STYLE_COOLDOWN, WRISTS, BodyTurn, Pose, demo_pose, midpoint,
)
from motion_music.camera.instrument import Lane
from motion_music.motion import clamp

TORSO = SHOULDERS + HIPS
ARMS = (13, 14, *WRISTS)
LEGS = (25, 26, *ANKLES)
REGIONS = ((TORSO, .30), (ARMS, .38), (LEGS, .32))
FOOT_MARKERS = (*ANKLES, 29, 30, 31, 32)
STEP_FLASH_TIME = .44
BASS_NOTES = (48, 43, 36)  # Wider stances give the phrase a lower register.
MELODY = (60, 62, 64, 67, 69, 72, 74, 76)
# Spread the voicing as the dancer opens up. All four voicings share a tonal center.
HARMONY = ((48, 55, 64), (48, 55, 62, 64), (48, 55, 64, 69), (48, 55, 62, 64, 69))


class FootContact:
    """Detect the return of a lifted ankle, heel, or toe to its resting height."""

    def __init__(self, point):
        self.ground = point
        self.lifted_at = None
        self.high = point[1]
        self.down_speed = 0.
        self.settled_at = None

    def update(self, point, speed, scale, now, moving_step):
        x, y = point
        rise = (self.ground[1] - y) / scale
        if self.lifted_at is None:
            if rise >= .030 and speed < -.14:
                self.lifted_at = now
                self.high = y
            elif rise < .024 or abs(speed) < .10:
                self.ground = (x, self.ground[1] + .14 * (y - self.ground[1]))
            return None

        self.high = min(self.high, y)
        self.down_speed = max(self.down_speed, speed)
        if abs(speed) >= .16:
            self.settled_at = None
        elif self.settled_at is None:
            self.settled_at = now
        reached_ground = rise <= .012 and speed >= 0.
        # A traveling step can settle at a different image height from its starting point.
        changed_place = (moving_step and abs(x - self.ground[0]) >= .08 * scale
                         and y - self.high >= .035 * scale and self.settled_at is not None
                         and now - self.settled_at >= .06)
        if self.down_speed >= .22 and (reached_ground or changed_place):
            strength = clamp((self.down_speed - .22) / 1.8)
            self.__init__(point)
            return strength
        if now - self.lifted_at > 1.8:
            self.__init__(point)
        return None


@dataclass(frozen=True)
class BassHit:
    note: int
    velocity: int
    time: float
    leg: tuple


class FlowInstrument:
    def __init__(self):
        self.enabled = True
        self.style_step = 0
        self.last_style_gesture = -math.inf
        self.reset_gestures()

    def reset_gestures(self):
        self.last_pose = None
        self.points = {}
        self.velocities = {}
        self.scale = None
        self.energy = 0.
        self.roughness = 0.
        self.openness = None
        self.melody_lane = Lane(len(MELODY))
        self.harmony_lane = Lane(len(HARMONY), dwell=.22)
        self.moving = False
        self.turn = BodyTurn()
        self.contacts = {}
        self.hit = None

    def set_enabled(self, enabled):
        if enabled != self.enabled:
            self.enabled = enabled
            self.reset_gestures()

    def tracked(self, now):
        return self.enabled and self.last_pose is not None and now - self.last_pose <= POSE_TIMEOUT

    def advance_style(self, now):
        if self.enabled and now - self.last_style_gesture >= STYLE_COOLDOWN:
            self.style_step += 1
            self.last_style_gesture = now

    def observe(self, pose, now):
        if not self.enabled or pose is None:
            self.contacts.clear()
            self.turn.update({}, now)
            return
        points = {i: (point[0] * pose.aspect, point[1])
                  for i, point in enumerate(pose.points) if point is not None}
        if not all(i in points for i in TORSO):
            self.contacts.clear()
            self.turn.update({}, now)
            return
        scale = math.dist(midpoint(*(points[i] for i in SHOULDERS)),
                          midpoint(*(points[i] for i in HIPS)))
        if scale < .055:
            return
        dt = now - self.last_pose if self.last_pose is not None else None
        if dt is not None and dt <= 0.:
            return
        if dt is None or dt > POSE_TIMEOUT or not .72 <= scale / self.scale <= 1.38:
            self.reset_gestures()
            self.points, self.scale, self.last_pose = points, scale, now
            return

        alpha = 1. - math.exp(-dt / .055)
        foot_alpha = 1. - math.exp(-dt / .029)
        old = self.points
        self.points = {
            i: tuple(a + (foot_alpha if i in FOOT_MARKERS else alpha) * (b - a)
                     for a, b in zip(old[i], point)) if i in old else point
            for i, point in points.items()
        }
        self.scale += alpha * (scale - self.scale)
        self.last_pose = now
        unit = self.scale * dt
        velocities = {
            i: ((self.points[i][0] - old[i][0]) / unit, (self.points[i][1] - old[i][1]) / unit)
            for region, _ in REGIONS for i in region if i in self.points and i in old
        }
        self.track_motion(velocities, dt)
        self.velocities = velocities
        self.track_shape(now, dt)
        self.track_feet(old, unit, pose.aspect, now)
        world = {i: point for i, point in enumerate(pose.world_points) if point is not None}
        if self.turn.update(world, now):
            self.advance_style(now)

    def track_feet(self, old, unit, aspect, now):
        strikes = []
        for i in FOOT_MARKERS:
            if i not in self.points or i not in old:
                self.contacts.pop(i, None)
                continue
            if i not in self.contacts:
                self.contacts[i] = FootContact(old[i])
            point = self.points[i]
            down_speed = (point[1] - old[i][1]) / unit
            strength = self.contacts[i].update(point, down_speed, self.scale, now, i in ANKLES)
            if strength is not None:
                strikes.append((strength, i))
        if not strikes or self.hit is not None and now - self.hit.time < .145:
            return

        # Combine heel, toe, and ankle observations into a single musical onset.
        left, right = (self.points.get(i) for i in ANKLES)
        stance = abs(left[0] - right[0]) / self.scale if left is not None and right is not None else .8
        register = int(stance >= .65) + int(stance >= 1.09)
        strength, foot = max(strikes, key=lambda strike: strike[0])
        side = (foot - ANKLES[0]) % 2
        joints = (HIPS[side], 25 + side, foot)
        leg = tuple((x / aspect, y) for x, y in (self.points[i] for i in joints if i in self.points))
        self.hit = BassHit(BASS_NOTES[register], round(66 + 40 * strength), now, leg)

    def step_feedback(self, now):
        if self.tracked(now) and self.hit is not None and now - self.hit.time < STEP_FLASH_TIME:
            return self.hit
        return None

    def bass_hit(self, now):
        if self.tracked(now) and self.hit is not None and now - self.hit.time < .21:
            return self.hit
        return None

    def track_motion(self, velocities, dt):
        speed = roughness = weight = 0.
        for region, contribution in REGIONS:
            active = [i for i in region if i in velocities]
            if len(active) < 2:
                continue
            speeds = {i: math.hypot(*velocities[i]) for i in active}
            speed += contribution * sum(min(3.5, value) for value in speeds.values()) / len(active)
            change = [clamp((math.dist(velocities[i], self.velocities[i])
                             / (dt * (.45 + speeds[i])) - 2.) / 10.)
                      * clamp(speeds[i] / .55) for i in active if i in self.velocities]
            if change:
                roughness += contribution * sum(change) / len(change)
            weight += contribution

        target = speed / weight if weight else 0.
        time_constant = .12 if target > self.energy else .27
        self.energy += (1. - math.exp(-dt / time_constant)) * (target - self.energy)
        target = roughness / weight if weight else 0.
        self.roughness += (1. - math.exp(-dt / .16)) * (target - self.roughness)
        self.moving = self.energy >= (.085 if self.moving else .17)

    def track_shape(self, now, dt):
        points = self.points
        # Relative spread keeps a side-step from transposing the notes.
        # Estimate from the visible side when a wrist or ankle is occluded.
        shoulders = midpoint(*(points[i] for i in SHOULDERS))
        hips = midpoint(*(points[i] for i in HIPS))
        wrists = [points[i] for i in WRISTS if i in points]
        feet = [points[i] for i in ANKLES if i in points]
        spread = [(.72, max(0., self.span(wrists, shoulders)
                              - .55 * math.dist(*(points[i] for i in SHOULDERS))))] if wrists else []
        if feet:
            spread.append((.28, self.span(feet, hips)))
        if spread:
            reach = sum(weight * width for weight, width in spread) / sum(weight for weight, _ in spread)
            target = clamp((reach / self.scale - .17) / 1.48)
        else:
            target = self.openness if self.openness is not None else .25
        if self.openness is None:
            self.openness = target
        else:
            self.openness += (1. - math.exp(-dt / .22)) * (target - self.openness)
        self.melody_lane.update(self.openness, now)
        self.harmony_lane.update(self.openness, now)

    @staticmethod
    def span(points, center):
        if len(points) == 2:
            return math.dist(*points)
        return 2. * abs(points[0][0] - center[0])

    def local_notes(self, now):
        if self.tracked(now) and self.moving and self.melody_lane.index is not None:
            return (MELODY[self.melody_lane.index],)
        return ()

    def local_controls(self):
        strength = clamp((self.energy - .085) / 1.35)
        return round(57 + 54 * strength), round(25 + 68 * self.roughness)

    def tick(self, now):
        playing = self.tracked(now) and self.moving
        notes = list(self.local_notes(now))
        if playing and self.harmony_lane.index is not None:
            notes.extend(HARMONY[self.harmony_lane.index])
        bass = self.bass_hit(now)
        if playing and bass is not None:
            notes.append(bass.note)
        notes = sorted(set(notes))
        strength = clamp((self.energy - .085) / 1.35)
        volume = -60. + 50. * strength ** .36 if playing else -60.
        return dict(notes=notes, playing=playing, volume=volume, volume_active=True,
                    guidance=4.3 - 1.5 * self.roughness if notes else 0., guidance_active=True,
                    chaos=.12 + .65 * self.roughness if playing else .12, chaos_active=playing,
                    style_step=self.style_step)


def flow_demo_pose(t):
    """Demonstrate smooth sways, sharp steps, a twist, and coming to rest."""
    if t >= 10.:
        return None
    base = demo_pose(0.)
    time = max(0., t - .6)
    motion = clamp(time / .45) * clamp((8.05 - time) / .65)
    sway = .047 * math.sin(2.5 * time) * motion
    breath = (.5 - .5 * math.cos(2.15 * time)) * motion
    accent_envelope = clamp((time - 3.9) / .3) * clamp((7.75 - time) / .35)
    accent = accent_envelope * math.tanh(3.3 * math.sin(8. * time))
    yaw = math.radians(54.) * clamp((time - 6.0) / .25) * clamp((6.87 - time) / .25)
    points = list(base.points)
    world = list(base.world_points)
    for side, sign in enumerate((-1, 1)):
        for i in (11, 23):
            x, y = base.points[i + side]
            points[i + side] = (.5 + (x - .5) * math.cos(yaw) + sway,
                                y + .018 * math.sin(3.8 * time) * motion)
            wx, wy, _ = world[i + side]
            world[i + side] = (wx * math.cos(yaw), wy, wx * math.sin(yaw))
        for i, spread, lift in ((13, .055, .045), (15, .18, .16)):
            x, y = base.points[i + side]
            points[i + side] = (x + sway + sign * spread * breath,
                                y - lift * breath + .055 * accent * sign)
        for i in (25, 27, 29, 31):
            x, y = base.points[i + side]
            step = max(0., sign * math.sin(3.8 * time)) * motion
            points[i + side] = (x + .6 * sway + sign * .047 * breath,
                                y - .051 * step + .023 * accent * sign)
    return Pose(tuple(points), base.aspect, tuple(world))
