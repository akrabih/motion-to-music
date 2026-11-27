"""Map coordinated full-body phrases to Magenta and locally voiced harmony."""
from collections import deque
from dataclasses import dataclass
import math

from motion_music.camera.instrument import CHORDS
from motion_music.camera.practice import PracticeGuide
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
GESTURE_WINDOW = .85
GESTURE_COOLDOWN = .55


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


@dataclass(frozen=True)
class BodyShape:
    stance: float
    reach: tuple
    hands: tuple
    hip_height: float

    def action_from(self, start):
        step = self.stance - start.stance
        reach = tuple(current - old for current, old in zip(self.reach, start.reach))
        if step >= .29 and min(reach) >= .30 and min(self.reach) >= .36:
            return 'open'
        if step <= -.29 and max(reach) <= -.30 and max(self.reach) <= .25:
            return 'gather'
        rise = self.hip_height - start.hip_height
        hands = tuple(current - old for current, old in zip(self.hands, start.hands))
        if abs(step) <= .17 and rise >= .15 and min(hands) >= .58 and min(self.hands) >= -.16:
            return 'sweep'
        return None


class BodyInstrument:
    def __init__(self, practice=False):
        self.enabled = True
        self.style_step = 0
        self.last_style_gesture = -math.inf
        self.backing_on = False
        self.practice = PracticeGuide() if practice else None
        self.chord_index = -1
        self.reset_gestures()

    def reset_gestures(self):
        self.points = {}
        self.last_pose = None
        self.scale = None
        self.turn = BodyTurn()
        self.shapes = deque()
        self.gesture_at = -math.inf
        self.chord_until = -math.inf

    def set_enabled(self, enabled):
        if enabled != self.enabled:
            self.enabled = enabled
            self.backing_on = False
            if self.practice is not None:
                self.practice.reset()
            self.reset_gestures()

    def tracked(self, now):
        return self.last_pose is not None and now - self.last_pose <= POSE_TIMEOUT

    def advance_style(self, now):
        if not self.enabled or now - self.last_style_gesture < STYLE_COOLDOWN:
            return
        if self.practice is not None and self.practice.current.action != 'twist':
            return
        self.style_step += 1
        self.last_style_gesture = now
        if self.practice is not None:
            self.practice.advance(now)

    def observe(self, pose, now):
        if not self.enabled or pose is None:
            self.shapes.clear()
            return
        points = {i: (point[0] * pose.aspect, point[1])
                  for i, point in enumerate(pose.points) if point is not None}
        world = {i: point for i, point in enumerate(pose.world_points) if point is not None}
        if not all(i in points for i in SHOULDERS + HIPS + ANKLES):
            self.shapes.clear()
            return
        shoulders = midpoint(*(points[i] for i in SHOULDERS))
        hips = midpoint(*(points[i] for i in HIPS))
        scale = distance(shoulders, hips)
        if scale < .055:
            self.shapes.clear()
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
        alpha = 1. - math.exp(-dt / .055)
        self.points = {i: tuple(a + alpha * (b - a) for a, b in zip(old[i], point))
                       if i in old else point for i, point in points.items()}
        self.scale += alpha * (scale - self.scale)
        self.last_pose = now
        if self.turn.update(world, now):
            self.advance_style(now)
        self.track_phrase(world, now)

    def track_phrase(self, world, now):
        points = self.points
        left, right = (points[i] for i in SHOULDERS)
        if (not all(i in points for i in WRISTS) or abs(left[0] - right[0]) < .26 * self.scale
                or all(i in world for i in SHOULDERS)
                and abs(torso_yaw(world, SHOULDERS)) >= 33.):
            self.shapes.clear()
            return

        side = math.copysign(1., left[0] - right[0])
        reach = tuple(sign * side * (points[wrist][0] - points[shoulder][0]) / self.scale
                      for sign, wrist, shoulder in zip((1, -1), WRISTS, SHOULDERS))
        hands = tuple((points[shoulder][1] - points[wrist][1]) / self.scale
                      for wrist, shoulder in zip(WRISTS, SHOULDERS))
        stance = abs(points[ANKLES[0]][0] - points[ANKLES[1]][0]) / self.scale
        hip_height = (midpoint(*(points[i] for i in ANKLES))[1]
                      - midpoint(*(points[i] for i in HIPS))[1]) / self.scale
        shape = BodyShape(stance, reach, hands, hip_height)

        while self.shapes and now - self.shapes[0][0] > GESTURE_WINDOW:
            self.shapes.popleft()
        if now - self.gesture_at >= GESTURE_COOLDOWN:
            for _, start in self.shapes:
                action = shape.action_from(start)
                if self.practice is not None and self.practice.current.action != action:
                    continue
                if action == 'open' and not self.backing_on:
                    self.backing_on = True
                elif action == 'gather' and self.backing_on:
                    self.backing_on = False
                elif action == 'sweep':
                    self.chord_index = (self.chord_index + 1) % len(CHORDS)
                    self.chord_until = now + .70
                else:
                    continue
                if self.practice is not None:
                    self.practice.advance(now)
                self.gesture_at = now
                self.shapes.clear()
                break
        self.shapes.append((now, shape))

    def local_notes(self, now):
        if self.enabled and self.chord_index >= 0 and now < self.chord_until:
            return CHORDS[self.chord_index][1]
        return ()

    def tick(self, now):
        playing = self.enabled and self.backing_on
        notes = list(CHORDS[self.chord_index][1]) if playing and self.chord_index >= 0 else []
        return dict(notes=notes, playing=playing, volume=-14. if playing else -60.,
                    volume_active=True, guidance=4. if notes else 0., guidance_active=True,
                    style_step=self.style_step)


