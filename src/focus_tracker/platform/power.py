"""Process priority, Efficiency Mode, battery state, CPU time and peak memory.

Why: the worker must stay out of the student's way, and the tier controller needs
honest numbers about the process it is steering. Windows uses ``ctypes`` against
kernel32 only; Linux uses ``os.nice``, ``time.process_time`` and a read-only walk of
``/sys/class/power_supply``. Any other system answers "unknown" (None or a failed
bool) rather than guessing. Only ``os.path`` is used because ``pathlib`` pulls in
``urllib`` on CPython 3.12 and the worker must stay free of network modules.
"""

from __future__ import annotations

import ctypes
import os
import sys
import time
from collections.abc import Callable
from ctypes import wintypes
from typing import Any, Final, Protocol

from focus_tracker.core.tiers import BatteryState

BELOW_NORMAL_PRIORITY_CLASS: Final = 0x00004000
NORMAL_PRIORITY_CLASS: Final = 0x00000020
PROCESS_POWER_THROTTLING: Final = 4
PROCESS_POWER_THROTTLING_CURRENT_VERSION: Final = 1
PROCESS_POWER_THROTTLING_EXECUTION_SPEED: Final = 1
AC_OFFLINE: Final = 0
UNKNOWN_BYTE: Final = 255
NO_BATTERY_FLAG: Final = 128
LINUX_NICE_INCREMENT: Final = 10
POWER_SUPPLY_ROOT: Final = "/sys/class/power_supply"
_FILETIME_TICKS_PER_S: Final = 10_000_000


class PowerProbe(Protocol):
    def lower_priority(self) -> bool:
        """Drop to below-normal priority; False when the platform cannot or refused."""
        ...

    def set_efficiency_mode(self, enabled: bool) -> bool:
        """Ask the OS to run this process on efficient cores; False when unsupported."""
        ...

    def battery(self) -> BatteryState: ...

    def cpu_seconds(self) -> float | None:
        """User plus kernel CPU time of this process so far."""
        ...

    def peak_rss_bytes(self) -> int | None: ...


class FakePower:
    """Scriptable probe for tests; records what the code under test asked for."""

    def __init__(
        self,
        battery: BatteryState | None = None,
        cpu_seconds: float | None = 0.0,
        peak_rss_bytes: int | None = None,
        supported: bool = True,
    ) -> None:
        self._battery = battery or BatteryState()
        self.cpu = cpu_seconds
        self.rss = peak_rss_bytes
        self.supported = supported
        self.priority_lowered = False
        self.efficiency: bool | None = None

    def lower_priority(self) -> bool:
        self.priority_lowered = self.supported
        return self.supported

    def set_efficiency_mode(self, enabled: bool) -> bool:
        if self.supported:
            self.efficiency = enabled
        return self.supported

    def battery(self) -> BatteryState:
        return self._battery

    def cpu_seconds(self) -> float | None:
        return self.cpu

    def peak_rss_bytes(self) -> int | None:
        return self.rss


class UnknownPower:
    """Answers "unknown" for every question, for systems with no adapter."""

    def lower_priority(self) -> bool:
        return False

    def set_efficiency_mode(self, enabled: bool) -> bool:
        return False

    def battery(self) -> BatteryState:
        return BatteryState()

    def cpu_seconds(self) -> float | None:
        return None

    def peak_rss_bytes(self) -> int | None:
        return None


class _PowerThrottlingState(ctypes.Structure):
    _fields_ = (
        ("Version", wintypes.ULONG),
        ("ControlMask", wintypes.ULONG),
        ("StateMask", wintypes.ULONG),
    )


class _SystemPowerStatus(ctypes.Structure):
    _fields_ = (
        ("ACLineStatus", ctypes.c_ubyte),
        ("BatteryFlag", ctypes.c_ubyte),
        ("BatteryLifePercent", ctypes.c_ubyte),
        ("SystemStatusFlag", ctypes.c_ubyte),
        ("BatteryLifeTime", wintypes.DWORD),
        ("BatteryFullLifeTime", wintypes.DWORD),
    )


class _ProcessMemoryCounters(ctypes.Structure):
    _fields_ = (
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    )


def _filetime_seconds(ft: wintypes.FILETIME) -> float:
    return ((ft.dwHighDateTime << 32) | ft.dwLowDateTime) / _FILETIME_TICKS_PER_S


