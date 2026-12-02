"""Deterministic replay of scripted signals through the whole decision pipeline.

``Session`` wires evaluator, state machine and policy behind one ``feed`` and
``tick`` pair, so the live app and offline replay run the same code. Time comes
only from an injected clock; replay uses ``FakeClock`` and so never sleeps.
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Final, Protocol

from focus_tracker.core.calibration import Calibration
from focus_tracker.core.clock import Clock, FakeClock, WallClock
from focus_tracker.core.conditions import ConditionEvaluator
from focus_tracker.core.config import Config
from focus_tracker.core.model import Command, CommandKind, Event, EventKind, State
from focus_tracker.core.policy import NudgePolicy
from focus_tracker.core.signals import ActivitySample, AppCategory, PhoneBox, SignalFrame
from focus_tracker.core.state_machine import FocusStateMachine

type Item = SignalFrame | ActivitySample | Command

_RESETTING_FROM: Final = frozenset({State.IDLE, State.PAUSED, State.BREAK})
_FACE_CONFIDENCE: Final = 0.95
_PHONE_BOX: Final = PhoneBox(x=0.4, y=0.4, w=0.2, h=0.2, confidence=0.9)
_ACTIVITY_HZ: Final = 1.0
_EPS: Final = 1e-9


class SignalSource(Protocol):
    def items(self) -> Iterator[tuple[float, Item]]:
        """Timestamped inputs in non-decreasing time order."""
        ...


class Session:
    """One focus session's decision pipeline, driven by ``feed`` and ``tick``."""

    def __init__(
        self, config: Config, calibration: Calibration, clock: Clock, wall: WallClock
    ) -> None:
        self._clock = clock
        self._evaluator = ConditionEvaluator(config, calibration)
        self._machine = FocusStateMachine(config)
        self._policy = NudgePolicy(config.policy, config.quiet_hours, wall)

    @property
    def state(self) -> State:
        return self._machine.state

    def feed(self, item: Item) -> list[Event]:
        """Deliver one input. Only commands can produce events."""
        if isinstance(item, SignalFrame):
            self._evaluator.on_signal(item)
            return []
        if isinstance(item, ActivitySample):
            self._evaluator.on_activity(item)
            return []
        if item.kind is CommandKind.SET_READING_MODE:
            self._evaluator.set_reading_mode(bool(item.enabled))
        now = self._clock.now()
        return self._settle(self._machine.command(item, now), now)

    def tick(self) -> list[Event]:
        """Evaluate conditions, step the machine, then let the policy escalate."""
        now = self._clock.now()
        events = self._machine.step(self._evaluator.evaluate(now), now)
        events = self._settle(events, now)
        return events + self._policy.tick(self._machine.state, self._machine.reason, now)

    def _settle(self, events: list[Event], now: float) -> list[Event]:
        """Reset stale evidence when a session or a pause or break begins or ends.

        Conditions must re-accumulate from zero after a gap, otherwise the time
        spent paused would count towards confirming a reason.
        """
        for event in events:
            if event.kind is EventKind.TRANSITION and (
                event.from_state in _RESETTING_FROM or event.to_state is State.IDLE
            ):
                self._evaluator.reset()
        return events + self._policy.on_events(events, self._machine.state, now)


class ScriptedSource:
    def __init__(self, script: Sequence[tuple[float, Item]]) -> None:
        times = [t for t, _ in script]
        if any(b < a for a, b in pairwise(times)):
            raise ValueError("script times must be non-decreasing")
        self._script = tuple(script)

    def items(self) -> Iterator[tuple[float, Item]]:
        return iter(self._script)

    @classmethod
    def from_segments(
        cls, segments: Sequence[Segment], frame_hz: float = 10.0, phone_hz: float = 2.0
    ) -> ScriptedSource:
        """Expand segments into frames at ``frame_hz``, phone model runs at ``phone_hz``
        and activity samples at 1 Hz, so scenarios read as prose.
        """
        phone_every = max(1, round(frame_hz / phone_hz))
        script: list[tuple[float, Item]] = []
        start = 0.0
        seq = 0
        for seg in segments:
            if not seg.stalled:
                for i in range(round(seg.duration_s * frame_hz)):
                    t = start + i / frame_hz
                    script.append((t, _frame(seg, seq, t, seq % phone_every == 0)))
                    seq += 1
            for i in range(math.ceil(seg.duration_s * _ACTIVITY_HZ)):
                t = start + i / _ACTIVITY_HZ
                script.append((t, ActivitySample(t, seg.category, seg.idle_s)))
            start += seg.duration_s
        script.sort(key=lambda entry: entry[0])
        return cls(script)


@dataclass(frozen=True, slots=True)
class Segment:
    """A stretch of constant behaviour. ``stalled`` models a worker that sends no frames."""

    duration_s: float
    face: bool = True
    yaw: float = 0.0
    pitch: float = 0.0
    ear: float = 0.3
    phone: bool = False
    category: AppCategory = AppCategory.STUDY
    idle_s: float = 0.0
    stalled: bool = False


def _frame(seg: Segment, seq: int, t: float, phone_ran: bool) -> SignalFrame:
    return SignalFrame(
        seq=seq,
        t_mono=t,
        face_present=seg.face,
        face_confidence=_FACE_CONFIDENCE if seg.face else 0.0,
        yaw_deg=seg.yaw if seg.face else None,
        pitch_deg=seg.pitch if seg.face else None,
        roll_deg=0.0 if seg.face else None,
        ear=seg.ear if seg.face else None,
        iris_offset=(0.0, 0.0) if seg.face else None,
        phone_ran=phone_ran,
        phones=(_PHONE_BOX,) if phone_ran and seg.phone else (),
        timings=(),
    )


def run_replay(
    source: SignalSource,
    config: Config,
    calibration: Calibration,
    tick_hz: float = 10.0,
    wall: WallClock | None = None,
) -> list[Event]:
    """Run ``source`` through a fresh session and return every event in order.

    Ticks fall on a fixed grid. An item at time ``t`` is delivered after all
    ticks strictly before ``t`` and before the tick at ``t``, so a command is
    visible to the tick of the same instant.
    """
    if not math.isfinite(tick_hz) or tick_hz <= 0:
        raise ValueError(f"tick_hz must be finite and > 0, got {tick_hz!r}")
    clock = FakeClock()
    session = Session(config, calibration, clock, wall if wall is not None else clock)
    events: list[Event] = []
    index = 0

    def run_ticks(before: float, inclusive: bool) -> None:
        nonlocal index
        limit = before + _EPS if inclusive else before - _EPS
        while (t := index / tick_hz) <= limit:
            clock.advance(max(0.0, t - clock.now()))
            events.extend(session.tick())
            index += 1

    last = 0.0
    for t, item in source.items():
        run_ticks(t, inclusive=False)
        clock.advance(max(0.0, t - clock.now()))
        events.extend(session.feed(item))
        last = t
    run_ticks(last, inclusive=True)
    return events
