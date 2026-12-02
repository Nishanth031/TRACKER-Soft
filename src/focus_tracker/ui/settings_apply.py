"""Turns the Settings page values into what new sessions and the worker consume.

Every ``SettingsValues`` field has one destination: the four thresholds replace the
matching ``Config.thresholds`` fields, the tier goes into the worker source spec, and
the distracting-apps list feeds the app classifier (it has no ``Config`` field).
Sessions copy the config when they are made, so a running session is unaffected.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Final

from focus_tracker.core.config import Config
from focus_tracker.storage.settings_store import StoredSettings
from focus_tracker.ui.screens import SettingsValues, Tier

WORKER_TIER: Final[dict[Tier, str]] = {
    Tier.AUTO: "auto",
    Tier.LOW: "eco",
    Tier.BALANCED: "balanced",
    Tier.HIGH: "high",
}


def apply_thresholds(config: Config, values: SettingsValues) -> Config:
    """A copy of ``config`` with the user's four hold times."""
    t, v = config.thresholds, values.thresholds_s
    thresholds = replace(
        t,
        absent_s=float(v.get("absent_s", t.absent_s)),
        looking_away_s=float(v.get("looking_away_s", t.looking_away_s)),
        looking_down_s=float(v.get("looking_down_s", t.looking_down_s)),
        app_s=float(v.get("app_s", t.app_s)),
    )
    return replace(config, thresholds=thresholds)


def to_stored(values: SettingsValues) -> StoredSettings:
    return StoredSettings(values.distracting_apps, dict(values.thresholds_s), values.tier.value)


def from_stored(stored: StoredSettings) -> SettingsValues:
    return SettingsValues(
        distracting_apps=stored.distracting_apps,
        thresholds_s=dict(stored.thresholds_s),
        tier=Tier(stored.tier),
    )
