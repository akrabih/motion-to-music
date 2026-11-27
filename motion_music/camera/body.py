"""Map body gestures to playable notes and a separate Magenta backing track."""
from dataclasses import dataclass
import math

from motion_music.camera.instrument import Lane, SCALE
from motion_music.motion import clamp

SHOULDERS = (11, 12)
LEFT_WRIST, RIGHT_WRIST = WRISTS = (15, 16)
HIPS = (23, 24)
ANKLES = (27, 28)
POSE_CONNECTIONS = ((0, 11), (0, 12), (11, 12), (11, 13), (13, 15), (12, 14), (14, 16),
                    (11, 23), (12, 24), (23, 24), (23, 25), (24, 26), (25, 27), (26, 28),
                    (27, 29), (29, 31), (28, 30), (30, 32))
POSE_TIMEOUT = .22
STYLE_COOLDOWN = 1.2
DOUBLE_STEP_WINDOW = .14
CYMBAL_NOTE = 49
LEG_DRUMS = {
    ANKLES[0]: ((45, 'Low tom'), (36, 'Kick')),
    ANKLES[1]: ((42, 'Closed hi-hat'), (38, 'Snare')),
}
LEG_BASS = {
    ANKLES[0]: (48, 'C3'),
    ANKLES[1]: (43, 'G2'),
}


@dataclass(frozen=True)
class Pose:
    points: tuple
    aspect: float
    world_points: tuple = ()


def midpoint(a, b):
    return tuple((x + y) * .5 for x, y in zip(a, b))


