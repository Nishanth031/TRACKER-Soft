"""EAR and iris offset on hand-built landmark sets."""

from __future__ import annotations

import numpy as np
import pytest

from focus_tracker.vision.eye import (
    LEFT_EYE_EAR,
    LEFT_IRIS,
    RIGHT_EYE_EAR,
    RIGHT_IRIS,
    eye_aspect_ratio,
    iris_offset,
)


def mesh(opening: float = 4.0, iris_dx: float = 0.0, iris_dy: float = 0.0) -> np.ndarray:
    """478 points; both eyes 20 wide, ``opening`` tall, centred at (30, 50) and (70, 50)."""
    pts = np.zeros((478, 3))
    for idx, cx in ((RIGHT_EYE_EAR, 30.0), (LEFT_EYE_EAR, 70.0)):
        outer, up1, up2, inner, low2, low1 = idx
        sign = 1.0 if cx > 50 else -1.0
        pts[outer, :2] = (cx + sign * 10.0, 50.0)
        pts[inner, :2] = (cx - sign * 10.0, 50.0)
        pts[up1, :2] = (cx + sign * 3.0, 50.0 - opening / 2)
        pts[up2, :2] = (cx - sign * 3.0, 50.0 - opening / 2)
        pts[low1, :2] = (cx + sign * 3.0, 50.0 + opening / 2)
        pts[low2, :2] = (cx - sign * 3.0, 50.0 + opening / 2)
    for (iris, _, _), cx in ((RIGHT_IRIS, 30.0), (LEFT_IRIS, 70.0)):
        pts[iris, :2] = (cx + iris_dx, 50.0 + iris_dy)
    return pts


def test_ear_is_height_over_width() -> None:
    assert eye_aspect_ratio(mesh(opening=4.0)) == pytest.approx(4.0 / 20.0)


def test_closed_eyes_have_zero_ear_and_wide_eyes_a_larger_one() -> None:
    closed, wide = eye_aspect_ratio(mesh(0.0)), eye_aspect_ratio(mesh(8.0))
    assert closed == 0.0
    assert wide is not None and wide > 0.3


def test_ear_is_scale_invariant() -> None:
    base = mesh(4.0)
    assert eye_aspect_ratio(base * 3.0) == pytest.approx(eye_aspect_ratio(base))


def test_ear_is_clamped_to_one() -> None:
    assert eye_aspect_ratio(mesh(80.0)) == 1.0


def test_ear_of_non_finite_points_is_none() -> None:
    pts = mesh()
    pts[RIGHT_EYE_EAR[0], 0] = np.nan
    assert eye_aspect_ratio(pts) is None


def test_ear_of_coincident_corners_is_zero_not_a_crash() -> None:
    assert eye_aspect_ratio(np.zeros((478, 3))) == 0.0


def test_centred_iris_gives_zero_offset() -> None:
    assert iris_offset(mesh()) == pytest.approx((0.0, 0.0))


def test_iris_to_the_image_right_is_positive_x() -> None:
    off = iris_offset(mesh(iris_dx=5.0))
    assert off is not None and off == pytest.approx((0.5, 0.0))


def test_iris_down_is_positive_y_and_left_is_negative_x() -> None:
    off = iris_offset(mesh(iris_dx=-5.0, iris_dy=2.0))
    assert off is not None and off == pytest.approx((-0.5, 0.2))


def test_iris_offset_is_clamped() -> None:
    off = iris_offset(mesh(iris_dx=100.0, iris_dy=-100.0))
    assert off == (1.0, -1.0)


def test_iris_offset_needs_iris_points_and_finite_input() -> None:
    assert iris_offset(mesh()[:468]) is None
    pts = mesh()
    pts[RIGHT_IRIS[0], 0] = np.inf
    assert iris_offset(pts) is None


def test_iris_offset_with_collapsed_eye_is_zero() -> None:
    assert iris_offset(np.zeros((478, 3))) == (0.0, 0.0)
