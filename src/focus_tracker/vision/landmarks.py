"""478-point face landmarks: crop geometry, the model wrapper and box tracking.

The landmark network needs an upright face, so the crop is rotated until the eye
line is level. The rotation comes from YuNet's eye points on a detection frame
and from the mesh's own eye corners on tracked frames, which lets the detector
run only now and then.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Final, Protocol

import cv2
import numpy as np
import numpy.typing as npt

from focus_tracker.vision.camera import Frame
from focus_tracker.vision.face_detector import FaceDetection

CROP_SIZE: Final = 256
NUM_LANDMARKS: Final = 478
ROI_SCALE: Final = 1.5
RIGHT_EYE_OUTER: Final = 33
LEFT_EYE_OUTER: Final = 263
_COORD_LIMIT: Final = 1e6

type Points = npt.NDArray[np.float64]


@dataclass(frozen=True, slots=True)
class LandmarkOutput:
    """Raw model result in 256-crop units; ``presence`` is a probability in 0..1."""

    points: npt.NDArray[np.float32]
    presence: float


class LandmarkModel(Protocol):
    def infer(self, crop: Frame) -> LandmarkOutput:
        """Run on an upright 256x256 BGR crop."""
        ...


@dataclass(frozen=True, slots=True)
class Roi:
    """A square, possibly rotated region of the frame, in pixels and radians."""

    cx: float
    cy: float
    size: float
    angle: float

    def box(self) -> tuple[float, float, float, float]:
        half = self.size / 2.0
        return (self.cx - half, self.cy - half, self.size, self.size)


def roi_from_detection(det: FaceDetection) -> Roi:
    """Region around a YuNet box, rotated to level the detected eyes."""
    (rx, ry), (lx, ly) = det.eyes
    return Roi(
        cx=det.x + det.w / 2.0,
        cy=det.y + det.h / 2.0,
        size=max(det.w, det.h) * ROI_SCALE,
        angle=math.atan2(ly - ry, lx - rx),
    )


def roi_from_points(points: Points) -> Roi | None:
    """Region around mesh points in frame pixels; None if they are degenerate."""
    xs, ys = points[:, 0], points[:, 1]
    w, h = float(xs.max() - xs.min()), float(ys.max() - ys.min())
    size = max(w, h) * ROI_SCALE
    if not size > 1.0:
        return None
    right, left = points[RIGHT_EYE_OUTER], points[LEFT_EYE_OUTER]
    return Roi(
        cx=float(xs.min() + xs.max()) / 2.0,
        cy=float(ys.min() + ys.max()) / 2.0,
        size=size,
        angle=math.atan2(float(left[1] - right[1]), float(left[0] - right[0])),
    )


def crop_matrix(roi: Roi) -> npt.NDArray[np.float64]:
    """Affine map (2x3) from frame pixels to the upright 256x256 crop."""
    scale = CROP_SIZE / roi.size
    c, s = math.cos(roi.angle) * scale, math.sin(roi.angle) * scale
    linear = np.array([[c, s], [-s, c]], dtype=np.float64)
    shift = CROP_SIZE / 2.0 - linear @ np.array([roi.cx, roi.cy], dtype=np.float64)
    return np.hstack([linear, shift[:, None]])


def extract_crop(frame: Frame, roi: Roi) -> tuple[Frame, npt.NDArray[np.float64]]:
    """Warp the region to an upright crop; returns it with the crop-to-frame matrix."""
    matrix = crop_matrix(roi)
    crop = cv2.warpAffine(
        frame,
        matrix,
        (CROP_SIZE, CROP_SIZE),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
    )
    inverse = cv2.invertAffineTransform(matrix)
    return np.asarray(crop, dtype=np.uint8), np.asarray(inverse, dtype=np.float64)


def to_frame_points(points: npt.NDArray[np.float32], inverse: npt.NDArray[np.float64]) -> Points:
    """Map crop-space (x, y) of model output to frame pixels; z is dropped."""
    xy = points[:, :2].astype(np.float64)
    with np.errstate(invalid="ignore", over="ignore"):
        mapped = xy @ inverse[:, :2].T + inverse[:, 2]
    return np.asarray(mapped, dtype=np.float64)


def points_are_sane(points: Points) -> bool:
    """False for NaN, infinity or absurd magnitudes that no real face can produce."""
    return bool(np.isfinite(points).all() and np.abs(points).max() < _COORD_LIMIT)


def box_iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    """IoU of two (x, y, w, h) boxes."""
    ix = max(0.0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = a[2] * a[3] + b[2] * b[3] - inter
    return inter / union if union > 0.0 else 0.0


def _sigmoid(x: float) -> float:
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    e = math.exp(x)
    return e / (1.0 + e)


class OnnxLandmarkModel:
    """Face landmark network behind an ONNX Runtime session.

    Outputs are told apart by element count (1434 for 478 x 3) rather than by name or
    position, so a re-export that reorders them still works. The presence output is a
    logit and is squashed here.
    """

    def __init__(self, session: Any) -> None:
        self._session = session
        inp = session.get_inputs()[0]
        self._input_name: str = inp.name
        shape = list(inp.shape)
        self._channels_first = len(shape) == 4 and shape[1] == 3

    def infer(self, crop: Frame) -> LandmarkOutput:
        rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        blob = rgb.transpose(2, 0, 1)[None] if self._channels_first else rgb[None]
        outputs = [np.asarray(o) for o in self._session.run(None, {self._input_name: blob})]
        mesh = [o for o in outputs if o.size == NUM_LANDMARKS * 3]
        scalars = [o for o in outputs if o.size == 1]
        if len(mesh) != 1 or not scalars:
            raise ValueError("landmark model outputs do not match the expected layout")
        points = mesh[0].reshape(NUM_LANDMARKS, 3).astype(np.float32)
        logit = float(scalars[0].reshape(-1)[0])
        presence = _sigmoid(logit) if math.isfinite(logit) else 0.0
        return LandmarkOutput(points=points, presence=presence)


class FaceTracker:
    """Keeps the last face region so the detector runs every few frames, not every frame.

    A fresh detection replaces the track only when it disagrees with it (IoU below
    ``iou_keep``); otherwise the landmark-derived region, which is smoother, is kept.
    """

    def __init__(self, redetect_every: int = 10, iou_keep: float = 0.5) -> None:
        if redetect_every < 1:
            raise ValueError("redetect_every must be at least 1")
        self._redetect_every = redetect_every
        self._iou_keep = iou_keep
        self._roi: Roi | None = None
        self._since_detect = redetect_every

    @property
    def roi(self) -> Roi | None:
        return self._roi

    def needs_detection(self) -> bool:
        return self._roi is None or self._since_detect >= self._redetect_every

    def on_detection(self, det: FaceDetection | None) -> None:
        if det is None:
            return
        fresh = roi_from_detection(det)
        self._since_detect = 0
        if self._roi is None or box_iou(self._roi.box(), fresh.box()) < self._iou_keep:
            self._roi = fresh

    def on_landmarks(self, frame_points: Points) -> None:
        roi = roi_from_points(frame_points)
        if roi is None:
            self._roi = None
            return
        self._roi = roi
        self._since_detect += 1

    def lose(self) -> None:
        self._roi = None
        self._since_detect = self._redetect_every
