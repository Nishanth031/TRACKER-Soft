"""Crop geometry, tracking and the ONNX landmark wrapper."""

from __future__ import annotations

import math

import numpy as np
import pytest

from focus_tracker.vision.face_detector import FaceDetection
from focus_tracker.vision.landmarks import (
    CROP_SIZE,
    FaceTracker,
    OnnxLandmarkModel,
    Roi,
    box_iou,
    crop_matrix,
    extract_crop,
    points_are_sane,
    roi_from_detection,
    roi_from_points,
    to_frame_points,
)


def detection(
    x: float = 100.0, y: float = 60.0, w: float = 80.0, tilt: float = 0.0
) -> FaceDetection:
    cx, cy = x + w / 2, y + w / 2
    dx, dy = 20 * math.cos(tilt), 20 * math.sin(tilt)
    return FaceDetection(x, y, w, w, ((cx - dx, cy - dy), (cx + dx, cy + dy)), 0.9)


def test_level_eyes_give_zero_angle_and_a_larger_square() -> None:
    roi = roi_from_detection(detection())
    assert roi.angle == pytest.approx(0.0)
    assert roi.size > 80.0 and (roi.cx, roi.cy) == (140.0, 100.0)


def test_crop_matrix_levels_a_tilted_eye_line() -> None:
    det = detection(tilt=math.radians(20))
    m = crop_matrix(roi_from_detection(det))
    (rx, ry), (lx, ly) = (m[:, :2] @ np.array(e) + m[:, 2] for e in det.eyes)
    assert ry == pytest.approx(ly, abs=1e-6)
    assert lx > rx


def test_crop_centres_the_roi_and_round_trips_points() -> None:
    roi = Roi(cx=150.0, cy=90.0, size=120.0, angle=math.radians(10))
    frame = np.zeros((200, 300, 3), dtype=np.uint8)
    crop, inverse = extract_crop(frame, roi)
    assert crop.shape == (CROP_SIZE, CROP_SIZE, 3)
    centre = to_frame_points(np.array([[128.0, 128.0, 0.0]], dtype=np.float32), inverse)
    assert centre[0] == pytest.approx([150.0, 90.0], abs=1e-4)
    forward = crop_matrix(roi)
    back = to_frame_points(np.array([[10.0, 200.0, 3.0]], dtype=np.float32), inverse)
    again = forward[:, :2] @ back[0] + forward[:, 2]
    assert again == pytest.approx([10.0, 200.0], abs=1e-3)


def test_roi_from_points_uses_bbox_and_eye_corners() -> None:
    pts = np.zeros((478, 2))
    pts[:, 0] = np.linspace(40, 120, 478)
    pts[:, 1] = np.linspace(20, 100, 478)
    pts[33] = (60.0, 50.0)
    pts[263] = (100.0, 50.0)
    roi = roi_from_points(pts)
    assert roi is not None
    assert roi.angle == pytest.approx(0.0)
    assert (roi.cx, roi.cy) == (80.0, 60.0)


def test_roi_from_degenerate_points_is_none() -> None:
    assert roi_from_points(np.zeros((478, 2))) is None


def test_points_are_sane_rejects_nan_inf_and_huge_values() -> None:
    assert points_are_sane(np.ones((3, 2)))
    for bad in (np.nan, np.inf, 1e9):
        assert not points_are_sane(np.array([[bad, 0.0]]))


def test_box_iou_basics() -> None:
    assert box_iou((0, 0, 10, 10), (0, 0, 10, 10)) == 1.0
    assert box_iou((0, 0, 10, 10), (20, 20, 5, 5)) == 0.0
    assert box_iou((0, 0, 0, 0), (0, 0, 0, 0)) == 0.0
    assert box_iou((0, 0, 10, 10), (5, 0, 10, 10)) == pytest.approx(1 / 3)


