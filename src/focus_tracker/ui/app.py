"""Composition root for the desktop app: builds the real parts and injects them.

Only this module knows about concrete storage and the worker handle. Every other
UI module receives its collaborators, which is what lets tests swap in fakes.
Without ``--source-spec`` the source is the default webcam behind a ``WorkerSource``.
Building it opens nothing: the worker, and with it the camera, starts only when a
session starts and is released on pause and stop.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from typing import Final

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from focus_tracker.core.calibration import Calibration
from focus_tracker.core.clock import MonotonicClock, SystemWallClock
from focus_tracker.core.config import Config, default_config
from focus_tracker.core.replay import Session
from focus_tracker.platform.factory import create_idle_watcher
from focus_tracker.platform.interfaces import Notifier
from focus_tracker.storage import ExportFormat, Repository, paths, write_export
from focus_tracker.storage.calibration_store import load_calibration
from focus_tracker.storage.errors import StorageError
from focus_tracker.storage.settings_store import load_settings, save_settings
from focus_tracker.ui import text
from focus_tracker.ui.activity import ActivityMonitor, real_window_factory
from focus_tracker.ui.controller import SessionController
from focus_tracker.ui.screens import (
    CalibrationWizard,
    HistoryPage,
    SettingsPage,
    SettingsValues,
    Tier,
)
from focus_tracker.ui.settings_apply import WORKER_TIER, apply_thresholds, from_stored, to_stored
from focus_tracker.ui.source import FrameSource, HandleLike, WorkerSource
from focus_tracker.ui.theme import apply_theme
from focus_tracker.ui.tokens import PALETTES, ThemeName
from focus_tracker.ui.window import MainWindow

EXIT_OK: Final = 0
EXIT_USAGE: Final = 2
DEFAULT_APPS: Final = ("discord", "steam", "youtube", "netflix")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="focus-tracker-ui")
    parser.add_argument("--theme", choices=["system", *ThemeName], default="system")
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--models-dir", default="models")
    parser.add_argument("--source-spec", default=None, help="worker source spec as JSON")
    parser.add_argument("--camera-index", type=int, default=0, help="webcam index when live")
    return parser


def _source(
    models_dir: str,
    spec_json: str | None,
    camera_index: int = 0,
    tier: Callable[[], str] = lambda: "auto",
) -> FrameSource:
    if spec_json is None:
        if camera_index < 0:
            raise ValueError("--camera-index must not be negative")
        spec: dict[str, str | int | float] = {
            "kind": "camera",
            "index": camera_index,
            "backend": "auto",
        }
    else:
        loaded = json.loads(spec_json)
        if not isinstance(loaded, dict):
            raise ValueError("--source-spec must be a JSON object")
        spec = loaded

    def make_handle() -> HandleLike:
        from focus_tracker.worker.handle import WorkerHandle

        return WorkerHandle(models_dir, {**spec, "tier": tier()})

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


def _load_settings(data_dir: str, config: Config) -> tuple[SettingsValues, str | None]:
    """The saved settings, or the defaults plus a one-line notice if the file is bad."""
    try:
        saved = load_settings(data_dir)
    except StorageError:
        return _initial_settings(config), text.SETTINGS_LOAD_FAILED
    return (from_stored(saved) if saved is not None else _initial_settings(config)), None


def _load_calibration(data_dir: str) -> tuple[Calibration, str | None]:
    """The saved calibration, or the uncalibrated default plus a one-line notice."""
    try:
        saved = load_calibration(data_dir)
    except StorageError:
        return Calibration.uncalibrated(), text.CALIBRATION_LOAD_FAILED
    return (saved if saved is not None else Calibration.uncalibrated()), None


def main(argv: Sequence[str] | None = None) -> int:
    """Run the desktop app until its window closes. Returns a process exit code."""
    worker_tier = [WORKER_TIER[Tier.AUTO]]
    try:
        args = _parser().parse_args(list(argv) if argv is not None else sys.argv[1:])
        source = _source(
            args.models_dir, args.source_spec, args.camera_index, lambda: worker_tier[0]
        )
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

    base_config = default_config()
    clock = MonotonicClock()
    data_dir = paths.ensure_data_dir(paths.resolve_data_dir(args.data_dir))
    repo = Repository.open(data_dir)
    try:
        loaded, notice = _load_calibration(data_dir)
        current = [loaded]
        initial, settings_notice = _load_settings(data_dir, base_config)
        config = [apply_thresholds(base_config, initial)]
        worker_tier[0] = WORKER_TIER[initial.tier]
        banner: list[Callable[[str], None]] = []
        pending: list[str] = [n for n in (notice, settings_notice) if n is not None]

        def tell(message: str) -> None:
            if banner:
                banner[0](message)
            else:
                pending.append(message)

        monitor = ActivityMonitor(
            clock,
            real_window_factory,
            create_idle_watcher(),
            initial.distracting_apps,
            tell,
        )

        def make_session() -> Session:
            return Session(config[0], current[0], clock, SystemWallClock())

        def make_controller(notifier: Notifier) -> SessionController:
            return SessionController(make_session, repo, source, notifier, clock, monitor)

        def export(path: str) -> None:
            fmt = ExportFormat.CSV if path.lower().endswith(".csv") else ExportFormat.JSON
            write_export(repo.snapshot(), fmt, path)

        def adopt(fresh: object) -> None:
            if isinstance(fresh, Calibration):
                current[0] = fresh

        history = HistoryPage(lambda: repo.snapshot().sessions)

        def on_settings(values: object) -> None:
            if not isinstance(values, SettingsValues):
                return
            config[0] = apply_thresholds(base_config, values)
            worker_tier[0] = WORKER_TIER[values.tier]
            monitor.set_apps(values.distracting_apps)
            try:
                save_settings(data_dir, to_stored(values))
            except StorageError:
                tell(text.SETTINGS_SAVE_FAILED)

        settings = SettingsPage(initial, export, repo.delete_all)
        settings.changed.connect(on_settings)
        window = MainWindow(make_controller, palette, history, settings)
        banner.append(window.show_banner)
        try:
            wizard = CalibrationWizard(source, clock, data_dir)
            wizard.saved.connect(adopt)
            window.mount_calibration(wizard)
            if pending:
                window.show_banner(pending[0])
            window.show()
            return app.exec()
        finally:
            window.controller.stop()
    finally:
        repo.close()