def distance(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def torso_yaw(points, pair):
    left, right = (points[i] for i in pair)
    return math.degrees(math.atan2(left[2] - right[2], left[0] - right[0]))


class BodyTurn:
    def __init__(self):
        self.available = self.armed = False
        self.front_since = self.turn_since = None
        self.direction = 0

    def update(self, world, now):
        if not all(i in world for i in SHOULDERS + HIPS):
            self.__init__()
            return False
        self.available = True
        shoulders = torso_yaw(world, SHOULDERS)
        hips = torso_yaw(world, HIPS)
        if not self.armed:
            if max(abs(shoulders), abs(hips)) > 20.:
                self.front_since = None
            elif self.front_since is None:
                self.front_since = now
            elif now - self.front_since >= .20:
                self.armed = True
            return False

        direction = 0
        if abs(shoulders - hips) <= 30.:
            if shoulders >= 38. and hips >= 30.:
                direction = 1
            elif shoulders <= -38. and hips <= -30.:
                direction = -1
        if not direction or direction != self.direction:
            self.turn_since = now if direction else None
            self.direction = direction
        elif now - self.turn_since >= .09:
            self.armed = False
            self.front_since = self.turn_since = None
            self.direction = 0
            return True
        return False


class LegStroke:
    """Detect a directional stroke relative to this leg's previous extreme."""

    def __init__(self, position):
        self.high = self.low = position
        self.direction = 0

    def update(self, position, speed, ankle_speed):
        self.high = min(self.high, position)
        self.low = max(self.low, position)
        if self.direction != -1 and self.low - position >= .085 and speed < -.35 and ankle_speed < -.16:
            direction = -1
        elif self.direction != 1 and position - self.high >= .085 and speed > .35 and ankle_speed > .16:
            direction = 1
        else:
            return 0
        self.high = self.low = position
        self.direction = direction
        return direction


class BodyInstrument:
    def __init__(self):
        self.enabled = True
        self.style_step = 0
        self.last_style_gesture = -math.inf
        self.reset_gestures()

    def reset_gestures(self):
        self.points = {}
        self.last_pose = None
        self.scale = None
        self.pitch = Lane(len(SCALE))
        self.last_melody_motion = -math.inf
        self.backing = 0.
        self.turn = BodyTurn()
        self.leg_strokes = {}
        self.accents = {}
        self.drum_hits = []
        self.pending_downstroke = None
        self.cymbal_until = -math.inf

    def set_enabled(self, enabled):
        if enabled != self.enabled:
            self.enabled = enabled
            self.reset_gestures()

    def tracked(self, now):
        return self.last_pose is not None and now - self.last_pose <= POSE_TIMEOUT

    def advance_style(self, now):
        if now - self.last_style_gesture >= STYLE_COOLDOWN:
            self.style_step += 1
            self.last_style_gesture = now

    def track_hands(self, old, shoulders, unit, now):
        left = self.points.get(LEFT_WRIST)
        height = (shoulders[1] - left[1]) / self.scale if left is not None else -1.
        self.backing = clamp((height + 1.) / 1.25)

        right = self.points.get(RIGHT_WRIST)
        if right is None:
            self.pitch = Lane(len(SCALE))
            self.last_melody_motion = -math.inf
            return
        height = (shoulders[1] - right[1]) / self.scale
        self.pitch.update((height + 1.1) / 1.75, now)
        if RIGHT_WRIST in old:
            old_shoulders = midpoint(*(old[i] for i in SHOULDERS))
            rise = ((old[RIGHT_WRIST][1] - old_shoulders[1]) - (right[1] - shoulders[1])) / unit
            if abs(rise) >= .22:
                self.last_melody_motion = now

    def melody(self, now):
        if (self.enabled and self.tracked(now) and self.pitch.index is not None
                and now - self.last_melody_motion <= .25):
            return SCALE[self.pitch.index]

    def backing_level(self, now):
        return self.backing if self.enabled and self.tracked(now) and self.backing > .03 else 0.

    def observe(self, pose, now):
        self.drum_hits.clear()
        if not self.enabled or pose is None:
            self.leg_strokes.clear()
            self.pending_downstroke = None
            return
        points = {i: (point[0] * pose.aspect, point[1])
                  for i, point in enumerate(pose.points) if point is not None}
        world = {i: point for i, point in enumerate(pose.world_points) if point is not None}
        if not all(i in points for i in SHOULDERS + HIPS) or not any(i in points for i in ANKLES):
            self.leg_strokes.clear()
            self.pending_downstroke = None
            return
        shoulders = midpoint(*(points[i] for i in SHOULDERS))
        hips = midpoint(*(points[i] for i in HIPS))
        scale = distance(shoulders, hips)
        if scale < .055:
            return
        previous = self.last_pose
        dt = now - previous if previous is not None else 0.
        if previous is not None and dt <= 0:
            return
        if previous is None or dt > POSE_TIMEOUT or not .7 < scale / self.scale < 1.4:
            self.reset_gestures()
            self.points, self.scale, self.last_pose = points, scale, now
            return

        old = self.points
        alpha = 1. - math.exp(-dt / .065)
        self.points = {i: tuple(a + alpha * (b - a) for a, b in zip(old[i], point))
                       if i in old else point for i, point in points.items()}
        points = self.points
        self.scale += alpha * (scale - self.scale)
        self.last_pose = now
        unit = self.scale * dt
        hips = midpoint(*(points[i] for i in HIPS))
        shoulders = midpoint(*(points[i] for i in SHOULDERS))

        self.track_hands(old, shoulders, unit, now)
        if self.turn.update(world, now):
            self.advance_style(now)

        self.track_feet(old, points, hips, unit, now)

    def track_feet(self, old, points, hips, unit, now):
        old_hips = midpoint(*(old[i] for i in HIPS))
        if self.pending_downstroke is not None:
            foot, strike_time = self.pending_downstroke
            if foot not in points or now - strike_time > DOUBLE_STEP_WINDOW:
                self.pending_downstroke = None
        for i, drums in LEG_DRUMS.items():
            if i not in points or i not in old:
                self.leg_strokes.pop(i, None)
                continue
            position = (points[i][1] - hips[1]) / self.scale
            if i not in self.leg_strokes:
                self.leg_strokes[i] = LegStroke(position)
                continue
            ankle_speed = (points[i][1] - old[i][1]) / unit
            speed = ankle_speed - (hips[1] - old_hips[1]) / unit
            direction = self.leg_strokes[i].update(position, speed, ankle_speed)
            if not direction:
                continue
            down = direction > 0
            note, _ = drums[down]
            strength = clamp((min(abs(speed), abs(ankle_speed)) - .35) / 2.2)
            self.drum_hits.append((note, round(62 + 52 * strength)))
            self.accents[i] = (down, now + .26)
            if down:
                if self.pending_downstroke is not None and self.pending_downstroke[0] != i:
                    self.drum_hits.append((CYMBAL_NOTE, 65))
                    self.cymbal_until = now + .35
                    self.pending_downstroke = None
                else:
                    self.pending_downstroke = (i, now)

    def foot_accents(self, now):
        return {foot: down for foot, (down, until) in self.accents.items() if now < until}

    def bass_notes(self, now):
        if not self.enabled or not self.tracked(now):
            return set()
        return {LEG_BASS[foot][0] for foot, down in self.foot_accents(now).items() if down}

    def tick(self, now):
        level = self.backing_level(now)
        melody = self.melody(now)
        notes = [melody] if level and melody is not None else []
        volume = max(-60., -12. + 20. * math.log10(level)) if level else -60.
        return dict(notes=notes, playing=bool(level), volume=volume, volume_active=True,
                    guidance=4. if notes else 0., guidance_active=True, style_step=self.style_step)


def demo_pose(t):
    """Simulate left-hand backing level, right-hand melody, steps, and a turn."""
    phase = max(0., t - .8)
    if phase >= 6.7:
        return None
    sway = .058 * math.sin(phase * 2.)
    lean = .065 * math.sin(phase * 2.1)
    waist = (.5 + sway, .56 + .013 * math.sin(phase * 5.))
    shoulders = (waist[0] + lean, waist[1] - .235)
    points = [None] * 33
    world = [None] * 33
    points[0] = (shoulders[0], .16)
    yaw = math.radians(55.) * clamp((phase - 1.5) / .25) * clamp((2.35 - phase) / .25)
    for side, sign in enumerate((-1, 1)):
        pump = math.sin(phase * 3.7 + side * 1.1) if phase else 0.
        lift = max(0., math.sin(phase * 5.0 + side * math.pi)) * .10 if phase else 0.
        if phase >= 5.45:
            lift = .11 * math.sin(math.pi * clamp((phase - 5.55) / .8))
        points[11 + side] = (shoulders[0] + sign * .08 * math.cos(yaw), shoulders[1])
        points[13 + side] = (shoulders[0] + sign * (.14 + .03 * pump), .43 - .08 * pump)
        hands_y = .58 - .40 * max(0., pump) if side == 0 else .46 - .26 * pump
        points[15 + side] = (shoulders[0] + sign * (.19 + .06 * pump), hands_y)
        points[23 + side] = (waist[0] + sign * .055 * math.cos(yaw), waist[1])
        points[25 + side] = (waist[0] + sign * .073, .72 - lift * .7)
        points[27 + side] = (waist[0] + sign * .09, .91 - lift)
        points[29 + side] = (waist[0] + sign * .09, .93 - lift)
        points[31 + side] = (waist[0] + sign * .105, .94 - lift)
        for base, width, height in ((11, .16, -.45), (23, .12, 0.)):
            world[base + side] = (-sign * width * math.cos(yaw), height, -sign * width * math.sin(yaw))
    return Pose(tuple(points), 4. / 3., tuple(world))