def demo_pose(t):
    """Simulate opening, two rise-and-sweeps, a twist, and gathering in."""
    phase = max(0., t - .7)
    if phase >= 7.7:
        return None

    opening = clamp((phase - .55) / .55) * clamp((7.05 - phase) / .55)
    first_dip = clamp((phase - 1.6) / .33) * clamp((2.47 - phase) / .50)
    second_dip = clamp((phase - 4.65) / .33) * clamp((5.52 - phase) / .50)
    first_sweep = clamp((phase - 1.97) / .50) * clamp((3.14 - phase) / .31)
    second_sweep = clamp((phase - 5.02) / .50) * clamp((6.17 - phase) / .31)
    dip = first_dip + second_dip
    sweep = first_sweep + second_sweep
    yaw = math.radians(56) * clamp((phase - 3.38) / .28) * clamp((4.25 - phase) / .28)

    hips = .56 + .063 * dip
    shoulders = hips - .235
    points = [None] * 33
    world = [None] * 33
    center = .5 - .035 * opening
    points[0] = (center, shoulders - .13)
    for side, sign in enumerate((-1, 1)):
        shoulder_x = center + sign * .080 * math.cos(yaw)
        points[11 + side] = (shoulder_x, shoulders)
        points[13 + side] = (shoulder_x + sign * (.025 + .069 * opening),
                             shoulders + .085 - .045 * sweep)
        points[15 + side] = (shoulder_x + sign * (.023 + .15 * opening),
                             shoulders + .225 - .055 * opening - .25 * sweep)
        points[23 + side] = (center + sign * .060 * math.cos(yaw), hips)
        reach = .17 * opening if side == 0 else 0.
        foot_x = .5 + sign * (.052 + reach)
        foot_y = .90 - (.035 * math.sin(math.pi * opening) if side == 0 else 0.)
        points[25 + side] = ((foot_x + points[23 + side][0]) * .5 + sign * .028 * dip,
                             .735 + .028 * dip)
        points[27 + side] = (foot_x, foot_y)
        points[29 + side] = (foot_x, foot_y + .02)
        points[31 + side] = (foot_x + sign * .015, foot_y + .03)
        for base, width, height in ((11, .16, -.45), (23, .12, 0.)):
            world[base + side] = (-sign * width * math.cos(yaw), height, -sign * width * math.sin(yaw))
    return Pose(tuple(points), 4. / 3., tuple(world))
