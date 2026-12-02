"""Perception and activity records exchanged between the worker and the core.

``from_dict`` is the IPC trust boundary: it accepts only the exact key set, finite
numbers in range and bounded collection sizes, and raises ``SchemaError`` otherwise.
There is deliberately no window-title or process-name field, so such text cannot
travel through the core even by mistake.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar, Final

from focus_tracker.core.errors import SchemaError

SCHEMA_VERSION: Final = 1
MAX_PHONES: Final = 16
MAX_TIMINGS: Final = 16

type JSONValue = bool | int | float | str | list[JSONValue] | dict[str, JSONValue] | None

_STAGE_RE: Final = re.compile(r"[a-z_]{1,32}")
_BOX_EPS: Final = 1e-9
_T_MAX: Final = 1e12
_INT_MAX: Final = 2**63 - 1


class AppCategory(StrEnum):
    """Coarse class of the foreground app; the only thing the core learns about it."""

    STUDY = "study"
    NEUTRAL = "neutral"
    DISTRACTING = "distracting"
    UNKNOWN = "unknown"
    UNAVAILABLE = "unavailable"


def check_number(name: str, value: object, lo: float, hi: float) -> float:
    """Return ``value`` as a float if it is a finite real (not a bool) within ``[lo, hi]``."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise SchemaError(f"{name}: expected a number, got {type(value).__name__}")
    number = float(value)
    if not math.isfinite(number):
        raise SchemaError(f"{name}: must be finite, got {value!r}")
    if not lo <= number <= hi:
        raise SchemaError(f"{name}: must be in [{lo}, {hi}], got {value!r}")
    return number


