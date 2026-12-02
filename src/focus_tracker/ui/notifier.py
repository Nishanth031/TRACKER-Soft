"""A Qt implementation of the platform ``Notifier`` protocol.

Uses the tray balloon when a tray exists and always mirrors the message into the
window banner, so a desktop without a tray (stock GNOME) still sees every nudge.
No sound is ever played.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Final

from PySide6.QtWidgets import QSystemTrayIcon

_TOAST_MS: Final = 6000


class QtNotifier:
    def __init__(self, tray: QSystemTrayIcon | None, show_in_window: Callable[[str], None]) -> None:
        self._tray = tray
        self._show_in_window = show_in_window

    def notify(self, title: str, message: str) -> None:
        self._show_in_window(message)
        if self._tray is not None and QSystemTrayIcon.supportsMessages():
            self._tray.showMessage(title, message, QSystemTrayIcon.MessageIcon.NoIcon, _TOAST_MS)
