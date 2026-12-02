"""Composition root for the desktop app: builds the real parts and injects them.

Only this module knows about concrete storage and the worker handle. Every other
UI module receives its collaborators, which is what lets tests swap in fakes.
Without ``--source-spec`` no worker is started and the camera stays off; the
session then runs on an idle source, which keeps the shell usable before the
live camera source lands.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from typing import Final

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from focus_tracker.core.calibration import Calibration
from focus_tracker.core.clock import MonotonicClock, SystemWallClock
from focus_tracker.core.config import Config, default_config
from focus_tracker.core.replay import Session
from focus_tracker.core.signals import SignalFrame
from focus_tracker.platform.interfaces import Notifier
from focus_tracker.storage import ExportFormat, Repository, write_export
from focus_tracker.ui.controller import SessionController
from focus_tracker.ui.screens import HistoryPage, SettingsPage, SettingsValues, Tier
from focus_tracker.ui.source import FrameSource, HandleLike, WorkerSource
from focus_tracker.ui.theme import apply_theme
from focus_tracker.ui.tokens import PALETTES, ThemeName
from focus_tracker.ui.window import MainWindow

EXIT_OK: Final = 0
EXIT_USAGE: Final = 2
DEFAULT_APPS: Final = ("discord", "steam", "youtube", "netflix")


class IdleSource:
    """A source with no camera: never active, never yields a frame."""

    active = False
    failed = False

    def start(self) -> None:
        return None

    def stop(self) -> None:
        return None

    def poll(self) -> list[SignalFrame]:
        return []


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="focus-tracker-ui")
    parser.add_argument("--theme", choices=["system", *ThemeName], default="system")
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--models-dir", default="models")
    parser.add_argument("--source-spec", default=None, help="worker source spec as JSON")
    return parser


def _source(models_dir: str, spec_json: str | None) -> FrameSource:
    if spec_json is None:
        return IdleSource()
    spec = json.loads(spec_json)
    if not isinstance(spec, dict):
        raise ValueError("--source-spec must be a JSON object")

    def make_handle() -> HandleLike:
        from focus_tracker.worker.handle import WorkerHandle

        return WorkerHandle(models_dir, spec)

    return WorkerSource(make_handle)


def _theme(choice: str) -> ThemeName:
    if choice != "system":
        return ThemeName(choice)
    scheme = QGuiApplication.styleHints().colorScheme()
    return ThemeName.DARK if scheme == Qt.ColorScheme.Dark else ThemeName.LIGHT


def _initial_settings(config: Config) -> SettingsValues:
    t = config.thresholds
    return SettingsValues(
        distracting_apps=DEFAULT_APPS,
        thresholds_s={
            "absent_s": round(t.absent_s),
            "looking_away_s": round(t.looking_away_s),
            "looking_down_s": round(t.looking_down_s),
            "app_s": round(t.app_s),
        },
        tier=Tier.AUTO,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the desktop app until its window closes. Returns a process exit code."""
    try:
        args = _parser().parse_args(list(argv) if argv is not None else sys.argv[1:])
        source = _source(args.models_dir, args.source_spec)
    except (SystemExit, ValueError):
        return EXIT_USAGE

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication.instance() or QApplication([sys.argv[0]])
    if not isinstance(app, QApplication):
        return EXIT_USAGE
    palette = PALETTES[_theme(args.theme)]
    apply_theme(app, palette)

    config = default_config()
    clock = MonotonicClock()
    repo = Repository.open(args.data_dir)

    def make_session() -> Session:
        return Session(config, Calibration.uncalibrated(), clock, SystemWallClock())

    def make_controller(notifier: Notifier) -> SessionController:
        return SessionController(make_session, repo, source, notifier, clock)

    def export(path: str) -> None:
        fmt = ExportFormat.CSV if path.lower().endswith(".csv") else ExportFormat.JSON
        write_export(repo.snapshot(), fmt, path)

    history = HistoryPage(lambda: repo.snapshot().sessions)
    settings = SettingsPage(_initial_settings(config), export, repo.delete_all)
    window = MainWindow(make_controller, palette, history, settings)
    window.show()
    try:
        return app.exec()
    finally:
        window.controller.stop()
        repo.close()