def check_int(name: str, value: object, lo: int, hi: int) -> int:
    """Return ``value`` if it is an int (not a bool) within ``[lo, hi]``."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise SchemaError(f"{name}: expected an integer, got {type(value).__name__}")
    if not lo <= value <= hi:
        raise SchemaError(f"{name}: must be in [{lo}, {hi}], got {value!r}")
    return value


def check_bool(name: str, value: object) -> bool:
    """Return ``value`` if it is a real bool; ints such as 0 and 1 are rejected."""
    if not isinstance(value, bool):
        raise SchemaError(f"{name}: expected a boolean, got {type(value).__name__}")
    return value


def check_mapping(name: str, value: object, keys: frozenset[str]) -> Mapping[str, object]:
    """Return ``value`` if it is a mapping with exactly the given key set."""
    if not isinstance(value, Mapping):
        raise SchemaError(f"{name}: expected an object, got {type(value).__name__}")
    found = set(value)
    if not all(isinstance(k, str) for k in found):
        raise SchemaError(f"{name}: keys must be strings")
    missing = sorted(keys - found)
    unknown = sorted(found - keys)
    if missing:
        raise SchemaError(f"{name}: missing key(s) {missing}")
    if unknown:
        raise SchemaError(f"{name}: unknown key(s) {unknown}")
    return value


def check_schema_version(name: str, value: object) -> None:
    """Reject any schema version other than the one this build understands."""
    if check_int(name, value, -(2**31), 2**31) != SCHEMA_VERSION:
        raise SchemaError(f"{name}: unsupported version {value!r}, expected {SCHEMA_VERSION}")


def _sequence(name: str, value: object, limit: int) -> list[object]:
    if not isinstance(value, list | tuple):
        raise SchemaError(f"{name}: expected a list, got {type(value).__name__}")
    if len(value) > limit:
        raise SchemaError(f"{name}: at most {limit} entries allowed, got {len(value)}")
    return list(value)


def _optional_number(name: str, value: object, lo: float, hi: float) -> float | None:
    return None if value is None else check_number(name, value, lo, hi)


@dataclass(frozen=True, slots=True)
class PhoneBox:
    """A phone detection, normalised to the frame: origin and size in 0..1."""

    x: float
    y: float
    w: float
    h: float
    confidence: float

    KEYS: ClassVar[frozenset[str]] = frozenset({"x", "y", "w", "h", "confidence"})

    def __post_init__(self) -> None:
        x = check_number("phone.x", self.x, 0.0, 1.0)
        y = check_number("phone.y", self.y, 0.0, 1.0)
        w = check_number("phone.w", self.w, 0.0, 1.0)
        h = check_number("phone.h", self.h, 0.0, 1.0)
        check_number("phone.confidence", self.confidence, 0.0, 1.0)
        if x + w > 1.0 + _BOX_EPS or y + h > 1.0 + _BOX_EPS:
            raise SchemaError("phone: box must lie inside the frame (x+w <= 1 and y+h <= 1)")

    @property
    def area(self) -> float:
        """Fraction of the frame the box covers."""
        return self.w * self.h

    def to_dict(self) -> dict[str, JSONValue]:
        return {"x": self.x, "y": self.y, "w": self.w, "h": self.h, "confidence": self.confidence}

    @classmethod
    def from_dict(cls, d: Mapping[str, object]) -> PhoneBox:
        d = check_mapping("phone", d, cls.KEYS)
        return cls(
            x=check_number("phone.x", d["x"], 0.0, 1.0),
            y=check_number("phone.y", d["y"], 0.0, 1.0),
            w=check_number("phone.w", d["w"], 0.0, 1.0),
            h=check_number("phone.h", d["h"], 0.0, 1.0),
            confidence=check_number("phone.confidence", d["confidence"], 0.0, 1.0),
        )


@dataclass(frozen=True, slots=True)
class StageTiming:
    """Time one pipeline stage took on a frame, for the latency budget only."""

    stage: str
    ms: float

    KEYS: ClassVar[frozenset[str]] = frozenset({"stage", "ms"})

    def __post_init__(self) -> None:
        if not isinstance(self.stage, str) or _STAGE_RE.fullmatch(self.stage) is None:
            raise SchemaError("timing.stage: must match [a-z_]{1,32}")
        check_number("timing.ms", self.ms, 0.0, 1e9)

    def to_dict(self) -> dict[str, JSONValue]:
        return {"stage": self.stage, "ms": self.ms}

    @classmethod
    def from_dict(cls, d: Mapping[str, object]) -> StageTiming:
        d = check_mapping("timing", d, cls.KEYS)
        stage = d["stage"]
        if not isinstance(stage, str):
            raise SchemaError("timing.stage: expected a string")
        return cls(stage=stage, ms=check_number("timing.ms", d["ms"], 0.0, 1e9))


@dataclass(frozen=True, slots=True)
class SignalFrame:
    """Everything the vision worker concluded about one camera frame."""

    seq: int
    t_mono: float
    face_present: bool
    face_confidence: float
    yaw_deg: float | None
    pitch_deg: float | None
    roll_deg: float | None
    ear: float | None
    iris_offset: tuple[float, float] | None
    phone_ran: bool
    phones: tuple[PhoneBox, ...]
    timings: tuple[StageTiming, ...]
    schema_version: int = SCHEMA_VERSION

    KEYS: ClassVar[frozenset[str]] = frozenset(
        {
            "seq",
            "t_mono",
            "face_present",
            "face_confidence",
            "yaw_deg",
            "pitch_deg",
            "roll_deg",
            "ear",
            "iris_offset",
            "phone_ran",
            "phones",
            "timings",
            "schema_version",
        }
    )

    def __post_init__(self) -> None:
        check_schema_version("schema_version", self.schema_version)
        check_int("seq", self.seq, 0, _INT_MAX)
        check_number("t_mono", self.t_mono, 0.0, _T_MAX)
        check_bool("face_present", self.face_present)
        check_number("face_confidence", self.face_confidence, 0.0, 1.0)
        _optional_number("yaw_deg", self.yaw_deg, -180.0, 180.0)
        _optional_number("pitch_deg", self.pitch_deg, -180.0, 180.0)
        _optional_number("roll_deg", self.roll_deg, -180.0, 180.0)
        _optional_number("ear", self.ear, 0.0, 1.0)
        if self.iris_offset is not None:
            if len(self.iris_offset) != 2:
                raise SchemaError("iris_offset: expected exactly two values")
            check_number("iris_offset[0]", self.iris_offset[0], -1.0, 1.0)
            check_number("iris_offset[1]", self.iris_offset[1], -1.0, 1.0)
        check_bool("phone_ran", self.phone_ran)
        if len(self.phones) > MAX_PHONES:
            raise SchemaError(f"phones: at most {MAX_PHONES} entries allowed")
        if len(self.timings) > MAX_TIMINGS:
            raise SchemaError(f"timings: at most {MAX_TIMINGS} entries allowed")

    def to_dict(self) -> dict[str, JSONValue]:
        iris: JSONValue = None
        if self.iris_offset is not None:
            iris = [self.iris_offset[0], self.iris_offset[1]]
        return {
            "seq": self.seq,
            "t_mono": self.t_mono,
            "face_present": self.face_present,
            "face_confidence": self.face_confidence,
            "yaw_deg": self.yaw_deg,
            "pitch_deg": self.pitch_deg,
            "roll_deg": self.roll_deg,
            "ear": self.ear,
            "iris_offset": iris,
            "phone_ran": self.phone_ran,
            "phones": [p.to_dict() for p in self.phones],
            "timings": [t.to_dict() for t in self.timings],
            "schema_version": self.schema_version,
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, object]) -> SignalFrame:
        d = check_mapping("signal frame", d, cls.KEYS)
        check_schema_version("schema_version", d["schema_version"])
        iris: tuple[float, float] | None = None
        if d["iris_offset"] is not None:
            pair = _sequence("iris_offset", d["iris_offset"], 2)
            if len(pair) != 2:
                raise SchemaError("iris_offset: expected exactly two values")
            iris = (
                check_number("iris_offset[0]", pair[0], -1.0, 1.0),
                check_number("iris_offset[1]", pair[1], -1.0, 1.0),
            )
        phones = tuple(
            PhoneBox.from_dict(_as_mapping("phones[]", p))
            for p in _sequence("phones", d["phones"], MAX_PHONES)
        )
        timings = tuple(
            StageTiming.from_dict(_as_mapping("timings[]", t))
            for t in _sequence("timings", d["timings"], MAX_TIMINGS)
        )
        return cls(
            seq=check_int("seq", d["seq"], 0, _INT_MAX),
            t_mono=check_number("t_mono", d["t_mono"], 0.0, _T_MAX),
            face_present=check_bool("face_present", d["face_present"]),
            face_confidence=check_number("face_confidence", d["face_confidence"], 0.0, 1.0),
            yaw_deg=_optional_number("yaw_deg", d["yaw_deg"], -180.0, 180.0),
            pitch_deg=_optional_number("pitch_deg", d["pitch_deg"], -180.0, 180.0),
            roll_deg=_optional_number("roll_deg", d["roll_deg"], -180.0, 180.0),
            ear=_optional_number("ear", d["ear"], 0.0, 1.0),
            iris_offset=iris,
            phone_ran=check_bool("phone_ran", d["phone_ran"]),
            phones=phones,
            timings=timings,
        )


def _as_mapping(name: str, value: object) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise SchemaError(f"{name}: expected an object, got {type(value).__name__}")
    return value


@dataclass(frozen=True, slots=True)
class ActivitySample:
    """Foreground-app category and input idle time; never a title or process name."""

    t_mono: float
    category: AppCategory
    idle_s: float
    schema_version: int = SCHEMA_VERSION

    KEYS: ClassVar[frozenset[str]] = frozenset({"t_mono", "category", "idle_s", "schema_version"})

    def __post_init__(self) -> None:
        check_schema_version("schema_version", self.schema_version)
        check_number("t_mono", self.t_mono, 0.0, _T_MAX)
        if not isinstance(self.category, AppCategory):
            raise SchemaError("category: expected an AppCategory")
        check_number("idle_s", self.idle_s, 0.0, _T_MAX)

    def to_dict(self) -> dict[str, JSONValue]:
        return {
            "t_mono": self.t_mono,
            "category": self.category.value,
            "idle_s": self.idle_s,
            "schema_version": self.schema_version,
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, object]) -> ActivitySample:
        d = check_mapping("activity sample", d, cls.KEYS)
        check_schema_version("schema_version", d["schema_version"])
        raw = d["category"]
        allowed = [c.value for c in AppCategory]
        if not isinstance(raw, str) or raw not in allowed:
            raise SchemaError(f"category: must be one of {allowed}, got {raw!r}")
        category = AppCategory(raw)
        return cls(
            t_mono=check_number("t_mono", d["t_mono"], 0.0, _T_MAX),
            category=category,
            idle_s=check_number("idle_s", d["idle_s"], 0.0, _T_MAX),
        )
