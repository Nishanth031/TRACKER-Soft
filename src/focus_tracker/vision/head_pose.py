"""Head pose from six mesh landmarks with ``cv2.solvePnP`` and a One-Euro filter.

Angle convention (degrees, applied to the face as seen by the camera):
yaw is positive when the nose moves toward the right of the image, pitch is
positive when the face looks up, roll is positive when the head tilts clockwise
in the image. All three are zero for a face looking straight into the camera.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final

import cv2
import numpy as np
import numpy.typing as npt

#: Mesh indices: nose tip, chin, outer corner of the subject's right eye, of the left eye,
#: right and left mouth corner. The order matches ``MODEL_POINTS`` row for row.
POSE_LANDMARKS: Final = (1, 152, 33, 263, 61, 291)

#: A generic head in millimetres, in camera axes (x right, y down, z away from the camera)
#: with the nose tip at the origin. It is an average, not the user's face, so absolute
#: angles carry a bias that per-user calibration removes.
MODEL_POINTS: Final = np.array(
    [
        (0.0, 0.0, 0.0),
        (0.0, 63.6, 12.5),
        (-43.3, -32.7, 26.0),
        (43.3, -32.7, 26.0),
        (-28.9, 28.9, 24.1),
        (28.9, 28.9, 24.1),
    ],
    dtype=np.float64,
)


@dataclass(frozen=True, slots=True)
class HeadPose:
    yaw_deg: float
    pitch_deg: float
    roll_deg: float


def camera_matrix(width: int, height: int) -> npt.NDArray[np.float64]:
    """Pinhole intrinsics guessed from the frame: focal length equals the width."""
    return np.array(
        [[width, 0.0, width / 2.0], [0.0, width, height / 2.0], [0.0, 0.0, 1.0]],
        dtype=np.float64,
    )


def euler_from_rotation(rot: npt.NDArray[np.float64]) -> HeadPose:
    """Decompose ``R = Rz(roll) Ry Rx`` into the module's yaw, pitch and roll."""
    yaw = math.asin(max(-1.0, min(1.0, float(rot[2, 0]))))
    pitch = -math.atan2(float(rot[2, 1]), float(rot[2, 2]))
    roll = math.atan2(float(rot[1, 0]), float(rot[0, 0]))
    return HeadPose(math.degrees(yaw), math.degrees(pitch), math.degrees(roll))


def solve_pose(image_points: npt.NDArray[np.float64], width: int, height: int) -> HeadPose | None:
    """Raw head pose from the six ``POSE_LANDMARKS`` in pixels, or None if PnP fails."""
    if image_points.shape != (len(POSE_LANDMARKS), 2) or not np.isfinite(image_points).all():
        return None
    try:
        ok, rvec, _ = cv2.solvePnP(
            MODEL_POINTS,
            np.ascontiguousarray(image_points),
            camera_matrix(width, height),
            None,
            flags=cv2.SOLVEPNP_ITERATIVE,
        )
    except cv2.error:
        return None
    if not ok:
        return None
    rot, _ = cv2.Rodrigues(rvec)
    pose = euler_from_rotation(np.asarray(rot, dtype=np.float64))
    if not all(math.isfinite(v) for v in (pose.yaw_deg, pose.pitch_deg, pose.roll_deg)):
        return None
    return pose


class OneEuroFilter:
    """Adaptive low-pass filter: steady when still, quick to follow fast motion."""

    def __init__(self, min_cutoff: float = 1.0, beta: float = 0.02, d_cutoff: float = 1.0) -> None:
        self._min_cutoff = min_cutoff
        self._beta = beta
        self._d_cutoff = d_cutoff
        self._x: float | None = None
        self._dx = 0.0
        self._t = 0.0

    @staticmethod
    def _alpha(cutoff: float, dt: float) -> float:
        tau = 1.0 / (2.0 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def reset(self) -> None:
        self._x = None
        self._dx = 0.0

    def __call__(self, x: float, t: float) -> float:
        if self._x is None or t <= self._t:
            self._x, self._dx, self._t = x, 0.0, t
            return x
        dt = t - self._t
        raw_dx = (x - self._x) / dt
        a_d = self._alpha(self._d_cutoff, dt)
        self._dx = a_d * raw_dx + (1.0 - a_d) * self._dx
        cutoff = self._min_cutoff + self._beta * abs(self._dx)
        a = self._alpha(cutoff, dt)
        self._x = a * x + (1.0 - a) * self._x
        self._t = t
        return self._x


class HeadPoseEstimator:
    """Stateful estimator: PnP per frame, then smoothing per angle."""

    def __init__(self) -> None:
        self._filters = (OneEuroFilter(), OneEuroFilter(), OneEuroFilter())

    def reset(self) -> None:
        """Forget smoothing history, so a returning face is not blended with an old one."""
        for f in self._filters:
            f.reset()

    def estimate(
        self, image_points: npt.NDArray[np.float64], width: int, height: int, t: float
    ) -> HeadPose | None:
        raw = solve_pose(image_points, width, height)
        if raw is None:
            return None
        fy, fp, fr = self._filters
        return HeadPose(fy(raw.yaw_deg, t), fp(raw.pitch_deg, t), fr(raw.roll_deg, t))
