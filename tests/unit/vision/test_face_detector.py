"""YuNet wrapper: result parsing with a fake backend, and real model checks when present."""

from __future__ import annotations

import os

import numpy as np
import pytest

from focus_tracker.vision.camera import read_image
from focus_tracker.vision.face_detector import YuNetDetector, best_detection

MODELS_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "..", "models")
FIXTURE = os.path.join(os.path.dirname(__file__), "..", "..", "fixtures", "face", "face_frame.png")


def row(score: float, x: float = 10.0, w: float = 50.0) -> list[float]:
    return [x, 20.0, w, 60.0, 20.0, 40.0, 50.0, 40.0, 35.0, 55.0, 25.0, 70.0, 45.0, 70.0, score]


class FakeBackend:
    def __init__(self, rows: np.ndarray | None) -> None:
        self.rows = rows
        self.sizes: list[tuple[int, int]] = []

    def setInputSize(self, size: tuple[int, int]) -> None:  # noqa: N802 - OpenCV's name
        self.sizes.append(size)

    def detect(self, _frame: np.ndarray) -> tuple[int, np.ndarray | None]:
        return 1, self.rows


def test_best_detection_picks_the_highest_score() -> None:
    rows = np.array([row(0.8, x=1), row(0.95, x=2), row(0.9, x=3)])
    det = best_detection(rows)
    assert det is not None and det.x == 2.0 and det.score == 0.95
    assert det.eyes == ((20.0, 40.0), (50.0, 40.0))


def test_best_detection_skips_non_finite_and_empty_boxes() -> None:
    bad = row(0.99)
    bad[0] = float("nan")
    flat = row(0.98, w=0.0)
    assert best_detection(np.array([bad, flat])) is None
    good = best_detection(np.array([bad, row(0.7)]))
    assert good is not None and good.score == 0.7


def test_best_detection_rejects_unexpected_shapes() -> None:
    with pytest.raises(ValueError):
        best_detection(np.zeros((2, 14)))


def test_detector_sets_input_size_only_when_the_frame_size_changes() -> None:
    backend = FakeBackend(np.array([row(0.9)]))
    det = YuNetDetector(backend)
    a = np.zeros((36, 64, 3), dtype=np.uint8)
    det.detect(a)
    det.detect(a)
    det.detect(np.zeros((40, 64, 3), dtype=np.uint8))
    assert backend.sizes == [(64, 36), (64, 40)]


def test_detector_returns_none_without_faces() -> None:
    frame = np.zeros((36, 64, 3), dtype=np.uint8)
    assert YuNetDetector(FakeBackend(None)).detect(frame) is None
    assert YuNetDetector(FakeBackend(np.zeros((0, 15)))).detect(frame) is None


def _model_path() -> str | None:
    path = os.path.join(MODELS_DIR, "yunet_2023mar.onnx")
    return path if os.path.exists(path) else None


needs_model = pytest.mark.skipif(_model_path() is None, reason="models/yunet_2023mar.onnx absent")


@needs_model
def test_a_real_buffer_creates_the_detector_and_a_blank_frame_has_no_face() -> None:
    path = _model_path()
    assert path is not None
    with open(path, "rb") as fh:
        detector = YuNetDetector.from_bytes(fh.read())
    assert detector.detect(np.zeros((360, 640, 3), dtype=np.uint8)) is None


@needs_model
@pytest.mark.skipif(not os.path.exists(FIXTURE), reason="face fixture absent")
def test_yunet_finds_a_face_in_the_fixture_frame() -> None:
    path = _model_path()
    assert path is not None
    with open(path, "rb") as fh:
        detector = YuNetDetector.from_bytes(fh.read())
    det = detector.detect(read_image(FIXTURE))
    assert det is not None and det.w >= 60
