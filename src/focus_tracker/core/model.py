"""Shared vocabulary between condition evaluation, the state machine and the policy.

Keeping these types in one small module lets the perception side and the
decision side be built and tested independently against the same contract.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from enum import IntEnum, StrEnum
from types import MappingProxyType


class State(StrEnum):
    IDLE = "idle"
    FOCUSED = "focused"
    DRIFTING = "drifting"
    DISTRACTED = "distracted"
    AWAY = "away"
    PAUSED = "paused"
    BREAK = "break"


class Reason(StrEnum):
    """Why the user is not focused. Declaration order is priority, highest first."""

    ABSENT = "absent"
    PHONE = "phone"
    APP = "app"
    LOOKING_AWAY = "looking_away"
    LOOKING_DOWN = "looking_down"
    DROWSY = "drowsy"


class ConditionLevel(IntEnum):
    NONE = 0
    PENDING = 1
    CONFIRMED = 2


class Level(IntEnum):
    """Nudge intensity. No level involves sound."""

    CUE = 1
    NOTIFY = 2
    PROMPT = 3


@dataclass(frozen=True, slots=True)
class Conditions:
    """Per-tick verdict of the evaluator: a level for every reason plus staleness."""

    levels: Mapping[Reason, ConditionLevel]
    stale: bool

    def __post_init__(self) -> None:
        missing = [r.value for r in Reason if r not in self.levels]
        if missing:
            raise ValueError(f"Conditions.levels is missing reason(s): {missing}")
        object.__setattr__(self, "levels", MappingProxyType(dict(self.levels)))

    @classmethod
    def none(cls, stale: bool = False) -> Conditions:
        """All reasons clear."""
        return cls({r: ConditionLevel.NONE for r in Reason}, stale)

    def top(
        self, at_least: ConditionLevel, exclude: frozenset[Reason] = frozenset()
    ) -> Reason | None:
        """Highest-priority reason at or above ``at_least``, skipping ``exclude``."""
        for reason in Reason:
            if reason not in exclude and self.levels[reason] >= at_least:
                return reason
        return None


class EventKind(StrEnum):
    TRANSITION = "transition"
    NUDGE = "nudge"
    NUDGE_SUPPRESSED = "nudge_suppressed"
    SESSION_STARTED = "session_started"
    SESSION_ENDED = "session_ended"


@dataclass(frozen=True, slots=True)
class Event:
    """Something that happened at time ``t``. ``detail`` is from a fixed vocabulary."""

    t: float
    kind: EventKind
    from_state: State | None = None
    to_state: State | None = None
    reason: Reason | None = None
    level: Level | None = None
    detail: str | None = None


class CommandKind(StrEnum):
    START = "start"
    STOP = "stop"
    PAUSE = "pause"
    RESUME = "resume"
    BREAK = "break"
    END_BREAK = "end_break"
    SET_READING_MODE = "set_reading_mode"


@dataclass(frozen=True, slots=True)
class Command:
    kind: CommandKind
    duration_s: float | None = None
    enabled: bool | None = None

    def __post_init__(self) -> None:
        if self.duration_s is not None and not (
            math.isfinite(self.duration_s) and self.duration_s > 0
        ):
            raise ValueError(f"duration_s must be finite and > 0, got {self.duration_s!r}")
        if self.kind is CommandKind.SET_READING_MODE and self.enabled is None:
            raise ValueError("SET_READING_MODE requires enabled=True or enabled=False")