class WindowsPower:
    """kernel32 through ``ctypes``. Raises ``OSError`` at construction on other systems."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise OSError("WindowsPower needs Windows")
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.GetCurrentProcess.argtypes = ()
        k32.SetPriorityClass.restype = wintypes.BOOL
        k32.SetPriorityClass.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        k32.GetPriorityClass.restype = wintypes.DWORD
        k32.GetPriorityClass.argtypes = (wintypes.HANDLE,)
        k32.SetProcessInformation.restype = wintypes.BOOL
        k32.SetProcessInformation.argtypes = (
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
        )
        k32.GetSystemPowerStatus.restype = wintypes.BOOL
        k32.GetSystemPowerStatus.argtypes = (ctypes.POINTER(_SystemPowerStatus),)
        k32.GetProcessTimes.restype = wintypes.BOOL
        k32.GetProcessTimes.argtypes = (wintypes.HANDLE, *([ctypes.POINTER(wintypes.FILETIME)] * 4))
        k32.K32GetProcessMemoryInfo.restype = wintypes.BOOL
        k32.K32GetProcessMemoryInfo.argtypes = (
            wintypes.HANDLE,
            ctypes.POINTER(_ProcessMemoryCounters),
            wintypes.DWORD,
        )
        # Any: these ctypes calls only exist on Windows, so mypy cannot type them on Linux.
        self._k32: Any = k32

    def priority_class(self) -> int:
        return int(self._k32.GetPriorityClass(self._k32.GetCurrentProcess()))

    def set_priority_class(self, value: int) -> bool:
        return bool(self._k32.SetPriorityClass(self._k32.GetCurrentProcess(), value))

    def lower_priority(self) -> bool:
        return self.set_priority_class(BELOW_NORMAL_PRIORITY_CLASS)

    def set_efficiency_mode(self, enabled: bool) -> bool:
        """EcoQoS through ``ProcessPowerThrottling``; a zero state mask turns it back off."""
        state = _PowerThrottlingState(
            PROCESS_POWER_THROTTLING_CURRENT_VERSION,
            PROCESS_POWER_THROTTLING_EXECUTION_SPEED,
            PROCESS_POWER_THROTTLING_EXECUTION_SPEED if enabled else 0,
        )
        return bool(
            self._k32.SetProcessInformation(
                self._k32.GetCurrentProcess(),
                PROCESS_POWER_THROTTLING,
                ctypes.byref(state),
                ctypes.sizeof(state),
            )
        )

    def battery(self) -> BatteryState:
        status = _SystemPowerStatus()
        if not self._k32.GetSystemPowerStatus(ctypes.byref(status)):
            return BatteryState()
        return battery_from_windows(
            status.ACLineStatus, status.BatteryFlag, status.BatteryLifePercent
        )

    def cpu_seconds(self) -> float | None:
        created, exited, kernel, user = (wintypes.FILETIME() for _ in range(4))
        ok = self._k32.GetProcessTimes(
            self._k32.GetCurrentProcess(),
            ctypes.byref(created),
            ctypes.byref(exited),
            ctypes.byref(kernel),
            ctypes.byref(user),
        )
        if not ok:
            return None
        return _filetime_seconds(kernel) + _filetime_seconds(user)

    def peak_rss_bytes(self) -> int | None:
        counters = _ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        ok = self._k32.K32GetProcessMemoryInfo(
            self._k32.GetCurrentProcess(), ctypes.byref(counters), counters.cb
        )
        return int(counters.PeakWorkingSetSize) if ok else None


def battery_from_windows(ac_line: int, battery_flag: int, percent: int) -> BatteryState:
    """Translate ``SYSTEM_POWER_STATUS`` bytes; 255 means unknown and 128 means no battery."""
    pct = percent if percent <= 100 else None
    if battery_flag == NO_BATTERY_FLAG:
        return BatteryState(on_battery=False, percent=pct)
    if ac_line == UNKNOWN_BYTE:
        return BatteryState(on_battery=None, percent=pct)
    return BatteryState(on_battery=ac_line == AC_OFFLINE, percent=pct)


class LinuxPower:
    """``os.nice`` plus a read-only look at ``/sys/class/power_supply``."""

    def __init__(self, supply_root: str = POWER_SUPPLY_ROOT) -> None:
        self._root = supply_root

    def lower_priority(self) -> bool:
        if sys.platform == "win32":
            return False
        try:
            os.nice(LINUX_NICE_INCREMENT)
        except OSError:
            return False
        return True

    def set_efficiency_mode(self, enabled: bool) -> bool:
        return False

    def battery(self) -> BatteryState:
        return read_linux_battery(self._root)

    def cpu_seconds(self) -> float | None:
        return time.process_time()

    def peak_rss_bytes(self) -> int | None:
        if sys.platform == "win32":
            return None
        import resource

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(peak) * 1024


def _read(path: str) -> str | None:
    try:
        with open(path, encoding="ascii") as handle:
            return handle.read().strip()
    except (OSError, UnicodeDecodeError):
        return None


def read_linux_battery(root: str) -> BatteryState:
    """Battery state from sysfs: on battery when it discharges and no mains supply is online."""
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return BatteryState()
    batteries: list[tuple[str | None, int | None]] = []
    mains_online = False
    for name in names:
        base = os.path.join(root, name)
        kind = _read(os.path.join(base, "type"))
        if kind == "Battery":
            capacity = _read(os.path.join(base, "capacity"))
            pct = int(capacity) if capacity is not None and capacity.isdigit() else None
            batteries.append(
                (_read(os.path.join(base, "status")), pct if pct is None or pct <= 100 else None)
            )
        elif kind == "Mains" and _read(os.path.join(base, "online")) == "1":
            mains_online = True
    if not batteries:
        return BatteryState()
    status, pct = batteries[0]
    if mains_online:
        return BatteryState(on_battery=False, percent=pct)
    if status is None:
        return BatteryState(on_battery=None, percent=pct)
    return BatteryState(on_battery=status == "Discharging", percent=pct)


def get_power(platform: str | None = None) -> PowerProbe:
    """The adapter for this system; anything unrecognised gets ``UnknownPower``."""
    name = sys.platform if platform is None else platform
    if name == "win32":
        return WindowsPower()
    if name.startswith("linux"):
        return LinuxPower()
    return UnknownPower()


class CpuMeter:
    """Process CPU percent of one core between two ``sample`` calls."""

    def __init__(self, probe: PowerProbe, clock: Callable[[], float] = time.perf_counter) -> None:
        self._probe = probe
        self._clock = clock
        self._last_cpu = probe.cpu_seconds()
        self._last_wall = clock()

    def sample(self) -> float | None:
        cpu = self._probe.cpu_seconds()
        wall = self._clock()
        last_cpu, last_wall = self._last_cpu, self._last_wall
        self._last_cpu, self._last_wall = cpu, wall
        if cpu is None or last_cpu is None or wall <= last_wall:
            return None
        return max(0.0, (cpu - last_cpu) / (wall - last_wall) * 100.0)
