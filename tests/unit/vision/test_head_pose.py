"""Head pose: PnP recovers known angles from synthetically projected points."""

from __future__ import annotations

import math

import cv2
import numpy as np
import pytest

from focus_tracker.vision.head_pose import (
    MODEL_POINTS,
    HeadPoseEstimator,
    OneEuroFilter,
    camera_matrix,
    euler_from_rotation,
    solve_pose,
)

W, H = 640, 360


def rotation(yaw: float, pitch: float, roll: float) -> np.ndarray:
    """Rotation for the documented convention, written out axis by axis."""
    b, a, g = math.radians(-yaw), math.radians(-pitch), math.radians(roll)
    ry = np.array([[math.cos(b), 0, math.sin(b)], [0, 1, 0], [-math.sin(b), 0, math.cos(b)]])
    rx = np.array([[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]])
    rz = np.array([[math.cos(g), -math.sin(g), 0], [math.sin(g), math.cos(g), 0], [0, 0, 1]])
    return rz @ ry @ rx


def project(yaw: float, pitch: float, roll: float, depth: float = 450.0) -> np.ndarray:
    rvec, _ = cv2.Rodrigues(rotation(yaw, pitch, roll))
    tvec = np.array([10.0, -5.0, depth])
    pts, _ = cv2.projectPoints(MODEL_POINTS, rvec, tvec, camera_matrix(W, H), None)
    return pts.reshape(-1, 2)


def nose_offset(yaw: float, pitch: float) -> np.ndarray:
    """Nose position relative to the midpoint of the eyes, which the rotation does move."""
    pts = project(yaw, pitch, 0)
    return pts[0] - (pts[2] + pts[3]) / 2.0


@pytest.mark.parametrize(
    ("yaw", "pitch", "roll"),
    [
        (0, 0, 0),
        (30, 0, 0),
        (-30, 0, 0),
        (0, 20, 0),
        (0, -20, 0),
        (0, 0, 25),
        (0, 0, -25),
        (25, -15, 10),
        (-35, 10, -20),
    ],
)
def test_known_angles_are_recovered_within_one_degree(
    yaw: float, pitch: float, roll: float
) -> None:
    pose = solve_pose(project(yaw, pitch, roll), W, H)
    assert pose is not None
    assert pose.yaw_deg == pytest.approx(yaw, abs=1.0)
    assert pose.pitch_deg == pytest.approx(pitch, abs=1.0)
    assert pose.roll_deg == pytest.approx(roll, abs=1.0)


def test_positive_yaw_moves_the_nose_to_the_right_of_the_image() -> None:
    assert nose_offset(30, 0)[0] > nose_offset(0, 0)[0]


def test_positive_pitch_moves_the_nose_up_in_the_image() -> None:
    assert nose_offset(0, 20)[1] < nose_offset(0, 0)[1]


def test_positive_roll_lowers_the_image_right_eye() -> None:
    level, tilted = project(0, 0, 0), project(0, 0, 20)
    assert tilted[3, 1] > level[3, 1]


def test_euler_decomposition_inverts_the_construction() -> None:
    pose = euler_from_rotation(rotation(12.0, -7.0, 4.0))
    assert (pose.yaw_deg, pose.pitch_deg, pose.roll_deg) == pytest.approx((12.0, -7.0, 4.0))


@pytest.mark.parametrize(
    "points",
    [
        np.zeros((5, 2)),
        np.full((6, 2), np.nan),
        np.full((6, 2), np.inf),
    ],
)
def test_unusable_points_give_no_pose(points: np.ndarray) -> None:
    assert solve_pose(points, W, H) is None


def test_degenerate_points_never_raise() -> None:
    result = solve_pose(np.zeros((6, 2)), W, H)
    assert result is None or math.isfinite(result.yaw_deg)


def test_one_euro_passes_first_sample_and_smooths_jitter() -> None:
    f = OneEuroFilter(min_cutoff=1.0, beta=0.0)
    assert f(10.0, 0.0) == 10.0
    out = f(11.0, 0.033)
    assert 10.0 < out < 11.0


def test_one_euro_follows_fast_motion_more_closely_with_beta() -> None:
    slow, fast = OneEuroFilter(beta=0.0), OneEuroFilter(beta=2.0)
    for f in (slow, fast):
        f(0.0, 0.0)
    assert abs(fast(50.0, 0.033) - 50.0) < abs(slow(50.0, 0.033) - 50.0)


def test_one_euro_ignores_non_increasing_time_and_resets() -> None:
    f = OneEuroFilter()
    f(5.0, 1.0)
    assert f(9.0, 1.0) == 9.0
    f.reset()
    assert f(2.0, 0.5) == 2.0


def test_estimator_smooths_and_reset_forgets() -> None:
    est = HeadPoseEstimator()
    first = est.estimate(project(0, 0, 0), W, H, 0.0)
    second = est.estimate(project(30, 0, 0), W, H, 0.033)
    assert first is not None and second is not None
    assert 0.0 < second.yaw_deg < 30.0
    est.reset()
    third = est.estimate(project(30, 0, 0), W, H, 0.066)
    assert third is not None and third.yaw_deg == pytest.approx(30.0, abs=1.0)


def test_estimator_returns_none_for_bad_points() -> None:
    assert HeadPoseEstimator().estimate(np.full((6, 2), np.nan), W, H, 0.0) is None