def test_tracker_asks_for_detection_until_it_has_a_face_then_every_n_frames() -> None:
    tracker = FaceTracker(redetect_every=3)
    assert tracker.needs_detection()
    tracker.on_detection(detection())
    assert tracker.roi is not None and not tracker.needs_detection()
    pts = np.column_stack([np.linspace(40, 120, 478), np.linspace(20, 100, 478)])
    for _ in range(3):
        assert not tracker.needs_detection()
        tracker.on_landmarks(pts)
    assert tracker.needs_detection()


def test_tracker_keeps_its_region_when_the_detection_agrees_and_replaces_when_not() -> None:
    tracker = FaceTracker()
    tracker.on_detection(detection())
    first = tracker.roi
    tracker.on_detection(detection(x=102.0))
    assert tracker.roi is first
    tracker.on_detection(detection(x=400.0))
    assert tracker.roi is not first and tracker.roi is not None and tracker.roi.cx > 400


def test_tracker_lose_and_empty_detection() -> None:
    tracker = FaceTracker()
    tracker.on_detection(None)
    assert tracker.roi is None
    tracker.on_detection(detection())
    tracker.lose()
    assert tracker.roi is None and tracker.needs_detection()


def test_tracker_drops_region_for_degenerate_landmarks() -> None:
    tracker = FaceTracker()
    tracker.on_detection(detection())
    tracker.on_landmarks(np.zeros((478, 2)))
    assert tracker.roi is None


def test_tracker_rejects_bad_interval() -> None:
    with pytest.raises(ValueError):
        FaceTracker(redetect_every=0)


class _Input:
    def __init__(self, shape: list[int]) -> None:
        self.name = "input"
        self.shape = shape


class StubLandmarkSession:
    def __init__(self, outputs: list[np.ndarray], shape: list[int] | None = None) -> None:
        self._outputs = outputs
        self._shape = shape or [1, 256, 256, 3]
        self.blob: np.ndarray | None = None

    def get_inputs(self) -> list[_Input]:
        return [_Input(self._shape)]

    def run(self, _names: object, feed: dict[str, np.ndarray]) -> list[np.ndarray]:
        self.blob = feed["input"]
        return self._outputs


def test_wrapper_finds_outputs_by_size_and_applies_a_sigmoid() -> None:
    mesh = np.arange(1434, dtype=np.float32).reshape(1, 1, 1, 1434)
    session = StubLandmarkSession([np.zeros((1, 1)), mesh, np.full((1, 1, 1, 1), 0.0)])
    out = OnnxLandmarkModel(session).infer(np.full((256, 256, 3), 255, dtype=np.uint8))
    assert out.points.shape == (478, 3) and out.points[1, 0] == 3.0
    assert out.presence == pytest.approx(0.5)
    assert session.blob is not None and session.blob.shape == (1, 256, 256, 3)
    assert session.blob.max() == pytest.approx(1.0)


def test_wrapper_supports_channels_first_models() -> None:
    session = StubLandmarkSession(
        [np.zeros((1, 1434), dtype=np.float32), np.array([[20.0]])], shape=[1, 3, 256, 256]
    )
    out = OnnxLandmarkModel(session).infer(np.zeros((256, 256, 3), dtype=np.uint8))
    assert session.blob is not None and session.blob.shape == (1, 3, 256, 256)
    assert out.presence > 0.99


def test_wrapper_treats_a_non_finite_logit_as_no_face() -> None:
    session = StubLandmarkSession([np.zeros(1434, dtype=np.float32), np.array([np.nan])])
    out = OnnxLandmarkModel(session).infer(np.zeros((256, 256, 3), dtype=np.uint8))
    assert out.presence == 0.0


def test_wrapper_rejects_an_unexpected_output_layout() -> None:
    session = StubLandmarkSession([np.zeros(10, dtype=np.float32)])
    with pytest.raises(ValueError):
        OnnxLandmarkModel(session).infer(np.zeros((256, 256, 3), dtype=np.uint8))
