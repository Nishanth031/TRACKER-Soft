"""Specifications for the offline evaluation harness."""

from __future__ import annotations

from pathlib import Path

import pytest

from focus_tracker.eval import (
    EvalError,
    LabelSegment,
    format_markdown,
    run_eval,
    score,
)

FIXTURES = Path(__file__).parent.parent / "fixtures" / "eval"
LABELS = str(FIXTURES / "synthetic_labels.toml")
PREDICTIONS = str(FIXTURES / "synthetic_predictions.toml")


def test_a_perfect_prediction_scores_one_everywhere() -> None:
    segs = [LabelSegment("focused", 0, 10), LabelSegment("away", 10, 20)]
    report = score(segs, [(0, "focused"), (10, "away")], [])
    assert [(c.precision, c.recall) for c in report.classes[:1]] == [(1.0, 1.0)]
    assert report.classes[2].f1 == 1.0
    assert report.latencies[0].latency_s == 0.0


def test_classes_without_samples_report_undefined_not_zero() -> None:
    report = score([LabelSegment("focused", 0, 10)], [(0, "focused")], [])
    distracted = report.classes[1]
    assert distracted.precision is None and distracted.recall is None and distracted.f1 is None


def test_recorded_predictions_give_known_confusion_and_latency() -> None:
    report = run_eval(LABELS, PREDICTIONS)
    assert report.labels == ("focused", "distracted", "away", "other")
    assert report.confusion[1] == (10, 30, 0, 0)
    assert report.confusion[2][2] == 20
    assert [o.latency_s for o in report.latencies] == [10.0, 40.0]
    assert [o.label for o in report.latencies] == ["distracted", "away"]


def test_only_nudges_during_focused_truth_are_false() -> None:
    report = run_eval(LABELS, PREDICTIONS)
    assert (report.nudges, report.false_nudges) == (2, 1)
    assert report.false_nudges_per_hour == pytest.approx(1 / (180 / 3600))


def test_a_missed_onset_is_reported_as_missed() -> None:
    segs = [LabelSegment("focused", 0, 10), LabelSegment("away", 10, 20)]
    report = score(segs, [(0, "focused")], [])
    assert report.latencies[0].latency_s is None
    assert "missed" in format_markdown(report)


def test_replay_through_the_real_pipeline_detects_both_onsets() -> None:
    report = run_eval(LABELS)
    assert all(o.latency_s is not None for o in report.latencies)
    assert report.classes[0].recall is not None and report.classes[0].recall > 0.7
    assert report.false_nudges == 0


def test_replay_is_deterministic() -> None:
    assert run_eval(LABELS) == run_eval(LABELS)


def test_markdown_has_all_sections() -> None:
    text = format_markdown(run_eval(LABELS, PREDICTIONS))
    for needle in ("| State |", "Confusion matrix", "Detection latency", "False nudges per hour"):
        assert needle in text


@pytest.mark.parametrize(
    "body",
    [
        "not toml [",
        "x = 1",
        '[[segment]]\nstate = "dancing"\nstart_s = 0\nend_s = 5',
        '[[segment]]\nstate = "focused"\nstart_s = 3\nend_s = 5',
        '[[segment]]\nstate = "focused"\nstart_s = 0\nend_s = 5\nbogus = 1',
        '[[segment]]\nstate = "focused"\nstart_s = 0\nend_s = 5\ncategory = "x"',
    ],
)
def test_malformed_labels_are_rejected(tmp_path: Path, body: str) -> None:
    path = tmp_path / "labels.toml"
    path.write_text(body, encoding="utf-8")
    with pytest.raises(EvalError):
        run_eval(str(path))


def test_missing_labels_file_is_an_eval_error(tmp_path: Path) -> None:
    with pytest.raises(EvalError):
        run_eval(str(tmp_path / "nope.toml"))


def test_non_positive_sample_rate_is_rejected() -> None:
    with pytest.raises(EvalError):
        run_eval(LABELS, sample_hz=0)
