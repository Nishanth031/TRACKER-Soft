"""Turns raw perception signals into a per-reason verdict for the state machine.

Each reason is NONE, PENDING (raw condition true for the drift onset time) or
CONFIRMED (true for its own hold time). Clearing is debounced so brief flicker
does not bounce states. Frames timestamped by the worker are used only for
ordering and staleness; every duration is measured against the ``now`` passed
to ``evaluate``.
"""

from __future__ import annotations

from collections import deque

from focus_tracker.core.calibration import Calibration
from focus_tracker.core.config import Config, Thresholds
from focus_tracker.core.debounce import HoldDebouncer, KOfNSampler
from focus_tracker.core.model import ConditionLevel, Conditions, Reason
from focus_tracker.core.signals import ActivitySample, AppCategory, SignalFrame

_CAMERA_REASONS = (
    Reason.ABSENT,
    Reason.PHONE,
    Reason.LOOKING_AWAY,
    Reason.LOOKING_DOWN,
    Reason.DROWSY,
)


class _HeldCondition:
    """A debounced raw condition that confirms after being true for ``hold_s``.

    The confirmation clock starts when the raw run that switched the condition
    on began, and survives flicker shorter than the clear time, so a confirmed
    condition is not demoted to pending by one dropped frame.
    """

    def __init__(self, onset_s: float, clear_s: float, hold_s: float) -> None:
        self._debounce = HoldDebouncer(onset_s, clear_s)
        self._hold_s = hold_s
        self._since: float | None = None

    def update(self, raw: bool, now: float) -> ConditionLevel:
        if not self._debounce.update(raw, now):
            self._since = None
            return ConditionLevel.NONE
        if self._since is None:
            self._since = now - self._debounce.held_for(now)
        if now - self._since >= self._hold_s:
            return ConditionLevel.CONFIRMED
        return ConditionLevel.PENDING

    def reset(self) -> None:
        self._debounce.reset()
        self._since = None


