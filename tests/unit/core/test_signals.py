"""Specification of the signal records and their strict validation."""

from __future__ import annotations

import json
import math
from typing import Any

import pytest

from focus_tracker.core.errors import SchemaError
from focus_tracker.core.signals import (
    MAX_PHONES,
    ActivitySample,
    AppCategory,
    PhoneBox,
    SignalFrame,
    StageTiming,
)


def frame_dict() -> dict[str, Any]:
    return SignalFrame(
        seq=3,
        t_mono=12.5,
        face_present=True,
        face_confidence=0.9,
        yaw_deg=-4.0,
        pitch_deg=2.0,
        roll_deg=0.0,
        ear=0.3,
        iris_offset=(0.1, -0.2),
        phone_ran=True,
        phones=(PhoneBox(0.1, 0.2, 0.3, 0.3, 0.8),),
        timings=(StageTiming("detect", 4.2),),
    ).to_dict()


def test_frame_round_trips_through_json() -> None:
    original = frame_dict()
    frame = SignalFrame.from_dict(json.loads(json.dumps(original)))
    assert frame.to_dict() == original
    assert frame.iris_offset == (0.1, -0.2)
    assert frame.phones[0].area == pytest.approx(0.09)


def test_frame_with_no_optional_values_round_trips() -> None:
    d = frame_dict()
    d.update(yaw_deg=None, pitch_deg=None, roll_deg=None, ear=None, iris_offset=None)
    d.update(phones=[], timings=[], face_present=False)
    assert SignalFrame.from_dict(d).to_dict() == d


def test_activity_round_trips_and_carries_no_title_field() -> None:
    sample = ActivitySample(t_mono=1.0, category=AppCategory.DISTRACTING, idle_s=4.0)
    assert ActivitySample.from_dict(json.loads(json.dumps(sample.to_dict()))) == sample
    assert set(sample.to_dict()) == {"t_mono", "category", "idle_s", "schema_version"}


@pytest.mark.parametrize("payload", [None, [], "frame", 3])
def test_non_dict_input_is_rejected(payload: object) -> None:
    with pytest.raises(SchemaError, match="expected an object"):
        SignalFrame.from_dict(payload)  # type: ignore[arg-type]


def test_unknown_key_is_rejected_by_name() -> None:
    d = frame_dict()
    d["window_title"] = "secret"
    with pytest.raises(SchemaError, match="window_title"):
        SignalFrame.from_dict(d)


def test_missing_key_is_rejected_by_name() -> None:
    d = frame_dict()
    del d["ear"]
    with pytest.raises(SchemaError, match="ear"):
        SignalFrame.from_dict(d)


def test_schema_version_2_is_rejected() -> None:
    d = frame_dict()
    d["schema_version"] = 2
    with pytest.raises(SchemaError, match="schema_version"):
        SignalFrame.from_dict(d)


def test_bool_is_not_accepted_where_a_float_is_expected() -> None:
    d = frame_dict()
    d["face_confidence"] = True
    with pytest.raises(SchemaError, match="face_confidence"):
        SignalFrame.from_dict(d)


def test_bool_is_not_accepted_where_an_int_is_expected() -> None:
    d = frame_dict()
    d["seq"] = True
    with pytest.raises(SchemaError, match="seq"):
        SignalFrame.from_dict(d)


def test_int_is_not_accepted_where_a_bool_is_expected() -> None:
    d = frame_dict()
    d["face_present"] = 1
    with pytest.raises(SchemaError, match="face_present"):
        SignalFrame.from_dict(d)


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_non_finite_numbers_are_rejected(bad: float) -> None:
    d = frame_dict()
    d["yaw_deg"] = bad
    with pytest.raises(SchemaError, match="yaw_deg"):
        SignalFrame.from_dict(d)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("face_confidence", 1.1),
        ("yaw_deg", 181.0),
        ("pitch_deg", -181.0),
        ("roll_deg", 200.0),
        ("ear", 1.5),
        ("t_mono", -0.1),
        ("seq", -1),
        ("iris_offset", [1.5, 0.0]),
        ("iris_offset", [0.0]),
    ],
)
def test_out_of_range_values_are_rejected_by_field(key: str, value: object) -> None:
    d = frame_dict()
    d[key] = value
    with pytest.raises(SchemaError, match=key):
        SignalFrame.from_dict(d)


def test_seventeen_phones_are_rejected() -> None:
    d = frame_dict()
    d["phones"] = [PhoneBox(0.0, 0.0, 0.1, 0.1, 0.5).to_dict()] * (MAX_PHONES + 1)
    with pytest.raises(SchemaError, match="phones"):
        SignalFrame.from_dict(d)


def test_seventeen_timings_are_rejected() -> None:
    d = frame_dict()
    d["timings"] = [{"stage": "a", "ms": 1.0}] * 17
    with pytest.raises(SchemaError, match="timings"):
        SignalFrame.from_dict(d)


def test_phone_box_must_lie_inside_the_frame() -> None:
    with pytest.raises(SchemaError, match="inside the frame"):
        PhoneBox(0.8, 0.0, 0.3, 0.1, 0.5)


def test_phone_entries_must_be_objects() -> None:
    d = frame_dict()
    d["phones"] = ["nope"]
    with pytest.raises(SchemaError, match="phones"):
        SignalFrame.from_dict(d)


@pytest.mark.parametrize("stage", ["Detect", "", "a" * 33, "stage-1", "x y"])
def test_stage_names_must_match_the_pattern(stage: str) -> None:
    with pytest.raises(SchemaError, match="stage"):
        StageTiming(stage, 1.0)


def test_direct_construction_is_validated_too() -> None:
    with pytest.raises(SchemaError, match="face_confidence"):
        SignalFrame(0, 0.0, True, 2.0, None, None, None, None, None, False, (), ())


def test_activity_rejects_unknown_category_and_negative_idle() -> None:
    base = ActivitySample(1.0, AppCategory.STUDY, 0.0).to_dict()
    with pytest.raises(SchemaError, match="category"):
        ActivitySample.from_dict({**base, "category": "gaming"})
    with pytest.raises(SchemaError, match="idle_s"):
        ActivitySample.from_dict({**base, "idle_s": -1.0})
    with pytest.raises(SchemaError, match="schema_version"):
        ActivitySample.from_dict({**base, "schema_version": 2})


def test_activity_rejects_unknown_key() -> None:
    base = ActivitySample(1.0, AppCategory.STUDY, 0.0).to_dict()
    with pytest.raises(SchemaError, match="title"):
        ActivitySample.from_dict({**base, "title": "x"})
