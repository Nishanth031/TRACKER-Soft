"""Power adapters: parsing and fakes everywhere, real kernel32 calls on Windows only."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from focus_tracker.core.tiers import BatteryState
from focus_tracker.platform.power import (
    BELOW_NORMAL_PRIORITY_CLASS,
    NORMAL_PRIORITY_CLASS,
    CpuMeter,
    FakePower,
    LinuxPower,
    UnknownPower,
    WindowsPower,
    battery_from_windows,
    get_power,
    read_linux_battery,
)


def test_windows_status_bytes_map_to_battery_state() -> None:
    assert battery_from_windows(0, 8, 55) == BatteryState(True, 55)
    assert battery_from_windows(1, 8, 100) == BatteryState(False, 100)
    assert battery_from_windows(255, 255, 255) == BatteryState(None, None)
    assert battery_from_windows(255, 128, 255) == BatteryState(False, None)


def _supply(root: Path, name: str, **files: str) -> None:
    folder = root / name
    folder.mkdir()
    for key, value in files.items():
        (folder / key).write_text(value + "\n", encoding="ascii")


def test_linux_discharging_battery_without_mains_is_on_battery(tmp_path: Path) -> None:
    _supply(tmp_path, "BAT0", type="Battery", status="Discharging", capacity="42")
    _supply(tmp_path, "AC", type="Mains", online="0")
    assert read_linux_battery(str(tmp_path)) == BatteryState(True, 42)


def test_linux_mains_online_means_not_on_battery(tmp_path: Path) -> None:
    _supply(tmp_path, "BAT0", type="Battery", status="Discharging", capacity="42")
    _supply(tmp_path, "AC", type="Mains", online="1")
    assert read_linux_battery(str(tmp_path)).on_battery is False


def test_linux_without_supplies_or_sysfs_is_unknown(tmp_path: Path) -> None:
    assert read_linux_battery(str(tmp_path)) == BatteryState()
    assert LinuxPower(os.path.join(tmp_path, "missing")).battery() == BatteryState()


def test_linux_out_of_range_capacity_is_ignored(tmp_path: Path) -> None:
    _supply(tmp_path, "BAT0", type="Battery", status="Discharging", capacity="999")
    assert read_linux_battery(str(tmp_path)) == BatteryState(True, None)


def test_unknown_platform_answers_unknown() -> None:
    probe = get_power("plan9")
    assert isinstance(probe, UnknownPower)
    assert not probe.lower_priority()
    assert not probe.set_efficiency_mode(True)
    assert probe.battery() == BatteryState()
    assert probe.cpu_seconds() is None
    assert probe.peak_rss_bytes() is None


def test_fake_records_requests() -> None:
    fake = FakePower(BatteryState(True, 30))
    assert fake.lower_priority()
    assert fake.set_efficiency_mode(True)
    assert fake.priority_lowered
    assert fake.efficiency is True
    assert fake.battery().percent == 30


def test_cpu_meter_reports_percent_of_one_core() -> None:
    fake = FakePower(cpu_seconds=0.0)
    wall = [0.0]
    meter = CpuMeter(fake, lambda: wall[0])
    fake.cpu, wall[0] = 1.0, 2.0
    assert meter.sample() == pytest.approx(50.0)
    fake.cpu, wall[0] = 1.0, 4.0
    assert meter.sample() == pytest.approx(0.0)


def test_cpu_meter_is_none_without_a_reading_or_elapsed_time() -> None:
    assert CpuMeter(UnknownPower()).sample() is None
    assert CpuMeter(FakePower(cpu_seconds=0.0), lambda: 5.0).sample() is None


windows_only = pytest.mark.skipif(sys.platform != "win32", reason="kernel32 calls")


@windows_only
def test_real_windows_priority_can_be_lowered_and_restored() -> None:
    power = WindowsPower()
    before = power.priority_class()
    try:
        assert power.lower_priority()
        assert power.priority_class() == BELOW_NORMAL_PRIORITY_CLASS
    finally:
        assert power.set_priority_class(before or NORMAL_PRIORITY_CLASS)
    assert power.priority_class() == before


@windows_only
def test_real_windows_efficiency_mode_toggles() -> None:
    power = WindowsPower()
    assert power.set_efficiency_mode(True)
    assert power.set_efficiency_mode(False)


@windows_only
def test_real_windows_battery_cpu_and_memory_readings_are_sane() -> None:
    power = WindowsPower()
    assert power.battery().on_battery in (True, False, None)
    first = power.cpu_seconds()
    sum(i * i for i in range(2_000_000))
    second = power.cpu_seconds()
    assert first is not None
    assert second is not None
    assert second > first
    rss = power.peak_rss_bytes()
    assert rss is not None
    assert rss > 10 * 1024 * 1024


@windows_only
def test_get_power_picks_windows_here() -> None:
    assert isinstance(get_power(), WindowsPower)
