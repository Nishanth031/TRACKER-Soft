"""The classifier and the category-only watcher, driven by a scripted probe."""

from __future__ import annotations

import logging

import pytest

from focus_tracker.core.signals import AppCategory
from focus_tracker.platform.classifier import AppRule, CategoryClassifier
from focus_tracker.platform.errors import (
    NoForegroundWindowError,
    ProcessAccessError,
    WindowQueryError,
)
from focus_tracker.platform.watcher import CategorizingWindowWatcher, RawForeground

SECRET_TITLE = "Quarterly figures - Notepad"  # noqa: S105


class ScriptedProbe:
    def __init__(self, result: RawForeground | Exception) -> None:
        self._result = result
        self.asked_for_title: list[bool] = []

    def query(self, want_title: bool) -> RawForeground:
        self.asked_for_title.append(want_title)
        if isinstance(self._result, Exception):
            raise self._result
        return self._result


RULES = [
    AppRule("code", AppCategory.STUDY),
    AppRule("discord.exe", AppCategory.DISTRACTING),
]


def test_process_rules_ignore_case_and_exe_suffix() -> None:
    classifier = CategoryClassifier(RULES)
    assert classifier.classify("CODE.EXE") is AppCategory.STUDY
    assert classifier.classify("Discord") is AppCategory.DISTRACTING


def test_process_rules_match_the_whole_name_not_a_substring() -> None:
    assert CategoryClassifier(RULES).classify("codeblocks.exe") is AppCategory.UNKNOWN


def test_unlisted_process_is_unknown() -> None:
    assert CategoryClassifier(RULES).classify("calc.exe") is AppCategory.UNKNOWN


def test_first_matching_rule_wins() -> None:
    rules = [AppRule("chrome", AppCategory.NEUTRAL), AppRule("chrome", AppCategory.STUDY)]
    assert CategoryClassifier(rules).classify("chrome.exe") is AppCategory.NEUTRAL


def test_title_rules_match_substrings_ignoring_case() -> None:
    rules = [AppRule("youtube", AppCategory.DISTRACTING, match="title")]
    classifier = CategoryClassifier(rules)
    assert classifier.needs_title
    assert classifier.classify("chrome.exe", "Funny Cats - YouTube") is AppCategory.DISTRACTING
    assert classifier.classify("chrome.exe", None) is AppCategory.UNKNOWN


def test_process_only_rules_do_not_need_titles() -> None:
    assert not CategoryClassifier(RULES).needs_title


@pytest.mark.parametrize(
    ("pattern", "category"),
    [("  ", AppCategory.STUDY), ("x", AppCategory.UNAVAILABLE)],
)
def test_invalid_rules_are_rejected(pattern: str, category: AppCategory) -> None:
    with pytest.raises(ValueError, match="rule"):
        AppRule(pattern, category)


def test_watcher_returns_only_the_category_by_default() -> None:
    probe = ScriptedProbe(RawForeground("code.exe", SECRET_TITLE))
    watcher = CategorizingWindowWatcher(probe, CategoryClassifier(RULES))
    observation = watcher.observe()
    assert observation.category is AppCategory.STUDY
    assert observation.title is None
    assert probe.asked_for_title == [False]


def test_watcher_returns_the_title_only_when_opted_in() -> None:
    probe = ScriptedProbe(RawForeground("code.exe", SECRET_TITLE))
    watcher = CategorizingWindowWatcher(probe, CategoryClassifier(RULES), include_title=True)
    assert watcher.observe().title == SECRET_TITLE
    assert probe.asked_for_title == [True]


def test_title_rules_read_the_title_but_do_not_leak_it() -> None:
    probe = ScriptedProbe(RawForeground("notepad.exe", SECRET_TITLE))
    classifier = CategoryClassifier([AppRule("figures", AppCategory.NEUTRAL, match="title")])
    observation = CategorizingWindowWatcher(probe, classifier).observe()
    assert observation.category is AppCategory.NEUTRAL
    assert observation.title is None
    assert probe.asked_for_title == [True]


def test_observation_repr_hides_the_title() -> None:
    probe = ScriptedProbe(RawForeground("code.exe", SECRET_TITLE))
    watcher = CategorizingWindowWatcher(probe, CategoryClassifier(RULES), include_title=True)
    assert SECRET_TITLE not in repr(watcher.observe())
    assert SECRET_TITLE not in repr(RawForeground("code.exe", SECRET_TITLE))


@pytest.mark.parametrize(
    "error",
    [NoForegroundWindowError("x"), ProcessAccessError("x"), WindowQueryError("x")],
)
def test_query_failures_degrade_to_unknown_and_log_only_the_type(
    error: WindowQueryError, caplog: pytest.LogCaptureFixture
) -> None:
    watcher = CategorizingWindowWatcher(ScriptedProbe(error), CategoryClassifier(RULES))
    with caplog.at_level(logging.DEBUG):
        assert watcher.observe().category is AppCategory.UNKNOWN
    assert type(error).__name__ in caplog.text
