"""End-of-session summary computed from the event list alone.

Only events are used, so the same function serves the live end screen, a stored
session and a replay. The feedback sentence states facts and nothing else: no
praise, no exclamation marks, no judgement of the person.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

from focus_tracker.core.model import Event, EventKind, Reason, State

_ACTIVE: Final = frozenset({State.FOCUSED, State.DRIFTING, State.DISTRACTED, State.AWAY})
_OFF_TASK: Final = frozenset({State.DRIFTING, State.DISTRACTED, State.AWAY})
TOP_REASONS: Final = 3

REASON_LABELS: Final[Mapping[Reason, str]] = MappingProxyType(
    {
        Reason.ABSENT: "being away from the desk",
        Reason.PHONE: "phone use",
        Reason.APP: "a distracting app",
        Reason.LOOKING_AWAY: "looking away from the screen",
        Reason.LOOKING_DOWN: "looking down",
        Reason.DROWSY: "signs of drowsiness",
    }
)


@dataclass(frozen=True, slots=True)
class ReasonTime:
    reason: Reason
    seconds: float


@dataclass(frozen=True, slots=True)
class SessionSummary:
    duration_s: float
    focused_s: float
    drift_count: int
    nudge_count: int
    time_per_state: Mapping[State, float]
    top_reasons: tuple[ReasonTime, ...]
    feedback: str

    @property
    def focused_minutes(self) -> float:
        return self.focused_s / 60.0


def summarise(events: Sequence[Event]) -> SessionSummary:
    """Summarise one session. A missing end event means the last event ends it."""
    ordered = sorted(events, key=lambda e: e.t)
    if not ordered:
        return _build(0.0, 0.0, 0, 0, dict.fromkeys(State, 0.0), {})
    start = next((e.t for e in ordered if e.kind is EventKind.SESSION_STARTED), ordered[0].t)
    end = next((e.t for e in reversed(ordered) if e.kind is EventKind.SESSION_ENDED), ordered[-1].t)

    per_state = dict.fromkeys(State, 0.0)
    per_reason: dict[Reason, float] = {}
    state, reason, since = State.IDLE, None, start
    drifts = nudges = 0

    def close(until: float) -> None:
        span = max(0.0, until - since)
        per_state[state] += span
        if reason is not None and state in _OFF_TASK:
            per_reason[reason] = per_reason.get(reason, 0.0) + span

    for event in ordered:
        if event.kind is EventKind.NUDGE:
            nudges += 1
        if event.kind is not EventKind.TRANSITION or event.to_state is None:
            continue
        if event.t < start or event.t > end:
            continue
        close(event.t)
        if event.from_state is State.FOCUSED and event.to_state in _OFF_TASK:
            drifts += 1
        state, reason, since = event.to_state, event.reason, event.t
    close(end)
    return _build(
        max(0.0, end - start), per_state[State.FOCUSED], drifts, nudges, per_state, per_reason
    )


def _build(
    duration: float,
    focused: float,
    drifts: int,
    nudges: int,
    per_state: dict[State, float],
    per_reason: dict[Reason, float],
) -> SessionSummary:
    ranked = sorted(per_reason.items(), key=lambda item: (-item[1], list(Reason).index(item[0])))
    top = tuple(ReasonTime(r, s) for r, s in ranked[:TOP_REASONS] if s > 0)
    active = sum(per_state[s] for s in _ACTIVE)
    return SessionSummary(
        duration_s=duration,
        focused_s=focused,
        drift_count=drifts,
        nudge_count=nudges,
        time_per_state=MappingProxyType(dict(per_state)),
        top_reasons=top,
        feedback=_feedback(focused, active, drifts, top),
    )


def _feedback(focused: float, active: float, drifts: int, top: tuple[ReasonTime, ...]) -> str:
    if active < 1.0:
        return "No active session time was recorded."
    base = f"Focused for {focused / 60:.1f} of {active / 60:.1f} active minutes"
    if drifts == 0:
        return f"{base}, with no drifts."
    plural = "drift" if drifts == 1 else "drifts"
    if not top:
        return f"{base}, with {drifts} {plural}."
    return f"{base}, with {drifts} {plural}; the largest cause was {REASON_LABELS[top[0].reason]}."
