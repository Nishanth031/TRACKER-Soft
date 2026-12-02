"""Specification of calibration offsets."""

from __future__ import annotations

import json

import pytest

from focus_tracker.core.calibration import Calibration
from focus_tracker.core.errors import SchemaError


def test_uncalibrated_has_documented_defaults() -> None:
    cal = Calibration.uncalibrated()
    assert (cal.neutral_yaw_deg, cal.neutral_pitch_deg) == (0.0, 0.0)
    assert cal.ear_baseline == 0.28
    assert cal.phone_pitch_deg is None
    assert cal.is_calibrated is False


@pytest.mark.parametrize("phone", [None, -25.0])
def test_round_trip(phone: float | None) -> None:
    cal = Calibration(3.0, -2.0, 0.31, phone, True)
    assert Calibration.from_dict(json.loads(json.dumps(cal.to_dict()))) == cal


def test_unknown_and_missing_keys_are_rejected() -> None:
    d = Calibration.uncalibrated().to_dict()
    with pytest.raises(SchemaError, match="extra"):
        Calibration.from_dict({**d, "extra": 1})
    del d["ear_baseline"]
    with pytest.raises(SchemaError, match="ear_baseline"):
        Calibration.from_dict(d)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("neutral_yaw_deg", 200.0),
        ("ear_baseline", 0.0),
        ("ear_baseline", True),
        ("phone_pitch_deg", float("nan")),
        ("is_calibrated", 1),
    ],
)
def test_invalid_values_name_the_field(key: str, value: object) -> None:
    d = {**Calibration.uncalibrated().to_dict(), key: value}
    with pytest.raises(SchemaError, match=key):
        Calibration.from_dict(d)


def test_direct_construction_is_validated() -> None:
    with pytest.raises(SchemaError, match="neutral_pitch_deg"):
        Calibration(0.0, 999.0, 0.28, None, True)
