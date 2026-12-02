"""Specification of the shared model types."""

from __future__ import annotations

import pytest

from focus_tracker.core.model import (
    Command,
    CommandKind,
    ConditionLevel,
    Conditions,
    Level,
    Reason,
)


def conditions(**levels: ConditionLevel) -> Conditions:
    base = {r: ConditionLevel.NONE for r in Reason}
    base.update({Reason(k): v for k, v in levels.items()})
    return Conditions(base, stale=False)


def test_reason_declaration_order_is_priority() -> None:
    assert list(Reason) == [
        Reason.ABSENT,
        Reason.PHONE,
        Reason.APP,
        Reason.LOOKING_AWAY,
        Reason.LOOKING_DOWN,
        Reason.DROWSY,
    ]


def test_levels_are_ordered() -> None:
    assert ConditionLevel.NONE < ConditionLevel.PENDING < ConditionLevel.CONFIRMED
    assert Level.CUE < Level.NOTIFY < Level.PROMPT


def test_top_returns_highest_priority_reason_at_the_level() -> None:
    c = conditions(app=ConditionLevel.CONFIRMED, looking_away=ConditionLevel.CONFIRMED)
    assert c.top(ConditionLevel.CONFIRMED) is Reason.APP


def test_top_respects_the_minimum_level() -> None:
    c = conditions(phone=ConditionLevel.PENDING)
    assert c.top(ConditionLevel.CONFIRMED) is None
    assert c.top(ConditionLevel.PENDING) is Reason.PHONE


def test_top_skips_excluded_reasons() -> None:
    c = conditions(absent=ConditionLevel.CONFIRMED, drowsy=ConditionLevel.CONFIRMED)
    assert c.top(ConditionLevel.CONFIRMED, frozenset({Reason.ABSENT})) is Reason.DROWSY


def test_top_is_none_when_everything_is_clear() -> None:
    assert Conditions.none().top(ConditionLevel.PENDING) is None


def test_conditions_require_every_reason() -> None:
    with pytest.raises(ValueError, match="phone"):
        Conditions({Reason.ABSENT: ConditionLevel.NONE}, stale=False)


def test_conditions_levels_are_read_only_copies() -> None:
    source = {r: ConditionLevel.NONE for r in Reason}
    c = Conditions(source, stale=False)
    source[Reason.PHONE] = ConditionLevel.CONFIRMED
    assert c.levels[Reason.PHONE] is ConditionLevel.NONE
    with pytest.raises(TypeError):
        c.levels[Reason.PHONE] = ConditionLevel.CONFIRMED  # type: ignore[index]


@pytest.mark.parametrize("duration", [0.0, -1.0, float("inf"), float("nan")])
def test_command_rejects_bad_durations(duration: float) -> None:
    with pytest.raises(ValueError, match="duration_s"):
        Command(CommandKind.BREAK, duration_s=duration)


def test_reading_mode_command_needs_a_flag() -> None:
    with pytest.raises(ValueError, match="enabled"):
        Command(CommandKind.SET_READING_MODE)
    assert Command(CommandKind.SET_READING_MODE, enabled=False).enabled is False
