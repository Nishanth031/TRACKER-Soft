"""Every screen launches offscreen, and the controls work from the keyboard."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from focus_tracker.core.model import Reason
from focus_tracker.ui.controller import SessionSummary
from focus_tracker.ui.screens import SettingsPage
from focus_tracker.ui.window import MainWindow
from tests.ui.conftest import FakeData, settings_values


def test_every_screen_can_be_shown(make_window: Callable[..., MainWindow]) -> None:
    window = make_window()
    window.show()
    for page in (
        window.start_page,
        window.session_page,
        window.summary_page,
        window.history_page,
        window.settings_page,
        window.calibration_page,
    ):
        window.show_page(page)
        QApplication.processEvents()
        assert window.stack.currentWidget() is page
        assert page.isVisible()


def test_history_lists_stored_sessions(make_window: Callable[..., MainWindow]) -> None:
    window = make_window()
    window.show_page(window.history_page)
    assert window.history_page.table.rowCount() == 1
    length = window.history_page.table.item(0, 1)
    assert length is not None
    assert length.text() == "25:00"


def test_summary_shows_focused_time_and_top_distraction(
    make_window: Callable[..., MainWindow],
) -> None:
    window = make_window()
    window.summary_page.show_summary(
        SessionSummary("Chapter 3", 600.0, 450.0, 2, 1, ((Reason.PHONE, 2),))
    )
    assert "07:30 of 10:00" in window.summary_page.focused.text()
    assert "phone in view" in window.summary_page.distractions.text()
    assert window.summary_page.feedback.text() == "You were focused for 75% of the session."


def test_calibration_page_exposes_a_slot_for_the_calibration_flow(
    make_window: Callable[..., MainWindow],
) -> None:
    window = make_window()
    flow = QLabel("calibration flow")
    window.calibration_slot.set_content(flow)
    assert window.calibration_page.content is flow


def test_typing_a_goal_and_pressing_enter_starts_a_session(
    make_window: Callable[..., MainWindow],
) -> None:
    window = make_window()
    window.show()
    QTest.keyClicks(window.start_page.goal, "Read chapter 3")
    QTest.keyClick(window.start_page.goal, Qt.Key.Key_Return)
    assert window.stack.currentWidget() is window.session_page
    assert window.controller.running
    assert window.session_page.goal.text() == "Read chapter 3"


def test_delete_all_needs_confirmation(qapp: QApplication) -> None:
    data = FakeData()
    answers = [False, True]
    page = SettingsPage(
        settings_values(), data.export, data.delete_all, confirm=lambda _t, _b: answers.pop(0)
    )
    page.delete_button.click()
    assert data.deleted == 0
    page.delete_button.click()
    assert data.deleted == 1
    assert page.message.text() == "All local data was deleted."


def test_export_writes_to_the_chosen_path_and_cancel_does_nothing(qapp: QApplication) -> None:
    data = FakeData()
    paths: list[str | None] = [None, "out.json"]
    page = SettingsPage(
        settings_values(), data.export, data.delete_all, choose_export_path=lambda: paths.pop(0)
    )
    page.export_button.click()
    page.export_button.click()
    assert data.exports == ["out.json"]


def test_settings_edits_apps_and_thresholds(qapp: QApplication) -> None:
    data = FakeData()
    page = SettingsPage(settings_values(), data.export, data.delete_all)
    page.app_entry.setText("steam")
    page.add_app.click()
    page.thresholds["absent_s"].setValue(45)
    values = page.values()
    assert values.distracting_apps == ("discord", "steam")
    assert values.thresholds_s["absent_s"] == 45
