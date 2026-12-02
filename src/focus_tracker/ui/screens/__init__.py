"""One module per screen. Screens emit signals; the window decides what happens."""

from focus_tracker.ui.screens.calibration import CalibrationPage, CalibrationWizard
from focus_tracker.ui.screens.history import HistoryPage
from focus_tracker.ui.screens.in_session import InSessionPage
from focus_tracker.ui.screens.settings import SettingsPage, SettingsValues, Tier
from focus_tracker.ui.screens.start import StartPage
from focus_tracker.ui.screens.summary import SummaryPage

__all__ = [
    "CalibrationPage",
    "CalibrationWizard",
    "HistoryPage",
    "InSessionPage",
    "SettingsPage",
    "SettingsValues",
    "StartPage",
    "SummaryPage",
    "Tier",
]
