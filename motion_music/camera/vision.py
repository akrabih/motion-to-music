"""Process the latest webcam frame on-device with MediaPipe Tasks."""
from dataclasses import dataclass
import math
import threading
import time

from motion_music.camera.instrument import Hand
from motion_music.camera.body import Pose

CONNECTIONS = ((0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8),
               (5, 9), (9, 10), (10, 11), (11, 12), (9, 13), (13, 14), (14, 15),
               (15, 16), (13, 17), (17, 18), (18, 19), (19, 20), (17, 0))


def hand_from_points(points, aspect):
    if len(points) != 21 or not all(math.isfinite(v) for point in points for v in point):
        return None
    # Distances use the same scale along each axis even on wide cameras.
    def distance(a, b):
        return math.hypot((points[a][0] - points[b][0]) * aspect, points[a][1] - points[b][1])

    palm = max(distance(0, 9), distance(5, 17))
    if palm < .035:
        return None
    center = (0, 5, 9, 13, 17)
    return Hand(sum(points[i][0] for i in center) / len(center),
                sum(points[i][1] for i in center) / len(center),
                distance(4, 8) / palm, tuple(points))


class HandTracker:
    def __init__(self, model):
        import mediapipe as mp

        self.mp = mp
        vision = mp.tasks.vision
        self.tracker = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
            base_options=mp.tasks.BaseOptions(model_asset_path=str(model)),
            running_mode=vision.RunningMode.VIDEO, num_hands=2,
            min_hand_detection_confidence=.55, min_hand_presence_confidence=.55,
            min_tracking_confidence=.55))
        self.timestamp = -1

    def observe(self, rgb, now):
        self.timestamp = max(self.timestamp + 1, int(now * 1000))
        image = self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=rgb)
        result = self.tracker.detect_for_video(image, self.timestamp)
        best = {}
        aspect = rgb.shape[1] / rgb.shape[0]
        for categories, landmarks in zip(result.handedness, result.hand_landmarks):
            if not categories:
                continue
            label = categories[0]
            if label.category_name not in ('Left', 'Right') or label.score < .65:
                continue
            # Inference gets the unmirrored frame. Mirror only the display.
            sample = hand_from_points(tuple((1. - p.x, p.y) for p in landmarks), aspect)
            if sample is not None and (label.category_name not in best or label.score > best[label.category_name][0]):
                best[label.category_name] = (label.score, sample)
        return {side: sample for side, (_, sample) in best.items()}

    def close(self):
        self.tracker.close()


class BodyTracker:
    def __init__(self, model):
        import mediapipe as mp

        self.mp = mp
        vision = mp.tasks.vision
        self.tracker = vision.PoseLandmarker.create_from_options(vision.PoseLandmarkerOptions(
            base_options=mp.tasks.BaseOptions(model_asset_path=str(model)),
            running_mode=vision.RunningMode.VIDEO, num_poses=1))
        self.timestamp = -1

    def observe(self, rgb, now):
        self.timestamp = max(self.timestamp + 1, int(now * 1000))
        image = self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=rgb)
        result = self.tracker.detect_for_video(image, self.timestamp)
        if not result.pose_landmarks or len(result.pose_landmarks[0]) != 33:
            return None
        # Mirror the preview coordinates, but discard cropped or occluded joints.
        points = tuple((1. - p.x, p.y) if p.visibility is not None and p.visibility >= .55
                       and 0. <= p.x <= 1. and 0. <= p.y <= 1. else None
                       for p in result.pose_landmarks[0])
        world = ()
        if result.pose_world_landmarks:
            world = tuple((p.x, p.y, p.z) if p.visibility is not None and p.visibility >= .50
                          and all(math.isfinite(value) for value in (p.x, p.y, p.z)) else None
                          for p in result.pose_world_landmarks[0])
        return Pose(points, rgb.shape[1] / rgb.shape[0], world)

    def close(self):
        self.tracker.close()


@dataclass(frozen=True)
class Frame:
    timestamp: float
    rgb: object
    observations: object


class Webcam:
    def __init__(self, index, model, tracker_factory=HandTracker):
        self.index, self.model = index, model
        self.tracker_factory = tracker_factory
        self.latest = None
        self.status = 'Opening camera…'
        self.error = None
        self.stop = threading.Event()
        self.worker = threading.Thread(target=self._run, daemon=True)
        self.worker.start()

    def _run(self):
        camera = tracker = None
        try:
            import cv2

            camera = cv2.VideoCapture()
            if not camera.open(self.index, cv2.CAP_AVFOUNDATION):
                raise RuntimeError(f'Camera {self.index} could not open. Check macOS Camera access or try --camera-index 1.')
            camera.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            tracker = self.tracker_factory(self.model)
            failed_since = None
            while not self.stop.is_set():
                ok, bgr = camera.read()
                now = time.monotonic()
                if not ok:
                    self.status = 'Waiting for camera frames…'
                    if failed_since is None:
                        failed_since = now
                    if now - failed_since > 3.:
                        raise RuntimeError('The camera stopped sending frames. Reconnect it and restart.')
                    self.stop.wait(.05)
                    continue
                failed_since = None
                if bgr.shape[1] > 640:
                    bgr = cv2.resize(bgr, (640, round(bgr.shape[0] * 640 / bgr.shape[1])),
                                     interpolation=cv2.INTER_AREA)
                rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                observations = tracker.observe(rgb, now)
                self.latest = Frame(now, cv2.flip(rgb, 1), observations)
                self.status = 'Camera live'
        except Exception as error:
            self.error = str(error)
        finally:
            if tracker is not None:
                tracker.close()
            if camera is not None:
                camera.release()

    def close(self):
        self.stop.set()
        self.worker.join(timeout=2.)
