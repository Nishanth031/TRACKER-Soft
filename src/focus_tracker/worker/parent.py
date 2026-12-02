"""Detect that the process which launched the worker is gone.

The worker holds the camera, so it must not outlive its parent. End of stream on
stdin is the primary signal; this is the second, independent one. On POSIX a
dead parent changes ``os.getppid()`` (the child is re-parented). On Windows
``getppid`` keeps returning the original id, so the worker also holds a handle
to the parent process and asks whether it has been signalled.
"""

from __future__ import annotations

import ctypes
import os
import sys
from collections.abc import Callable
from typing import Any, Final

_SYNCHRONIZE: Final = 0x00100000
_WAIT_TIMEOUT: Final = 0x102


def _always_alive() -> bool:
    return True


def _windows_liveness(pid: int) -> Callable[[], bool]:
    """Open the parent with SYNCHRONIZE access; a process that cannot be opened counts as gone."""
    kernel32: Any = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined,unused-ignore]
    void_p, u32 = ctypes.c_void_p, ctypes.c_uint32
    kernel32.OpenProcess.argtypes = [u32, ctypes.c_int, u32]
    kernel32.OpenProcess.restype = void_p
    kernel32.WaitForSingleObject.argtypes = [void_p, u32]
    kernel32.WaitForSingleObject.restype = u32
    handle = kernel32.OpenProcess(_SYNCHRONIZE, 0, pid)
    if not handle:
        return lambda: False
    return lambda: bool(kernel32.WaitForSingleObject(handle, 0) == _WAIT_TIMEOUT)


class ParentWatch:
    """Answers "is my parent still alive?" cheaply enough to ask once per frame."""

    def __init__(
        self,
        getppid: Callable[[], int] = os.getppid,
        process_alive: Callable[[], bool] | None = None,
    ) -> None:
        self._getppid = getppid
        self._pid = getppid()
        if process_alive is None:
            process_alive = (
                _windows_liveness(self._pid) if sys.platform == "win32" else _always_alive
            )
        self._process_alive = process_alive

    def alive(self) -> bool:
        return self._getppid() == self._pid and self._process_alive()
