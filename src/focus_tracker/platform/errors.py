"""Error types for the platform adapters.

Each failure has its own type so callers can degrade on the ones that are routine
(a protected process, a locked screen) and surface the ones that are not. None of the
messages carry a window title or process name.
"""

from __future__ import annotations


class PlatformError(Exception):
    """Base class for adapter failures."""


class PlatformUnavailableError(PlatformError):
    """The adapter cannot work on this system at all; the message says why."""


class WindowQueryError(PlatformError):
    """Reading the foreground window failed on this sample."""


class NoForegroundWindowError(WindowQueryError):
    """No window has focus right now, for example during a switch or on the lock screen."""


class ProcessAccessError(WindowQueryError):
    """The OS refused to describe the foreground process, typically because it is elevated."""


class IdleQueryError(PlatformError):
    """Reading the time since the last user input failed."""
