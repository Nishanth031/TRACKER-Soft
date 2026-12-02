"""Per-user calibration offsets.

Head pose and eye openness vary by person and camera placement, so thresholds
are measured relative to the user's neutral pose rather than absolute angles.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import ClassVar

from focus_tracker.core.signals import JSONValue, check_bool, check_mapping, check_number

_DEFAULT_EAR_BASELINE = 0.28


@dataclass(frozen=True, slots=True)
class Calibration:
    neutral_yaw_deg: float
    neutral_pitch_deg: float
    ear_baseline: float
    phone_pitch_deg: float | None
    is_calibrated: bool

    KEYS: ClassVar[frozenset[str]] = frozenset(
        {"neutral_yaw_deg", "neutral_pitch_deg", "ear_baseline", "phone_pitch_deg", "is_calibrated"}
    )

    def __post_init__(self) -> None:
        check_number("neutral_yaw_deg", self.neutral_yaw_deg, -180.0, 180.0)
        check_number("neutral_pitch_deg", self.neutral_pitch_deg, -180.0, 180.0)
        check_number("ear_baseline", self.ear_baseline, 0.01, 1.0)
        if self.phone_pitch_deg is not None:
            check_number("phone_pitch_deg", self.phone_pitch_deg, -180.0, 180.0)
        check_bool("is_calibrated", self.is_calibrated)

    @classmethod
    def uncalibrated(cls) -> Calibration:
        """Neutral defaults; the config widens margins while this is in effect."""
        return cls(0.0, 0.0, _DEFAULT_EAR_BASELINE, None, False)

    def to_dict(self) -> dict[str, JSONValue]:
        return {
            "neutral_yaw_deg": self.neutral_yaw_deg,
            "neutral_pitch_deg": self.neutral_pitch_deg,
            "ear_baseline": self.ear_baseline,
            "phone_pitch_deg": self.phone_pitch_deg,
            "is_calibrated": self.is_calibrated,
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, object]) -> Calibration:
        d = check_mapping("calibration", d, cls.KEYS)
        phone = d["phone_pitch_deg"]
        return cls(
            neutral_yaw_deg=check_number("neutral_yaw_deg", d["neutral_yaw_deg"], -180.0, 180.0),
            neutral_pitch_deg=check_number(
                "neutral_pitch_deg", d["neutral_pitch_deg"], -180.0, 180.0
            ),
            ear_baseline=check_number("ear_baseline", d["ear_baseline"], 0.01, 1.0),
            phone_pitch_deg=None
            if phone is None
            else check_number("phone_pitch_deg", phone, -180.0, 180.0),
            is_calibrated=check_bool("is_calibrated", d["is_calibrated"]),
        )
