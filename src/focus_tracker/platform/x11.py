"""X11 foreground-window and idle adapters using ``ctypes`` against system libraries.

``libX11.so.6`` and ``libXss.so.1`` are loaded when a session is created, never at import,
so the package imports everywhere and the factory can degrade when they are missing.
The active window comes from the EWMH ``_NET_ACTIVE_WINDOW`` property; the process name
is the second string of ``WM_CLASS`` (the application class), because mapping a window to
a PID through ``_NET_WM_PID`` is optional for clients. Idle time comes from the
XScreenSaver extension.

Xlib's default error handler terminates the process, and a window can vanish between two
requests, so a no-op handler is installed on the connection.
"""

from __future__ import annotations

import ctypes
import sys
from collections.abc import Callable
from typing import Any, Final

from focus_tracker.platform.errors import (
    IdleQueryError,
    NoForegroundWindowError,
    PlatformUnavailableError,
    WindowQueryError,
)
from focus_tracker.platform.watcher import RawForeground

LIBRARY_X11: Final = "libX11.so.6"
LIBRARY_XSS: Final = "libXss.so.1"
_ANY_PROPERTY_TYPE: Final = 0
_TITLE_LONGS: Final = 1024
_CLASS_LONGS: Final = 64

type LibraryLoader = Callable[[str], Any]


def _load_cdll(name: str) -> Any:
    return ctypes.CDLL(name)


class _XScreenSaverInfo(ctypes.Structure):
    _fields_ = (
        ("window", ctypes.c_ulong),
        ("state", ctypes.c_int),
        ("kind", ctypes.c_int),
        ("til_or_since", ctypes.c_ulong),
        ("idle", ctypes.c_ulong),
        ("event_mask", ctypes.c_ulong),
    )


_ErrorHandler = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)


def _ignore_x_error(_display: object, _event: object) -> int:
    return 0


