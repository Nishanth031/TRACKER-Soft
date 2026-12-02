"""Notifier that only logs a fixed event. The Qt tray notifier belongs to the UI layer (M6)."""

from __future__ import annotations

import logging

_log = logging.getLogger(__name__)


class LoggingNotifier:
    """Records that a nudge was shown; used headless and until the UI notifier exists.

    The log carries a fixed event string only. The title and message can quote the
    foreground app or a window title, which is personal data and never belongs in a log.
    """

    def notify(self, title: str, message: str) -> None:
        _log.info("notification shown")
