"""One frame in, one ``SignalFrame`` out.

Order per frame: locate the face (tracked region, detector only when needed),
run the landmark model, derive pose, eye openness and iris offset, and run the
phone detector every ``phone_every`` frames. Frames never leave this module:
the result holds numbers only.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from functools import partial
from typing import Final

import numpy as np

from focus_tracker.core.signals import PhoneBox, SignalFrame, StageTiming
from focus_tracker.core.tiers import PhoneModel, TierProfile
from focus_tracker.vision.camera import Frame
from focus_tracker.vision.eye import eye_aspect_ratio, iris_offset
from focus_tracker.vision.face_detector import FaceDetector
from focus_tracker.vision.head_pose import POSE_LANDMARKS, HeadPose, HeadPoseEstimator
from focus_tracker.vision.landmarks import (
    FaceTracker,
    LandmarkModel,
    LandmarkOutput,
    Points,
    Roi,
    extract_crop,
    points_are_sane,
    to_frame_points,
)
from focus_tracker.vision.phone import PhoneDetector

PRESENCE_THRESHOLD: Final = 0.5


class Pipeline:
    def __init__(
        self,
        detector: FaceDetector,
        landmarks: LandmarkModel,
        phone: PhoneDetector,
        phone_every: int,
        clock: Callable[[], float],
    ) -> None:
        if phone_every < 1:
            raise ValueError("phone_every must be at least 1")
        self._detector = detector
        self._landmarks = landmarks
        self._phone = phone
        self._phone_every = phone_every
        self._clock = clock
        self._tracker = FaceTracker()
        self._pose = HeadPoseEstimator()
        self._seq = 0
        self._timings: list[StageTiming] = []

    def use_phone(self, phone: PhoneDetector, phone_every: int) -> None:
        """Switch the phone detector and its cadence when the tier changes."""
        if phone_every < 1:
            raise ValueError("phone_every must be at least 1")
        self._phone = phone
        self._phone_every = phone_every

    def process(self, frame: Frame) -> SignalFrame:
        if frame.ndim != 3 or frame.shape[2] != 3 or frame.dtype != np.uint8:
            raise ValueError("expected a BGR uint8 frame")
        t0 = self._clock()
        self._timings = []
        seq = self._seq
        self._seq += 1

        found = self._find_face(frame)
        if found is None:
            self._pose.reset()
            face = _Face(False, 0.0, None, None, None)
        else:
            face = self._measure(found[0], found[1], frame, t0)

        phone_ran = seq % self._phone_every == 0
        phones: tuple[PhoneBox, ...] = ()
        if phone_ran:
            phones = tuple(self._timed("phone", lambda: self._phone.detect(frame)))

        return SignalFrame(
            seq=seq,
            t_mono=t0,
            face_present=face.present,
            face_confidence=face.confidence,
            yaw_deg=face.pose.yaw_deg if face.pose else None,
            pitch_deg=face.pose.pitch_deg if face.pose else None,
            roll_deg=face.pose.roll_deg if face.pose else None,
            ear=face.ear,
            iris_offset=face.iris,
            phone_ran=phone_ran,
            phones=phones,
            timings=tuple(self._timings),
        )

    def _timed[T](self, stage: str, fn: Callable[[], T]) -> T:
        start = self._clock()
        result = fn()
        self._timings.append(StageTiming(stage, max(0.0, (self._clock() - start) * 1000.0)))
        return result

    def _find_face(self, frame: Frame) -> tuple[LandmarkOutput, Points] | None:
        """Landmarks for the face, retrying once with a fresh detection if tracking lost it."""
        for attempt in range(2):
            detected = self._tracker.needs_detection()
            if detected:
                self._tracker.on_detection(
                    self._timed("detect", lambda: self._detector.detect(frame))
                )
            roi = self._tracker.roi
            if roi is None:
                return None
            result = self._timed("landmarks", partial(self._landmark_pass, frame, roi))
            if result is not None:
                return result
            self._tracker.lose()
            if detected or attempt == 1:
                return None
        return None

    def _landmark_pass(self, frame: Frame, roi: Roi) -> tuple[LandmarkOutput, Points] | None:
        crop, inverse = extract_crop(frame, roi)
        out = self._landmarks.infer(crop)
        if not out.presence >= PRESENCE_THRESHOLD:
            return None
        pts = to_frame_points(out.points, inverse)
        if not points_are_sane(pts) or not np.isfinite(out.points).all():
            return None
        self._tracker.on_landmarks(pts)
        return out, pts

    def _measure(self, out: LandmarkOutput, pts: Points, frame: Frame, t: float) -> _Face:
        h, w = frame.shape[:2]
        pose = self._timed("pose", lambda: self._pose.estimate(pts[list(POSE_LANDMARKS)], w, h, t))
        full = np.hstack([pts, np.zeros((len(pts), 1))])
        return _Face(
            True,
            float(min(max(out.presence, 0.0), 1.0)),
            pose,
            eye_aspect_ratio(full),
            iris_offset(full),
        )


class _Face:
    __slots__ = ("confidence", "ear", "iris", "pose", "present")

    def __init__(
        self,
        present: bool,
        confidence: float,
        pose: HeadPose | None,
        ear: float | None,
        iris: tuple[float, float] | None,
    ) -> None:
        self.present = present
        self.confidence = confidence
        self.pose = pose
        self.ear = ear
        self.iris = iris


class PhoneModels:
    """Builds each phone model at most once, on first use.

    Why: a tier change must not reload a model from disk, and YOLOX-S (large) is
    never built unless a tier asks for it.
    """

    def __init__(self, models_dir: str, threads: int) -> None:
        self._models_dir = models_dir
        self._threads = threads
        self._built: dict[PhoneModel, PhoneDetector] = {}

    def get(self, model: PhoneModel) -> PhoneDetector:
        if model not in self._built:
            from focus_tracker.vision.models import create_session
            from focus_tracker.vision.phone import YoloxPhoneDetector

            session = create_session(model.value, self._models_dir, self._threads)
            self._built[model] = YoloxPhoneDetector(session)
        return self._built[model]


def build_pipeline(
    models_dir: str,
    threads: int,
    profile: TierProfile | None = None,
    phones: PhoneModels | None = None,
) -> Pipeline:
    """Load the verified models and wire the real detectors.

    Imported lazily so unit tests of the pipeline never import ONNX Runtime. Without
    a profile the pipeline runs YOLOX-Nano every third frame.
    """
    import cv2

    from focus_tracker.vision.face_detector import YuNetDetector
    from focus_tracker.vision.landmarks import OnnxLandmarkModel
    from focus_tracker.vision.models import create_session, load_verified_bytes

    # OpenCV defaults to one thread per logical core (20 on the bench laptop) for
    # YuNet and resizing, and its pool keeps those threads busy; cap it like ORT.
    cv2.setNumThreads(max(1, threads))
    detector = YuNetDetector.from_bytes(load_verified_bytes("yunet_2023mar", models_dir))
    landmarks = OnnxLandmarkModel(create_session("face_landmarks", models_dir, threads))
    models = phones or PhoneModels(models_dir, threads)
    model = profile.phone_model if profile else PhoneModel.NANO
    every = profile.phone_every if profile else 3
    return Pipeline(detector, landmarks, models.get(model), every, time.perf_counter)
