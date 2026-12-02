"""Pipeline behaviour with fake detector, landmark model and phone detector."""

from __future__ import annotations

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.extra import numpy as hnp

from focus_tracker.core.errors import SchemaError
from focus_tracker.core.signals import PhoneBox, SignalFrame
from focus_tracker.vision.eye import LEFT_EYE_EAR, LEFT_IRIS, RIGHT_EYE_EAR, RIGHT_IRIS
from focus_tracker.vision.face_detector import FaceDetection
from focus_tracker.vision.head_pose import MODEL_POINTS, POSE_LANDMARKS
from focus_tracker.vision.landmarks import LandmarkOutput
from focus_tracker.vision.pipeline import Pipeline

FRAME = np.zeros((360, 640, 3), dtype=np.uint8)


class FakeClock:
    def __init__(self) -> None:
        self.t = 100.0

    def __call__(self) -> float:
        self.t += 0.004
        return self.t


class FakeDetector:
    def __init__(self, found: bool = True) -> None:
        self.found = found
        self.calls = 0

    def detect(self, _frame: np.ndarray) -> FaceDetection | None:
        self.calls += 1
        if not self.found:
            return None
        return FaceDetection(260, 100, 120, 140, ((300.0, 150.0), (350.0, 150.0)), 0.95)


def face_points() -> np.ndarray:
    """A plausible upright mesh in 256-crop units, with the pose points projected."""
    pts = np.zeros((478, 3), dtype=np.float32)
    pts[:, 0] = np.linspace(60, 196, 478)
    pts[:, 1] = np.linspace(40, 216, 478)
    scale = 1.4
    for k, idx in enumerate(POSE_LANDMARKS):
        pts[idx, :2] = MODEL_POINTS[k, :2] * scale + (128.0, 128.0)
    for idx, cx in ((RIGHT_EYE_EAR, 100.0), (LEFT_EYE_EAR, 156.0)):
        outer, up1, up2, inner, low2, low1 = idx
        sign = 1.0 if cx > 128 else -1.0
        pts[outer, :2] = (cx + sign * 12, 100)
        pts[inner, :2] = (cx - sign * 12, 100)
        pts[up1, :2] = (cx + sign * 4, 96)
        pts[up2, :2] = (cx - sign * 4, 96)
        pts[low1, :2] = (cx + sign * 4, 104)
        pts[low2, :2] = (cx - sign * 4, 104)
    pts[RIGHT_IRIS[0], :2] = (100, 100)
    pts[LEFT_IRIS[0], :2] = (156, 100)
    return pts


class FakeLandmarks:
    def __init__(self, presence: float = 0.99, points: np.ndarray | None = None) -> None:
        self.presence = presence
        self.points = face_points() if points is None else points
        self.calls = 0

    def infer(self, crop: np.ndarray) -> LandmarkOutput:
        assert crop.shape == (256, 256, 3)
        self.calls += 1
        return LandmarkOutput(self.points, self.presence)


class FakePhone:
    def __init__(self) -> None:
        self.calls = 0

    def detect(self, _frame: np.ndarray) -> list[PhoneBox]:
        self.calls += 1
        return [PhoneBox(0.1, 0.1, 0.2, 0.2, 0.8)]


def make(
    detector: FakeDetector | None = None,
    landmarks: FakeLandmarks | None = None,
    phone: FakePhone | None = None,
    phone_every: int = 3,
) -> Pipeline:
    return Pipeline(
        detector or FakeDetector(),
        landmarks or FakeLandmarks(),
        phone or FakePhone(),
        phone_every,
        FakeClock(),
    )


def test_a_visible_face_yields_pose_ear_and_iris() -> None:
    sig = make().process(FRAME)
    assert sig.face_present and sig.face_confidence > 0.9
    assert sig.yaw_deg is not None and abs(sig.yaw_deg) < 10
    assert sig.ear == pytest.approx(8.0 / 24.0)
    assert sig.iris_offset is not None
    assert {t.stage for t in sig.timings} >= {"detect", "landmarks", "pose"}


def test_no_face_means_absent_with_no_angles() -> None:
    sig = make(detector=FakeDetector(found=False)).process(FRAME)
    assert not sig.face_present and sig.face_confidence == 0.0
    assert sig.yaw_deg is None and sig.ear is None and sig.iris_offset is None


def test_low_presence_is_treated_as_absent() -> None:
    sig = make(landmarks=FakeLandmarks(presence=0.2)).process(FRAME)
    assert not sig.face_present and sig.ear is None


