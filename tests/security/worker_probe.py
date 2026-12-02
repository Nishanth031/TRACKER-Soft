"""Run the real worker under a probe and read back what its process saw.

``run_probe`` launches ``probe_child.py`` through the same ``launch`` function as
``WorkerHandle``, then reads raw frames, because the probe report is not a
protocol message. ``run_probe_from_hostile_parent`` does the same from a separate
parent interpreter whose ``__main__`` has loaded the modules the worker must not
have (``probe_parent.py``), which is what a ``multiprocessing`` child would have
re-imported.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from focus_tracker.core.signals import SignalFrame
from focus_tracker.worker.handle import launch
from focus_tracker.worker.protocol import MAX_MESSAGE_BYTES, decode

HERE = os.path.dirname(os.path.abspath(__file__))
PROBE_CHILD = os.path.join(HERE, "probe_child.py")
PROBE_PARENT = os.path.join(HERE, "probe_parent.py")


@dataclass(frozen=True)
class ProbeRun:
    frames: int
    statuses: list[tuple[str, str]]
    probe: dict[str, Any]


def run_probe(
    mode: str,
    models_dir: str,
    spec: Mapping[str, str | int | float],
    watch_dirs: Sequence[str] = (),
) -> ProbeRun:
    """Launch the probe worker and read every frame until it closes the pipe."""
    command = (sys.executable, "-I", PROBE_CHILD, mode, json.dumps(list(watch_dirs)))
    process, channel = launch(command, models_dir, spec, 2)
    frames = 0
    statuses: list[tuple[str, str]] = []
    probe: dict[str, Any] = {}
    try:
        while channel.poll(120):
            raw = channel.recv_bytes(MAX_MESSAGE_BYTES)
            if raw.startswith(b'{"probe"'):
                probe = json.loads(raw)["probe"]
                continue
            message = decode(raw)
            if isinstance(message, SignalFrame):
                frames += 1
            else:
                statuses.append((message.kind, message.code))
    except EOFError:
        pass
    finally:
        try:
            process.wait(10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        channel.close()
    return ProbeRun(frames, statuses, probe)


@dataclass(frozen=True)
class HostileParentRun:
    parent_forbidden_loaded: list[str]
    parent_loaded_pathlib: bool
    run: ProbeRun


def run_probe_from_hostile_parent(
    mode: str, models_dir: str, spec: Mapping[str, str | int | float]
) -> HostileParentRun:
    """Run ``run_probe`` inside a parent whose own ``__main__`` is full of banned imports."""
    completed = subprocess.run(  # noqa: S603 - fixed interpreter and script path, no shell
        [sys.executable, PROBE_PARENT, mode, models_dir, json.dumps(dict(spec))],
        capture_output=True,
        timeout=240,
        check=True,
    )
    report = json.loads(completed.stdout.decode("utf-8").strip().splitlines()[-1])
    run = ProbeRun(report["frames"], [tuple(s) for s in report["statuses"]], report["probe"])
    return HostileParentRun(report["parent_forbidden_loaded"], report["parent_loaded_pathlib"], run)
