"""Nudge policy: decides when a transition becomes a nudge and when it is held back.

Nudges fire on the rising edge into DISTRACTED, never while the user stays
there, then escalate on continuous time. Every nudge is gated so the app cannot
nag: quiet hours, a per-reason cooldown and a global minimum gap. Nothing here
involves sound.

Escalation (NOTIFY, PROMPT) is measured from entering DISTRACTED and is exempt
from the cooldown and gap, since it continues a nudge already allowed; quiet
hours still apply to it.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from focus_tracker.core.clock import WallClock
from focus_tracker.core.config import PolicyConfig, QuietHours
from focus_tracker.core.model import Event, EventKind, Level, Reason, State

DETAIL_QUIET: Final = "quiet_hours"
DETAIL_COOLDOWN: Final = "cooldown"
DETAIL_MIN_GAP: Final = "min_gap"
DETAIL_BREAK_SUGGESTION: Final = "break_suggestion"
DETAIL_REASON_CHANGED: Final = "reason_changed"


class NudgePolicy:
    def __init__(self, config: PolicyConfig, quiet: QuietHours, wall: WallClock) -> None:
        self._cfg = config
        self._quiet = quiet
        self._wall = wall
        self._last_by_reason: dict[Reason, float] = {}
        self._last_any: float | None = None
        self._since: float | None = None
        self._level: Level | None = None
        self._nudged_reason: Reason | None = None

    def on_events(self, events: Sequence[Event], state: State, now: float) -> list[Event]:
        """React to machine events; returns the nudge events they cause."""
        out: list[Event] = []
        for event in events:
            if event.kind is EventKind.SESSION_ENDED:
                self._reset_all()
            elif event.kind is EventKind.TRANSITION:
                if event.from_state is State.DISTRACTED:
                    self._reset_episode()
                if event.to_state is State.DISTRACTED and event.reason is not None:
                    out.extend(self._enter_distracted(event.reason, event.t))
        if state is not State.DISTRACTED:
            self._reset_episode()
        return out

    def tick(self, state: State, reason: Reason | None, now: float) -> list[Event]:
        """Escalate a continuing DISTRACTED episode; DROWSY never escalates."""
        if state is not State.DISTRACTED or self._since is None or reason is None:
            return []
        if reason is Reason.DROWSY:
            return []
        elapsed = now - self._since
        if self._cfg.prompt_enabled and elapsed >= self._cfg.prompt_after_s:
            target = Level.PROMPT
        elif elapsed >= self._cfg.notify_after_s:
            target = Level.NOTIFY
        else:
            return []
        if self._level is not None and self._level >= target:
            return []
        self._level = target
        detail = None
        if reason is not self._nudged_reason:
            detail = DETAIL_REASON_CHANGED
            self._nudged_reason = reason
        if self._quiet.contains(self._wall.local_time()):
            return [self._suppressed(now, reason, target, DETAIL_QUIET)]
        self._record(reason, now)
        return [Event(now, EventKind.NUDGE, reason=reason, level=target, detail=detail)]

    def _enter_distracted(self, reason: Reason, now: float) -> list[Event]:
        level = Level.CUE
        self._level = level
        self._nudged_reason = reason
        self._since = now
        if self._quiet.contains(self._wall.local_time()):
            return [self._held_back(now, reason, DETAIL_QUIET)]
        cooldown = self._cfg.drowsy_cooldown_s if reason is Reason.DROWSY else self._cfg.cooldown_s
        last = self._last_by_reason.get(reason)
        if last is not None and now - last < cooldown:
            return [self._held_back(now, reason, DETAIL_COOLDOWN)]
        if self._last_any is not None and now - self._last_any < self._cfg.min_gap_s:
            return [self._held_back(now, reason, DETAIL_MIN_GAP)]
        self._record(reason, now)
        detail = DETAIL_BREAK_SUGGESTION if reason is Reason.DROWSY else None
        return [Event(now, EventKind.NUDGE, reason=reason, level=level, detail=detail)]

    def _held_back(self, now: float, reason: Reason, why: str) -> Event:
        """Suppress the opening cue and the whole episode's escalation with it.

        Escalating an episode whose first cue was held back would sidestep the
        cooldown the user relies on to not be nagged.
        """
        self._since = None
        return self._suppressed(now, reason, Level.CUE, why)

    def _record(self, reason: Reason, now: float) -> None:
        self._last_by_reason[reason] = now
        self._last_any = now

    @staticmethod
    def _suppressed(now: float, reason: Reason, level: Level, why: str) -> Event:
        return Event(now, EventKind.NUDGE_SUPPRESSED, reason=reason, level=level, detail=why)

    def _reset_episode(self) -> None:
        self._since = None
        self._level = None
        self._nudged_reason = None

    def _reset_all(self) -> None:
        self._reset_episode()
        self._last_by_reason.clear()
        self._last_any = None
