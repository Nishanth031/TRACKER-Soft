"""Offline evaluation of the decision pipeline against labelled timelines.

A labels file holds ground-truth segments for one clip. Predictions come from
replaying the same segments' signal description through the real core
``Session`` (so thresholds under test are the shipped ones), or from a
recorded predictions file. Everything is pure stdlib: no frames are read here,
so the harness cannot leak footage and needs no vision dependency.
"""

from __future__ import annotations

import math
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from focus_tracker.core.calibration import Calibration
from focus_tracker.core.config import Config, default_config
from focus_tracker.core.model import Command, CommandKind, Event, EventKind, State
from focus_tracker.core.replay import Item, ScriptedSource, Segment, run_replay
from focus_tracker.core.signals import AppCategory

LABELS: Final = ("focused", "distracted", "away")
OTHER: Final = "other"
_PREDICTED: Final = {
    State.FOCUSED: "focused",
    State.DRIFTING: "focused",
    State.DISTRACTED: "distracted",
    State.AWAY: "away",
}
_SIGNAL_KEYS: Final = frozenset({"face", "yaw", "pitch", "ear", "phone", "category", "idle_s"})
_SEGMENT_KEYS: Final = _SIGNAL_KEYS | {"state", "start_s", "end_s", "stalled"}
_EPS: Final = 1e-9


class EvalError(ValueError):
    """Raised for a malformed labels or predictions file."""


@dataclass(frozen=True, slots=True)
class LabelSegment:
    state: str
    start_s: float
    end_s: float


@dataclass(frozen=True, slots=True)
class ClassMetrics:
    """Precision or recall is ``None`` when its denominator is zero, never a fake 0."""

    label: str
    support_s: float
    precision: float | None
    recall: float | None
    f1: float | None


@dataclass(frozen=True, slots=True)
class OnsetLatency:
    """Seconds from a labelled onset to the first matching prediction, ``None`` if missed."""

    label: str
    onset_s: float
    latency_s: float | None


@dataclass(frozen=True, slots=True)
class EvalReport:
    duration_s: float
    labels: tuple[str, ...]
    classes: tuple[ClassMetrics, ...]
    confusion: tuple[tuple[int, ...], ...]
    latencies: tuple[OnsetLatency, ...]
    nudges: int
    false_nudges: int
    focused_hours: float
    false_nudges_per_hour: float | None
    sample_hz: float


@dataclass(frozen=True, slots=True)
class _Labelled:
    segments: tuple[LabelSegment, ...]
    signals: tuple[Segment, ...]


def _number(table: Mapping[str, Any], key: str, default: float | None = None) -> float:
    value = table.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise EvalError(f"{key!r} must be a finite number, got {value!r}")
    return float(value)


def _parse_labels(text: str) -> _Labelled:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise EvalError(f"labels file is not valid TOML: {exc}") from exc
    rows = data.get("segment")
    if not isinstance(rows, list) or not rows:
        raise EvalError("labels file needs at least one [[segment]]")
    segments: list[LabelSegment] = []
    signals: list[Segment] = []
    cursor = 0.0
    for row in rows:
        unknown = set(row) - _SEGMENT_KEYS
        if unknown:
            raise EvalError(f"unknown segment key(s): {sorted(unknown)}")
        state = row.get("state")
        if state not in LABELS:
            raise EvalError(f"segment state must be one of {LABELS}, got {state!r}")
        start, end = _number(row, "start_s"), _number(row, "end_s")
        if abs(start - cursor) > _EPS or end <= start:
            raise EvalError(f"segments must be contiguous from 0 and non-empty (at {start}s)")
        cursor = end
        segments.append(LabelSegment(state, start, end))
        signals.append(_signal_segment(row, end - start))
    return _Labelled(tuple(segments), tuple(signals))


def _signal_segment(row: Mapping[str, Any], duration: float) -> Segment:
    try:
        category = AppCategory(row.get("category", AppCategory.STUDY.value))
    except ValueError as exc:
        raise EvalError(f"unknown app category {row.get('category')!r}") from exc
    return Segment(
        duration_s=duration,
        face=bool(row.get("face", True)),
        yaw=_number(row, "yaw", 0.0),
        pitch=_number(row, "pitch", 0.0),
        ear=_number(row, "ear", 0.3),
        phone=bool(row.get("phone", False)),
        category=category,
        idle_s=_number(row, "idle_s", 0.0),
        stalled=bool(row.get("stalled", False)),
    )


def _timeline_from_events(events: Sequence[Event]) -> tuple[list[tuple[float, str]], list[float]]:
    changes = [
        (e.t, _PREDICTED.get(e.to_state, OTHER))
        for e in events
        if e.kind is EventKind.TRANSITION and e.to_state is not None
    ]
    return changes, [e.t for e in events if e.kind is EventKind.NUDGE]


def _timeline_from_file(path: Path) -> tuple[list[tuple[float, str]], list[float]]:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise EvalError(f"predictions file is not valid TOML: {exc}") from exc
    changes: list[tuple[float, str]] = []
    for row in data.get("transition", []):
        state = row.get("state")
        if state not in (*LABELS, OTHER):
            raise EvalError(f"prediction state must be one of {(*LABELS, OTHER)}, got {state!r}")
        changes.append((_number(row, "t"), state))
    nudges = [_number(row, "t") for row in data.get("nudge", [])]
    changes.sort(key=lambda c: c[0])
    return changes, sorted(nudges)


def _state_at(changes: Sequence[tuple[float, str]], t: float) -> str:
    current = OTHER
    for when, state in changes:
        if when > t + _EPS:
            break
        current = state
    return current


def _truth_at(segments: Sequence[LabelSegment], t: float) -> str | None:
    for seg in segments:
        if seg.start_s <= t < seg.end_s:
            return seg.state
    return None


