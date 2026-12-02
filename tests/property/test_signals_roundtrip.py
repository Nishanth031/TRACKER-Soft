"""Property: any valid frame survives a JSON round trip unchanged."""

from __future__ import annotations

import json

from hypothesis import given
from hypothesis import strategies as st

from focus_tracker.core.signals import (
    MAX_PHONES,
    ActivitySample,
    AppCategory,
    PhoneBox,
    SignalFrame,
    StageTiming,
)

unit = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)
signed_unit = st.floats(min_value=-1.0, max_value=1.0, allow_nan=False)
angle = st.floats(min_value=-180.0, max_value=180.0, allow_nan=False)
seconds = st.floats(min_value=0.0, max_value=1e9, allow_nan=False)


@st.composite
def phone_boxes(draw: st.DrawFn) -> PhoneBox:
    x = draw(unit)
    y = draw(unit)
    w = draw(st.floats(min_value=0.0, max_value=1.0 - x, allow_nan=False))
    h = draw(st.floats(min_value=0.0, max_value=1.0 - y, allow_nan=False))
    return PhoneBox(x, y, w, h, draw(unit))


timings = st.builds(
    StageTiming,
    st.from_regex(r"[a-z_]{1,32}", fullmatch=True),
    st.floats(min_value=0.0, max_value=1e6, allow_nan=False),
)

frames = st.builds(
    SignalFrame,
    seq=st.integers(min_value=0, max_value=2**62),
    t_mono=seconds,
    face_present=st.booleans(),
    face_confidence=unit,
    yaw_deg=st.none() | angle,
    pitch_deg=st.none() | angle,
    roll_deg=st.none() | angle,
    ear=st.none() | unit,
    iris_offset=st.none() | st.tuples(signed_unit, signed_unit),
    phone_ran=st.booleans(),
    phones=st.lists(phone_boxes(), max_size=MAX_PHONES).map(tuple),
    timings=st.lists(timings, max_size=16).map(tuple),
)


@given(frames)
def test_frame_round_trip_through_json(frame: SignalFrame) -> None:
    encoded = json.dumps(frame.to_dict())
    assert SignalFrame.from_dict(json.loads(encoded)) == frame


@given(t=seconds, category=st.sampled_from(list(AppCategory)), idle=seconds)
def test_activity_round_trip_through_json(t: float, category: AppCategory, idle: float) -> None:
    sample = ActivitySample(t, category, idle)
    assert ActivitySample.from_dict(json.loads(json.dumps(sample.to_dict()))) == sample