def test_detector_runs_only_until_the_face_is_tracked() -> None:
    detector = FakeDetector()
    pipe = make(detector=detector)
    for _ in range(5):
        pipe.process(FRAME)
    assert detector.calls == 1


def test_a_lost_track_is_redetected_in_the_same_frame() -> None:
    detector, landmarks = FakeDetector(), FakeLandmarks()
    pipe = make(detector=detector, landmarks=landmarks)
    pipe.process(FRAME)
    landmarks.presence = 0.1
    assert not pipe.process(FRAME).face_present
    assert detector.calls == 2
    landmarks.presence = 0.99
    assert pipe.process(FRAME).face_present


def test_phone_runs_every_n_frames_starting_with_the_first() -> None:
    phone = FakePhone()
    pipe = make(phone=phone, phone_every=3)
    ran = [pipe.process(FRAME).phone_ran for _ in range(7)]
    assert ran == [True, False, False, True, False, False, True]
    assert phone.calls == 3


def test_use_phone_switches_detector_and_cadence_from_the_next_frame() -> None:
    first, second = FakePhone(), FakePhone()
    pipe = make(phone=first, phone_every=3)
    pipe.process(FRAME)
    pipe.use_phone(second, 2)
    ran = [pipe.process(FRAME).phone_ran for _ in range(4)]
    assert ran == [False, True, False, True]
    assert (first.calls, second.calls) == (1, 2)


def test_use_phone_rejects_a_zero_cadence() -> None:
    with pytest.raises(ValueError):
        make().use_phone(FakePhone(), 0)


def test_phones_are_reported_only_when_the_detector_ran() -> None:
    pipe = make(phone_every=2)
    first, second = pipe.process(FRAME), pipe.process(FRAME)
    assert len(first.phones) == 1 and second.phones == ()


def test_phones_are_still_found_when_no_face_is_visible() -> None:
    sig = make(detector=FakeDetector(found=False)).process(FRAME)
    assert not sig.face_present and len(sig.phones) == 1


def test_sequence_and_time_increase() -> None:
    pipe = make()
    a, b = pipe.process(FRAME), pipe.process(FRAME)
    assert (a.seq, b.seq) == (0, 1) and b.t_mono > a.t_mono


def test_output_survives_a_round_trip_through_the_ipc_schema() -> None:
    sig = make().process(FRAME)
    assert SignalFrame.from_dict(sig.to_dict()) == sig


def test_bad_frames_and_settings_are_rejected() -> None:
    with pytest.raises(ValueError):
        make(phone_every=0)
    with pytest.raises(ValueError):
        make().process(np.zeros((10, 10), dtype=np.uint8))
    with pytest.raises(ValueError):
        make().process(np.zeros((10, 10, 3), dtype=np.float32))


def test_non_finite_landmarks_are_absent_not_an_error() -> None:
    pts = face_points()
    pts[5, 0] = np.nan
    sig = make(landmarks=FakeLandmarks(points=pts)).process(FRAME)
    assert not sig.face_present


@settings(max_examples=60, deadline=None)
@given(
    hnp.arrays(
        np.float32,
        (478, 3),
        elements=st.floats(width=32, allow_nan=True, allow_infinity=True),
    ),
    st.floats(allow_nan=True, allow_infinity=True),
)
def test_garbage_model_output_always_satisfies_the_signal_schema(
    pts: np.ndarray, presence: float
) -> None:
    pipe = make(landmarks=FakeLandmarks(presence=presence, points=pts))
    try:
        sig = pipe.process(FRAME)
    except SchemaError as exc:  # pragma: no cover - would be a failing property
        pytest.fail(f"pipeline produced an invalid SignalFrame: {exc}")
    assert 0.0 <= sig.face_confidence <= 1.0
    assert sig.ear is None or 0.0 <= sig.ear <= 1.0


@settings(max_examples=40, deadline=None)
@given(
    hnp.arrays(
        np.float32,
        (478, 3),
        elements=st.floats(0, 256, width=32),
    )
)
def test_plausible_but_random_meshes_satisfy_the_schema(pts: np.ndarray) -> None:
    sig = make(landmarks=FakeLandmarks(points=pts)).process(FRAME)
    for angle in (sig.yaw_deg, sig.pitch_deg, sig.roll_deg):
        assert angle is None or -180.0 <= angle <= 180.0
    if sig.iris_offset is not None:
        assert all(-1.0 <= v <= 1.0 for v in sig.iris_offset)