class ConditionEvaluator:
    """Combines the latest frame and activity sample into ``Conditions``."""

    def __init__(self, config: Config, calibration: Calibration) -> None:
        self._cal = calibration
        self._th: Thresholds = config.effective_thresholds(calibration)
        self._reading_mode = False
        self._frame: SignalFrame | None = None
        self._activity: ActivitySample | None = None
        self._last_frame_t: float | None = None
        self._perclos: deque[tuple[float, bool]] = deque()
        self._perclos_closed = 0
        self._build_trackers()

    def _build_trackers(self) -> None:
        th = self._th
        self._held = {
            Reason.ABSENT: _HeldCondition(th.drift_onset_s, th.clear_s, th.absent_s),
            Reason.APP: _HeldCondition(th.drift_onset_s, th.clear_s, th.app_s),
            Reason.LOOKING_AWAY: _HeldCondition(th.drift_onset_s, th.clear_s, th.looking_away_s),
            Reason.LOOKING_DOWN: _HeldCondition(th.drift_onset_s, th.clear_s, th.looking_down_s),
        }
        self._phone_sampler = KOfNSampler(th.phone_k, th.phone_n)
        self._phone_confirmed = HoldDebouncer(0.0, th.clear_s)
        self._phone_pending = HoldDebouncer(0.0, th.clear_s)
        self._drowsy = HoldDebouncer(0.0, th.clear_s)

    def set_reading_mode(self, enabled: bool) -> None:
        """Reading looks like looking down, so that one reason is suppressed and cleared."""
        self._reading_mode = enabled
        if enabled:
            self._held[Reason.LOOKING_DOWN].reset()

    def on_signal(self, frame: SignalFrame) -> None:
        last = self._last_frame_t
        if last is not None and frame.t_mono < last:
            return
        if last is not None and frame.t_mono - last > self._th.stale_after_s:
            self._reset_camera()
        self._frame = frame
        self._last_frame_t = frame.t_mono
        if frame.phone_ran:
            self._phone_sampler.add(self._phone_seen(frame))
        if self._face_ok(frame) and frame.ear is not None:
            closed = frame.ear < self._th.ear_closed_ratio * self._cal.ear_baseline
            self._perclos.append((frame.t_mono, closed))
            self._perclos_closed += closed
        self._trim_perclos(frame.t_mono)

    def on_activity(self, sample: ActivitySample) -> None:
        self._activity = sample

    def evaluate(self, now: float) -> Conditions:
        th = self._th
        last, frame = self._last_frame_t, self._frame
        stale = last is None or frame is None or now - last > th.stale_after_s
        levels = dict.fromkeys(Reason, ConditionLevel.NONE)
        if stale or frame is None:
            self._reset_camera()
        else:
            self._evaluate_camera(frame, levels, now)
        app_raw = self._activity is not None and self._activity.category is AppCategory.DISTRACTING
        levels[Reason.APP] = self._held[Reason.APP].update(app_raw, now)
        if stale and self._away_by_idle():
            levels[Reason.ABSENT] = ConditionLevel.CONFIRMED
        return Conditions(levels, stale)

    def reset(self) -> None:
        self._frame = None
        self._activity = None
        self._last_frame_t = None
        self._reset_camera()
        self._held[Reason.APP].reset()

    def _evaluate_camera(
        self, frame: SignalFrame, levels: dict[Reason, ConditionLevel], now: float
    ) -> None:
        th, cal = self._th, self._cal
        face_ok = self._face_ok(frame)
        yaw, pitch, iris = frame.yaw_deg, frame.pitch_deg, frame.iris_offset
        turned = yaw is not None and abs(yaw - cal.neutral_yaw_deg) > th.yaw_margin_deg
        eyes_off = iris is not None and abs(iris[0]) > th.iris_off_x
        down = pitch is not None and pitch < cal.neutral_pitch_deg - th.pitch_margin_deg

        levels[Reason.ABSENT] = self._held[Reason.ABSENT].update(not face_ok, now)
        levels[Reason.LOOKING_AWAY] = self._held[Reason.LOOKING_AWAY].update(
            face_ok and (turned or eyes_off), now
        )
        levels[Reason.LOOKING_DOWN] = self._held[Reason.LOOKING_DOWN].update(
            face_ok and down and not self._reading_mode, now
        )
        self._trim_perclos(now)
        drowsy = self._drowsy.update(self._perclos_exceeded(), now)
        levels[Reason.DROWSY] = ConditionLevel.CONFIRMED if drowsy else ConditionLevel.NONE
        hits = self._phone_sampler.hits()
        confirmed = self._phone_confirmed.update(hits >= th.phone_k, now)
        seen = self._phone_pending.update(hits >= 1, now)
        if confirmed:
            levels[Reason.PHONE] = ConditionLevel.CONFIRMED
        elif seen:
            levels[Reason.PHONE] = ConditionLevel.PENDING

    def _face_ok(self, frame: SignalFrame) -> bool:
        return frame.face_present and frame.face_confidence >= self._th.face_min_conf

    def _phone_seen(self, frame: SignalFrame) -> bool:
        th = self._th
        return any(
            box.confidence >= th.phone_min_conf and box.area >= th.phone_min_area
            for box in frame.phones
        )

    def _trim_perclos(self, now: float) -> None:
        cutoff = now - self._th.perclos_window_s
        while self._perclos and self._perclos[0][0] < cutoff:
            self._perclos_closed -= self._perclos.popleft()[1]

    def _perclos_exceeded(self) -> bool:
        if len(self._perclos) < 2:
            return False
        span = self._perclos[-1][0] - self._perclos[0][0]
        if span < self._th.perclos_min_data_s:
            return False
        return self._perclos_closed / len(self._perclos) >= self._th.perclos_drowsy

    def _away_by_idle(self) -> bool:
        """Camera gone and no input for ``idle_away_s`` means the user left."""
        idle_away = self._th.idle_away_s
        return idle_away > 0 and self._activity is not None and self._activity.idle_s >= idle_away

    def _reset_camera(self) -> None:
        for reason in _CAMERA_REASONS:
            if reason in self._held:
                self._held[reason].reset()
        self._phone_sampler.reset()
        self._phone_confirmed.reset()
        self._phone_pending.reset()
        self._drowsy.reset()
        self._perclos.clear()
        self._perclos_closed = 0