class X11Session:
    """One connection to the X server. Not thread-safe; use it from a single thread."""

    def __init__(self, loader: LibraryLoader = _load_cdll) -> None:
        try:
            self._x11: Any = loader(LIBRARY_X11)
        except OSError as exc:
            raise PlatformUnavailableError(f"{LIBRARY_X11} could not be loaded") from exc
        self._loader = loader
        self._xss: Any = None
        self._declare()
        self._handler = _ErrorHandler(_ignore_x_error)
        self._x11.XSetErrorHandler(self._handler)
        self._display = self._x11.XOpenDisplay(None)
        if not self._display:
            raise PlatformUnavailableError("the X display could not be opened")
        self._root = self._x11.XDefaultRootWindow(self._display)
        self._atom_active = self._atom(b"_NET_ACTIVE_WINDOW")
        self._atom_wm_class = self._atom(b"WM_CLASS")
        self._atom_net_name = self._atom(b"_NET_WM_NAME")

    def _declare(self) -> None:
        x, c = self._x11, ctypes
        x.XOpenDisplay.argtypes = [c.c_char_p]
        x.XOpenDisplay.restype = c.c_void_p
        x.XCloseDisplay.argtypes = [c.c_void_p]
        x.XCloseDisplay.restype = c.c_int
        x.XDefaultRootWindow.argtypes = [c.c_void_p]
        x.XDefaultRootWindow.restype = c.c_ulong
        x.XInternAtom.argtypes = [c.c_void_p, c.c_char_p, c.c_int]
        x.XInternAtom.restype = c.c_ulong
        x.XFree.argtypes = [c.c_void_p]
        x.XFree.restype = c.c_int
        x.XSetErrorHandler.argtypes = [_ErrorHandler]
        x.XSetErrorHandler.restype = c.c_void_p
        x.XGetWindowProperty.argtypes = [
            c.c_void_p,
            c.c_ulong,
            c.c_ulong,
            c.c_long,
            c.c_long,
            c.c_int,
            c.c_ulong,
            c.POINTER(c.c_ulong),
            c.POINTER(c.c_int),
            c.POINTER(c.c_ulong),
            c.POINTER(c.c_ulong),
            c.POINTER(c.POINTER(c.c_ubyte)),
        ]
        x.XGetWindowProperty.restype = c.c_int

    def close(self) -> None:
        """Close the connection; safe to call more than once."""
        if self._display:
            self._x11.XCloseDisplay(self._display)
            self._display = None

    def _atom(self, name: bytes) -> int:
        return int(self._x11.XInternAtom(self._display, name, 0))

    def _property(self, window: int, atom: int, length_longs: int) -> bytes | None:
        actual_type = ctypes.c_ulong()
        actual_format = ctypes.c_int()
        items = ctypes.c_ulong()
        remaining = ctypes.c_ulong()
        data = ctypes.POINTER(ctypes.c_ubyte)()
        status = self._x11.XGetWindowProperty(
            self._display,
            window,
            atom,
            0,
            length_longs,
            0,
            _ANY_PROPERTY_TYPE,
            ctypes.byref(actual_type),
            ctypes.byref(actual_format),
            ctypes.byref(items),
            ctypes.byref(remaining),
            ctypes.byref(data),
        )
        if status != 0 or not data:
            return None
        try:
            if actual_type.value == 0 or actual_format.value == 0:
                return None
            unit = {8: 1, 16: 2, 32: ctypes.sizeof(ctypes.c_long)}.get(actual_format.value)
            if unit is None:
                return None
            return ctypes.string_at(data, items.value * unit)
        finally:
            self._x11.XFree(data)

    def active_window(self) -> int:
        raw = self._property(self._root, self._atom_active, 1)
        width = ctypes.sizeof(ctypes.c_long)
        if raw is None or len(raw) < width:
            raise NoForegroundWindowError("_NET_ACTIVE_WINDOW is not set")
        window = int.from_bytes(raw[:width], sys.byteorder)
        if window == 0:
            raise NoForegroundWindowError("no window is active")
        return window

    def window_class(self, window: int) -> str:
        raw = self._property(window, self._atom_wm_class, _CLASS_LONGS)
        if not raw:
            raise WindowQueryError("the window has no WM_CLASS")
        parts = [p for p in raw.split(b"\0") if p]
        if not parts:
            raise WindowQueryError("WM_CLASS is empty")
        return parts[-1].decode("utf-8", errors="replace")

    def window_title(self, window: int) -> str:
        raw = self._property(window, self._atom_net_name, _TITLE_LONGS)
        return raw.decode("utf-8", errors="replace") if raw else ""

    def idle_milliseconds(self) -> int:
        if self._xss is None:
            try:
                self._xss = self._loader(LIBRARY_XSS)
            except OSError as exc:
                raise PlatformUnavailableError(
                    f"{LIBRARY_XSS} could not be loaded, so idle time is unavailable"
                ) from exc
            self._xss.XScreenSaverAllocInfo.argtypes = []
            self._xss.XScreenSaverAllocInfo.restype = ctypes.POINTER(_XScreenSaverInfo)
            self._xss.XScreenSaverQueryInfo.argtypes = [
                ctypes.c_void_p,
                ctypes.c_ulong,
                ctypes.POINTER(_XScreenSaverInfo),
            ]
            self._xss.XScreenSaverQueryInfo.restype = ctypes.c_int
        info = self._xss.XScreenSaverAllocInfo()
        if not info:
            raise IdleQueryError("XScreenSaverAllocInfo returned no memory")
        try:
            if not self._xss.XScreenSaverQueryInfo(self._display, self._root, info):
                raise IdleQueryError("the XScreenSaver extension is not available")
            return int(info.contents.idle)
        finally:
            self._x11.XFree(info)


class X11ForegroundProbe:
    """Reports the active window's WM_CLASS class as the process name."""

    def __init__(self, session: X11Session | None = None) -> None:
        self._session = session if session is not None else X11Session()

    def query(self, want_title: bool) -> RawForeground:
        window = self._session.active_window()
        process = self._session.window_class(window)
        title = self._session.window_title(window) if want_title else None
        return RawForeground(process, title)


class X11IdleWatcher:
    """Seconds since the last input, from the XScreenSaver extension."""

    def __init__(self, session: X11Session | None = None) -> None:
        self._session = session if session is not None else X11Session()

    def idle_seconds(self) -> float:
        return self._session.idle_milliseconds() / 1000.0
