"""Local log file with a size cap and a redaction filter.

``logging.handlers`` is avoided on purpose: it imports ``socket`` and ``pickle``,
which this package must not load. The rotating handler here is the small part
of it the app needs.
"""

# ruff: noqa: PTH100, PTH105, PTH107, PTH110, PTH118, PTH202, PTH208

from __future__ import annotations

import logging
import os
from enum import Enum
from typing import Any

from focus_tracker.storage.paths import LOG_FILENAME

_LOGGER_NAME = "focus_tracker"
_REDACTED = "<redacted>"


class SizeRotatingFileHandler(logging.FileHandler):
    """Rotate ``path`` to ``path.1`` .. ``path.N`` before it would exceed ``max_bytes``."""

    def __init__(self, path: str, max_bytes: int = 1_000_000, backups: int = 3) -> None:
        super().__init__(path, encoding="utf-8", delay=True)
        self._max_bytes = max_bytes
        self._backups = backups

    def emit(self, record: logging.LogRecord) -> None:
        try:
            incoming = len(self.format(record).encode("utf-8")) + 1
            if self._current_size() + incoming > self._max_bytes:
                self._rollover()
        except OSError:
            self.handleError(record)
            return
        super().emit(record)

    def _current_size(self) -> int:
        try:
            return os.path.getsize(self.baseFilename)
        except OSError:
            return 0

    def _rollover(self) -> None:
        """Close the stream first: Windows cannot rename an open file."""
        if self.stream is not None:
            self.stream.close()
            self.stream = None
        if not os.path.exists(self.baseFilename):
            return
        if self._backups <= 0:
            os.remove(self.baseFilename)
            return
        for index in range(self._backups - 1, 0, -1):
            older = f"{self.baseFilename}.{index}"
            if os.path.exists(older):
                os.replace(older, f"{self.baseFilename}.{index + 1}")
        os.replace(self.baseFilename, f"{self.baseFilename}.1")


class RedactingFilter(logging.Filter):
    """Allowlist what may reach the log file; everything else is replaced.

    A denylist (long strings, path separators) lets a short window title such as
    "Inbox" through, so only numbers, booleans, None and enum members pass. The
    message template must be a ``str`` (a fixed literal at every call site), and
    an exception is reduced to its type name because its message and traceback
    can quote titles or paths.

    Defence in depth: call sites already log only fixed messages and numbers.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if not isinstance(record.msg, str):
            record.msg = _REDACTED
            record.args = None
        args: Any = record.args
        if isinstance(args, tuple):
            record.args = tuple(self._clean(a) for a in args)
        elif isinstance(args, dict):
            record.args = {k: self._clean(v) for k, v in args.items()}
        elif args is not None:
            record.args = None
            record.msg = _REDACTED
        if record.exc_info:
            exc_type = record.exc_info[0]
            record.exc_text = exc_type.__name__ if exc_type is not None else _REDACTED
            record.exc_info = None
        record.stack_info = None
        return True

    @staticmethod
    def _clean(value: object) -> object:
        if value is None or isinstance(value, int | float | Enum):
            return value
        return _REDACTED


def configure_logging(data_dir: str, level: int = logging.INFO) -> logging.Handler:
    """Attach the file handler to the ``focus_tracker`` logger, once per file."""
    logger = logging.getLogger(_LOGGER_NAME)
    path = os.path.abspath(os.path.join(data_dir, LOG_FILENAME))
    for existing in logger.handlers:
        if isinstance(existing, SizeRotatingFileHandler) and existing.baseFilename == path:
            return existing
    handler = SizeRotatingFileHandler(path)
    handler.setLevel(level)
    handler.addFilter(RedactingFilter())
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(level)
    return handler


def log_files(data_dir: str) -> list[str]:
    """The current log file and its rotated backups that exist in ``data_dir``."""
    try:
        names = os.listdir(data_dir)
    except OSError:
        return []
    return sorted(
        os.path.join(data_dir, name)
        for name in names
        if name == LOG_FILENAME or name.startswith(LOG_FILENAME + ".")
    )
