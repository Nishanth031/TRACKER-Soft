"""Face detection with YuNet through OpenCV's ``FaceDetectorYN``.

The model is handed over as verified bytes, never as a path, so the bytes that
were hashed are the bytes that run.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

import cv2
import numpy as np
import numpy.typing as npt

from focus_tracker.vision.camera import Frame

_ROW_WIDTH = 15


@dataclass(frozen=True, slots=True)
class FaceDetection:
    """One face in pixel coordinates of the frame it was found in.

    ``eyes`` are ordered image-left then image-right, which is the order YuNet reports
    (the subject's right eye first). The roll angle of a crop is taken from them.
    """

    x: float
    y: float
    w: float
    h: float
    eyes: tuple[tuple[float, float], tuple[float, float]]
    score: float


class FaceDetector(Protocol):
    def detect(self, frame: Frame) -> FaceDetection | None:
        """The most confident face, or None."""
        ...


class YuNetDetector:
    """YuNet 2023mar; keeps only the best face because the product tracks one student."""

    def __init__(self, backend: Any) -> None:
        self._backend = backend
        self._size: tuple[int, int] | None = None

    @classmethod
    def from_bytes(
        cls,
        model: bytes,
        score_threshold: float = 0.7,
        nms_threshold: float = 0.3,
        top_k: int = 5,
    ) -> YuNetDetector:
        backend = cv2.FaceDetectorYN.create(
            "onnx",
            np.frombuffer(model, dtype=np.uint8),
            np.empty(0, dtype=np.uint8),
            (320, 320),
            score_threshold,
            nms_threshold,
            top_k,
        )
        return cls(backend)

    def detect(self, frame: Frame) -> FaceDetection | None:
        h, w = frame.shape[:2]
        if self._size != (w, h):
            self._backend.setInputSize((w, h))
            self._size = (w, h)
        _, rows = self._backend.detect(frame)
        if rows is None or len(rows) == 0:
            return None
        return best_detection(np.asarray(rows, dtype=np.float64))


def best_detection(rows: npt.NDArray[np.float64]) -> FaceDetection | None:
    """Pick the highest-scoring valid row of a YuNet result matrix (N x 15)."""
    if rows.ndim != 2 or rows.shape[1] != _ROW_WIDTH:
        raise ValueError("unexpected YuNet output shape")
    finite = np.isfinite(rows).all(axis=1) & (rows[:, 2] > 0) & (rows[:, 3] > 0)
    if not finite.any():
        return None
    valid = rows[finite]
    row = valid[int(np.argmax(valid[:, 14]))]
    return FaceDetection(
        x=float(row[0]),
        y=float(row[1]),
        w=float(row[2]),
        h=float(row[3]),
        eyes=((float(row[4]), float(row[5])), (float(row[6]), float(row[7]))),
        score=float(min(max(row[14], 0.0), 1.0)),
    )
