"""Eye openness (EAR) and a coarse iris offset from the 478-point mesh.

Both are geometric ratios of landmark distances, so they do not depend on how
far the face is from the camera. Raw values are returned; the per-user
baseline belongs to calibration in the core.
"""

from __future__ import annotations

import math
from typing import Final

import numpy as np
import numpy.typing as npt

#: EAR points per eye in the order outer corner, upper 1, upper 2, inner corner, lower 2, lower 1.
RIGHT_EYE_EAR: Final = (33, 160, 158, 133, 153, 144)
LEFT_EYE_EAR: Final = (263, 387, 385, 362, 373, 380)

#: Iris centre and the eye corners as (image-left, image-right), per eye.
RIGHT_IRIS: Final = (468, 33, 133)
LEFT_IRIS: Final = (473, 362, 263)


def _eye_aspect_ratio(pts: npt.NDArray[np.float64], idx: tuple[int, ...]) -> float:
    p1, p2, p3, p4, p5, p6 = (pts[i, :2] for i in idx)
    width = float(np.linalg.norm(p1 - p4))
    if width <= 0.0:
        return 0.0
    return float((np.linalg.norm(p2 - p6) + np.linalg.norm(p3 - p5)) / (2.0 * width))


def eye_aspect_ratio(points: npt.NDArray[np.float64]) -> float | None:
    """Mean EAR of both eyes, clamped to [0, 1]; None for non-finite input."""
    values = (
        _eye_aspect_ratio(points, RIGHT_EYE_EAR),
        _eye_aspect_ratio(points, LEFT_EYE_EAR),
    )
    if not all(math.isfinite(v) for v in values):
        return None
    return min(1.0, max(0.0, sum(values) / 2.0))


def _iris_offset(pts: npt.NDArray[np.float64], spec: tuple[int, int, int]) -> tuple[float, float]:
    iris, left, right = (pts[i, :2] for i in spec)
    axis = right - left
    width = float(np.linalg.norm(axis))
    if width <= 0.0:
        return (0.0, 0.0)
    u = axis / width
    v = np.array([-u[1], u[0]])
    rel = iris - (left + right) / 2.0
    half = width / 2.0
    return (float(rel @ u) / half, float(rel @ v) / half)


def iris_offset(points: npt.NDArray[np.float64]) -> tuple[float, float] | None:
    """Iris position relative to the eye corners, averaged over both eyes.

    x is positive toward the right of the image, y toward the bottom, each as a
    fraction of half the eye width and clamped to [-1, 1]. Needs the iris points
    (indices 468 onward).
    """
    if points.shape[0] < 478:
        return None
    with np.errstate(invalid="ignore"):
        a, b = _iris_offset(points, RIGHT_IRIS), _iris_offset(points, LEFT_IRIS)
    x, y = (a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0
    if not (math.isfinite(x) and math.isfinite(y)):
        return None
    return (min(1.0, max(-1.0, x)), min(1.0, max(-1.0, y)))
