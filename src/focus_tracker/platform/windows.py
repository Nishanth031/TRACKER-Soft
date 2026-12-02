"""Windows foreground-window and idle-time adapters built on ``ctypes``.

``pywin32`` is avoided on purpose (dependency allowlist). The raw Win32 calls live in
``Win32Api``; the logic around them (wraparound, error mapping) is written against the
``Win32Calls`` protocol so it can be tested on every OS with a fake.
"""

from __future__ import annotations

import ctypes
import ntpath
import sys
from typing import Any, Final, Protocol

from focus_tracker.platform.errors import (
    IdleQueryError,
    NoForegroundWindowError,
    PlatformUnavailableError,
    ProcessAccessError,
    WindowQueryError,
)
from focus_tracker.platform.watcher import RawForeground

_PROCESS_QUERY_LIMITED_INFORMATION: Final = 0x1000
_ERROR_ACCESS_DENIED: Final = 5
_MAX_PATH_CHARS: Final = 32768
_TITLE_CHARS: Final = 512
_TICK_MASK: Final = 0xFFFFFFFF


def _last_error() -> int:
    """The calling thread's saved Win32 error. Looked up per call: it exists only on Windows."""
    return int(getattr(ctypes, "get_last_error", lambda: 0)())


def _clear_last_error() -> None:
    getattr(ctypes, "set_last_error", lambda _value: 0)(0)


def idle_milliseconds(now_tick64: int, last_input_tick32: int) -> int:
    """Milliseconds since the last input, correct across the 32-bit tick wraparound.

    ``GetLastInputInfo`` reports a 32-bit tick that wraps every 49.7 days, while
    ``GetTickCount64`` does not. Subtracting modulo 2**32 gives the right answer on both
    sides of a wrap, for any idle time below 49.7 days.
    """
    if not 0 <= last_input_tick32 <= _TICK_MASK:
        raise IdleQueryError("last input tick is outside the 32-bit range")
    if now_tick64 < 0:
        raise IdleQueryError("tick count is negative")
    return (now_tick64 - last_input_tick32) & _TICK_MASK


class Win32Calls(Protocol):
    """The handful of Win32 operations the adapters need."""

    def foreground_window(self) -> int: ...
    def window_process_id(self, hwnd: int) -> int: ...
    def process_image_path(self, pid: int) -> str: ...
    def window_title(self, hwnd: int) -> str: ...
    def last_input_tick(self) -> int: ...
    def tick_count64(self) -> int: ...


class _LastInputInfo(ctypes.Structure):
    _fields_ = (("cbSize", ctypes.c_uint32), ("dwTime", ctypes.c_uint32))


class Win32Api:
    """Thin ``ctypes`` binding; every failure becomes a specific ``PlatformError``."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise PlatformUnavailableError("the Win32 API is only available on Windows")
        self._user32: Any = ctypes.WinDLL("user32", use_last_error=True)
        self._kernel32: Any = ctypes.WinDLL("kernel32", use_last_error=True)
        self._declare()

    def _declare(self) -> None:
        u, k = self._user32, self._kernel32
        void_p, u32 = ctypes.c_void_p, ctypes.c_uint32
        u.GetForegroundWindow.argtypes = []
        u.GetForegroundWindow.restype = void_p
        u.GetWindowThreadProcessId.argtypes = [void_p, ctypes.POINTER(u32)]
        u.GetWindowThreadProcessId.restype = u32
        u.GetWindowTextW.argtypes = [void_p, ctypes.c_wchar_p, ctypes.c_int]
        u.GetWindowTextW.restype = ctypes.c_int
        u.GetLastInputInfo.argtypes = [ctypes.POINTER(_LastInputInfo)]
        u.GetLastInputInfo.restype = ctypes.c_int
        k.OpenProcess.argtypes = [u32, ctypes.c_int, u32]
        k.OpenProcess.restype = void_p
        k.CloseHandle.argtypes = [void_p]
        k.CloseHandle.restype = ctypes.c_int
        k.QueryFullProcessImageNameW.argtypes = [void_p, u32, ctypes.c_wchar_p, ctypes.POINTER(u32)]
        k.QueryFullProcessImageNameW.restype = ctypes.c_int
        k.GetTickCount64.argtypes = []
        k.GetTickCount64.restype = ctypes.c_uint64

    def foreground_window(self) -> int:
        hwnd = self._user32.GetForegroundWindow()
        if not hwnd:
            raise NoForegroundWindowError("GetForegroundWindow returned no window")
        return int(hwnd)

    def window_process_id(self, hwnd: int) -> int:
        pid = ctypes.c_uint32(0)
        thread_id = self._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not thread_id or pid.value == 0:
            raise WindowQueryError(f"GetWindowThreadProcessId failed (error {_last_error()})")
        return int(pid.value)

    def process_image_path(self, pid: int) -> str:
        handle = self._kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, 0, pid)
        if not handle:
            code = _last_error()
            if code == _ERROR_ACCESS_DENIED:
                raise ProcessAccessError("OpenProcess was denied access")
            raise WindowQueryError(f"OpenProcess failed (error {code})")
        try:
            buffer = ctypes.create_unicode_buffer(_MAX_PATH_CHARS)
            size = ctypes.c_uint32(_MAX_PATH_CHARS)
            ok = self._kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size))
            if not ok:
                raise WindowQueryError(f"QueryFullProcessImageNameW failed (error {_last_error()})")
            return buffer.value
        finally:
            self._kernel32.CloseHandle(handle)

    def window_title(self, hwnd: int) -> str:
        buffer = ctypes.create_unicode_buffer(_TITLE_CHARS)
        # A zero return is also what an empty title gives, so only a nonzero last error
        # marks a failure; the error must be cleared first or a stale one would match.
        _clear_last_error()
        copied = self._user32.GetWindowTextW(hwnd, buffer, _TITLE_CHARS)
        if copied == 0 and (code := _last_error()) != 0:
            raise WindowQueryError(f"GetWindowTextW failed (error {code})")
        return buffer.value

    def last_input_tick(self) -> int:
        info = _LastInputInfo(ctypes.sizeof(_LastInputInfo), 0)
        if not self._user32.GetLastInputInfo(ctypes.byref(info)):
            raise IdleQueryError(f"GetLastInputInfo failed (error {_last_error()})")
        return int(info.dwTime)

    def tick_count64(self) -> int:
        return int(self._kernel32.GetTickCount64())


class WindowsForegroundProbe:
    """Finds the focused window's exe basename, and its title only on request."""

    def __init__(self, api: Win32Calls | None = None) -> None:
        self._api: Win32Calls = api if api is not None else Win32Api()

    def query(self, want_title: bool) -> RawForeground:
        hwnd = self._api.foreground_window()
        pid = self._api.window_process_id(hwnd)
        process = ntpath.basename(self._api.process_image_path(pid))
        if not process:
            raise WindowQueryError("the process image path had no file name")
        title = self._api.window_title(hwnd) if want_title else None
        return RawForeground(process, title)


class WindowsIdleWatcher:
    """Seconds since the last keyboard or mouse input, from ``GetLastInputInfo``."""

    def __init__(self, api: Win32Calls | None = None) -> None:
        self._api: Win32Calls = api if api is not None else Win32Api()

    def idle_seconds(self) -> float:
        # Read the input tick first: a tick read afterwards can only be newer, so the
        # difference never goes negative.
        last = self._api.last_input_tick()
        now = self._api.tick_count64()
        return idle_milliseconds(now, last) / 1000.0
