"""The main window: navigation, the session timer, the tray and the close rule.

Closing the window always stops the session, which stops the source and so
releases the camera; there is no "keep running in the tray" mode, because a
camera left on behind a hidden window is exactly what the user must never get.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QTimer
from PySide6.QtGui import QAction, QCloseEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QMainWindow,
    QMenu,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from focus_tracker.core.model import State
from focus_tracker.platform.interfaces import Notifier
from focus_tracker.ui import text
from focus_tracker.ui.controller import SessionController, SessionPlan, SessionSummary
from focus_tracker.ui.notifier import QtNotifier
from focus_tracker.ui.screens import (
    CalibrationPage,
    HistoryPage,
    InSessionPage,
    SettingsPage,
    StartPage,
    SummaryPage,
)
from focus_tracker.ui.screens.calibration import CalibrationWizard
from focus_tracker.ui.screens.layout import button, label
from focus_tracker.ui.tokens import DURATIONS, SPACE, Palette
from focus_tracker.ui.widgets import dot_icon, state_colour


class MainWindow(QMainWindow):
    def __init__(
        self,
        make_controller: Callable[[Notifier], SessionController],
        palette: Palette,
        history: HistoryPage,
        settings: SettingsPage,
        use_tray: bool | None = None,
    ) -> None:
        super().__init__()
        self._palette = palette
        self.setWindowTitle(text.APP_NAME)
        self.setWindowIcon(dot_icon(palette.accent))
        self.setMinimumSize(480, 420)

        want_tray = QSystemTrayIcon.isSystemTrayAvailable() if use_tray is None else use_tray
        self.tray = self._build_tray() if want_tray else None
        self.notifier = QtNotifier(self.tray, self.show_banner)
        self.controller = make_controller(self.notifier)
        self.controller.on_change = self._refresh

        self.start_page = StartPage()
        self.session_page = InSessionPage(palette)
        self.summary_page = SummaryPage()
        self.history_page = history
        self.settings_page = settings
        self.calibration_page = CalibrationPage()
        self._wizard: CalibrationWizard | None = None
        self.stack = QStackedWidget()
        for page in (
            self.start_page,
            self.session_page,
            self.summary_page,
            self.history_page,
            self.settings_page,
            self.calibration_page,
        ):
            self.stack.addWidget(page)

        self.nav = QWidget()
        nav_row = QHBoxLayout(self.nav)
        nav_row.setContentsMargins(SPACE.md, SPACE.sm, SPACE.md, 0)
        group = QButtonGroup(self)
        self.nav_buttons: dict[str, QWidget] = {}
        for name, page in (
            ("Sessio&n", self.start_page),
            ("&History", self.history_page),
            ("Setting&s", self.settings_page),
            ("&Calibration", self.calibration_page),
        ):
            nav_button = button(name, "nav")
            nav_button.setCheckable(True)
            nav_button.clicked.connect(lambda _=False, p=page: self.show_page(p))
            group.addButton(nav_button)
            nav_row.addWidget(nav_button)
            self.nav_buttons[name.replace("&", "")] = nav_button
        nav_row.addStretch()

        self.banner = label("", "banner")
        self.banner.setVisible(False)
        self.banner.setAccessibleName("Latest message")
        central = QWidget()
        column = QVBoxLayout(central)
        column.setContentsMargins(0, 0, 0, SPACE.md)
        column.addWidget(self.nav)
        column.addWidget(self.banner)
        column.addWidget(self.stack)
        self.setCentralWidget(central)

        self.timer = QTimer(self)
        self.timer.setInterval(DURATIONS.tick)
        self.timer.timeout.connect(self._tick)

        self.start_page.start_requested.connect(self.start_session)
        self.session_page.pause_toggled.connect(self.toggle_pause)
        self.session_page.stop_requested.connect(self.stop_session)
        self.summary_page.done.connect(lambda: self.show_page(self.start_page))
        self.show_page(self.start_page)

    @property
    def calibration_slot(self) -> CalibrationPage:
        """Where the calibration flow mounts its widget."""
        return self.calibration_page

    def mount_calibration(self, wizard: CalibrationWizard) -> None:
        """Put the wizard in the calibration page; the window then guards its camera."""
        self._wizard = wizard
        self.calibration_page.set_content(wizard)

    def _stop_calibration(self) -> None:
        if self._wizard is not None:
            self._wizard.cancel()

    def show_page(self, page: QWidget) -> None:
        if page is not self.calibration_page:
            self._stop_calibration()
        if page is self.history_page:
            self.history_page.refresh()
        self.stack.setCurrentWidget(page)
        self.nav.setVisible(page is not self.session_page)

    def show_banner(self, message: str) -> None:
        self.banner.setText(message)
        self.banner.setVisible(True)

    def start_session(self, plan: SessionPlan) -> None:
        self.banner.setVisible(False)
        self._stop_calibration()
        self.controller.start(plan)
        if not self.controller.running:
            return
        self.show_page(self.session_page)
        self.session_page.stop_button.setFocus()
        self.timer.start()

    def toggle_pause(self) -> None:
        if self.controller.state is State.PAUSED:
            self.controller.resume()
        else:
            self.controller.pause()

    def stop_session(self) -> None:
        self._finish(self.controller.stop())

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        self.timer.stop()
        self._stop_calibration()
        self.controller.stop()
        if self.tray is not None:
            self.tray.hide()
        event.accept()

    def _tick(self) -> None:
        summary = self.controller.tick()
        if summary is not None:
            self._finish(summary)

    def _finish(self, summary: SessionSummary | None) -> None:
        self.timer.stop()
        if summary is None:
            self.show_page(self.start_page)
            return
        self.summary_page.show_summary(summary)
        self.show_page(self.summary_page)
        self.summary_page.done_button.setFocus()

    def _refresh(self) -> None:
        c = self.controller
        plan = c.plan
        self.session_page.show_status(
            plan.goal if plan is not None else "", c.state, c.elapsed_s, c.camera_active
        )
        if self.tray is not None:
            self.tray.setIcon(dot_icon(state_colour(self._palette, c.state)))
            self.tray.setToolTip(f"{text.APP_NAME}: {text.STATE_LABEL[c.state]}")

    def _build_tray(self) -> QSystemTrayIcon:
        tray = QSystemTrayIcon(dot_icon(self._palette.away), self)
        tray.setToolTip(text.APP_NAME)
        menu = QMenu(self)
        show = QAction("Show window", menu)
        stop = QAction("Stop session", menu)
        quit_ = QAction("Quit", menu)
        show.triggered.connect(self._raise)
        stop.triggered.connect(self.stop_session)
        quit_.triggered.connect(self.close)
        for action in (show, stop, quit_):
            menu.addAction(action)
        tray.setContextMenu(menu)
        tray.show()
        return tray

    def _raise(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()