def _first_match(changes: Sequence[tuple[float, str]], seg: LabelSegment) -> float | None:
    """Earliest time in ``seg`` at which the prediction equals its label."""
    if _state_at(changes, seg.start_s) == seg.state:
        return seg.start_s
    for when, state in changes:
        if seg.start_s < when < seg.end_s and state == seg.state:
            return when
    return None


def _metrics(label: str, matrix: Sequence[Sequence[int]], index: int, dt: float) -> ClassMetrics:
    tp = matrix[index][index]
    actual = sum(matrix[index])
    predicted = sum(row[index] for row in matrix)
    precision = tp / predicted if predicted else None
    recall = tp / actual if actual else None
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision is not None and recall is not None and precision + recall > 0
        else None
    )
    return ClassMetrics(label, actual * dt, precision, recall, f1)


def score(
    segments: Sequence[LabelSegment],
    changes: Sequence[tuple[float, str]],
    nudge_times: Sequence[float],
    sample_hz: float = 1.0,
) -> EvalReport:
    """Compare a predicted timeline with ground truth.

    States are sampled on a ``sample_hz`` grid for precision, recall and the
    confusion matrix. Latency uses exact transition times, and a nudge counts as
    false when the truth at that instant is ``focused``.
    """
    if not math.isfinite(sample_hz) or sample_hz <= 0:
        raise EvalError(f"sample_hz must be finite and > 0, got {sample_hz!r}")
    duration = segments[-1].end_s
    columns = (*LABELS, OTHER)
    matrix = [[0] * len(columns) for _ in LABELS]
    for i in range(math.floor(duration * sample_hz - _EPS) + 1):
        t = i / sample_hz
        truth = _truth_at(segments, t)
        if truth is not None:
            matrix[LABELS.index(truth)][columns.index(_state_at(changes, t))] += 1
    dt = 1.0 / sample_hz
    classes = tuple(_metrics(label, matrix, i, dt) for i, label in enumerate(LABELS))
    latencies = tuple(
        OnsetLatency(
            seg.state,
            seg.start_s,
            None if (hit := _first_match(changes, seg)) is None else hit - seg.start_s,
        )
        for seg in segments
        if seg.state != "focused"
    )
    false_nudges = sum(1 for t in nudge_times if _truth_at(segments, t) == "focused")
    focused_s = sum(s.end_s - s.start_s for s in segments if s.state == "focused")
    hours = focused_s / 3600.0
    return EvalReport(
        duration_s=duration,
        labels=columns,
        classes=classes,
        confusion=tuple(tuple(row) for row in matrix),
        latencies=latencies,
        nudges=len(nudge_times),
        false_nudges=false_nudges,
        focused_hours=hours,
        false_nudges_per_hour=false_nudges / hours if hours > 0 else None,
        sample_hz=sample_hz,
    )


def run_eval(
    labels_path: str,
    predictions_path: str | None = None,
    config: Config | None = None,
    calibration: Calibration | None = None,
    sample_hz: float = 1.0,
) -> EvalReport:
    """Score one labelled clip.

    Without ``predictions_path`` the segments' signal fields are replayed through
    the real core pipeline using ``config`` (default shipped config) and
    ``calibration`` (default uncalibrated). With it, the recorded transitions and
    nudges are scored instead and the signal fields are ignored.
    """
    try:
        text = Path(labels_path).read_text(encoding="utf-8")
    except OSError as exc:
        raise EvalError(f"cannot read labels file: {exc}") from exc
    labelled = _parse_labels(text)
    if predictions_path is not None:
        changes, nudges = _timeline_from_file(Path(predictions_path))
    else:
        script: list[tuple[float, Item]] = [(0.0, Command(CommandKind.START))]
        script.extend(ScriptedSource.from_segments(labelled.signals).items())
        events = run_replay(
            ScriptedSource(script),
            config if config is not None else default_config(),
            calibration if calibration is not None else Calibration.uncalibrated(),
        )
        changes, nudges = _timeline_from_events(events)
    return score(labelled.segments, changes, nudges, sample_hz)


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def format_markdown(report: EvalReport) -> str:
    """Render the report as markdown tables. Undefined values print as ``n/a``."""
    lines = [
        f"Clip length {report.duration_s:.0f} s, sampled at {report.sample_hz:g} Hz.",
        "",
        "| State | Support (s) | Precision | Recall | F1 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    lines += [
        f"| {c.label} | {c.support_s:.0f} | {_pct(c.precision)} | {_pct(c.recall)} | {_pct(c.f1)} |"
        for c in report.classes
    ]
    lines += ["", "Confusion matrix (rows truth, columns predicted, samples):", ""]
    lines += ["| truth \\ predicted | " + " | ".join(report.labels) + " |"]
    lines += ["| --- | " + " | ".join("---:" for _ in report.labels) + " |"]
    lines += [
        f"| {c.label} | " + " | ".join(str(n) for n in row) + " |"
        for c, row in zip(report.classes, report.confusion, strict=True)
    ]
    lines += ["", "| Onset | At (s) | Detection latency (s) |", "| --- | ---: | ---: |"]
    lines += [
        f"| {o.label} | {o.onset_s:.0f} | "
        f"{'missed' if o.latency_s is None else f'{o.latency_s:.1f}'} |"
        for o in report.latencies
    ]
    rate = report.false_nudges_per_hour
    lines += [
        "",
        f"Nudges: {report.nudges} total, {report.false_nudges} during focused time "
        f"({report.focused_hours * 3600:.0f} s). False nudges per hour: "
        f"{'n/a' if rate is None else f'{rate:.1f}'}.",
    ]
    return "\n".join(lines) + "\n"
