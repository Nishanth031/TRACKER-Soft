"""Maps a process name or window title to an ``AppCategory`` using the user's list.

First matching rule wins, so the user controls precedence by ordering. Process rules
compare the whole basename, ignoring case and a trailing ``.exe``; title rules look for
a case-insensitive substring. Nothing here stores or returns the input text.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from focus_tracker.core.signals import AppCategory


def _normalise_process(name: str) -> str:
    return name.strip().casefold().removesuffix(".exe")


@dataclass(frozen=True, slots=True)
class AppRule:
    """One entry of the user's app list."""

    pattern: str
    category: AppCategory
    match: Literal["process", "title"] = "process"

    def __post_init__(self) -> None:
        if not self.pattern.strip():
            raise ValueError("rule pattern must not be empty")
        if self.category is AppCategory.UNAVAILABLE:
            raise ValueError("a rule cannot assign the 'unavailable' category")
        if self.match not in ("process", "title"):
            raise ValueError(f"rule match must be 'process' or 'title', got {self.match!r}")


class CategoryClassifier:
    """Applies an ordered rule list; anything unmatched is ``UNKNOWN``."""

    def __init__(self, rules: Iterable[AppRule] = ()) -> None:
        self._rules = tuple(rules)

    @property
    def needs_title(self) -> bool:
        """True when a rule matches on titles, so the probe must read them."""
        return any(rule.match == "title" for rule in self._rules)

    def classify(self, process: str, title: str | None = None) -> AppCategory:
        proc = _normalise_process(process)
        folded_title = title.casefold() if title is not None else None
        for rule in self._rules:
            if rule.match == "process":
                if proc == _normalise_process(rule.pattern):
                    return rule.category
            elif folded_title is not None and rule.pattern.strip().casefold() in folded_title:
                return rule.category
        return AppCategory.UNKNOWN
