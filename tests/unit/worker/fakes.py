"""A stand-in worker for tests: run it as ``python -I fakes.py`` with the worker's arguments.

It is a script and not an importable module because the worker interpreter runs
isolated (``-I``), so a sibling module could not be imported. The tests import this
file only for ``make_signal`` and ``command``; the child runs the ``__main__`` block.

The spec's ``mode`` key picks the behaviour. Regular modes go through the real
``child.run`` (channel, parent watch, crash handler) with a stub camera and
pipeline. Hostile modes use a channel without the outgoing cap so they can send
what a compromised worker might.
"""

from __future__ import annotations

import os
import socket
import sys
import time
from collections.abc import Callable, Mapping

from focus_tracker.core.signals import SignalFrame
from focus_tracker.worker import child
from focus_tracker.worker.pipe import PipeChannel, open_stdio_channel
from focus_tracker.worker.protocol import MAX_MESSAGE_BYTES, Channel
from focus_tracker.worker.tripwire import install_tripwire


def command() -> tuple[str, ...]:
    """The argv prefix that makes ``WorkerHandle`` start this stand-in."""
    return (sys.executable, "-I", os.path.abspath(__file__))


def make_signal(seq: int) -> SignalFrame:
    return SignalFrame(
        seq=seq,
        t_mono=float(seq),
        face_present=True,
        face_confidence=0.9,
        yaw_deg=None,
        pitch_deg=None,
        roll_deg=None,
        ear=None,
        iris_offset=None,
        phone_ran=False,
        phones=(),
        timings=(),
    )


class StubSource:
    """Yields ``count`` integers (0 means endless) and drops a marker file when released."""

    def __init__(self, count: int, delay_s: float, marker: str) -> None:
        self._count = count
        self._delay_s = delay_s
        self._marker = marker
        self._next = 0
        self._released = False

    def read(self) -> int | None:
        if self._released:
            raise RuntimeError("read after release")
        if self._count and self._next >= self._count:
            return None
        time.sleep(self._delay_s)
        self._next += 1
        return self._next

    def release(self) -> None:
        self._released = True
        if self._marker:
            with open(self._marker, "w", encoding="utf-8") as handle:
                handle.write("released")

    @property
    def released(self) -> bool:
        return self._released


class StubPipeline:
    def __init__(self, fail_at: int) -> None:
        self._fail_at = fail_at

    def process(self, frame: int) -> SignalFrame:
        if frame == self._fail_at:
            raise RuntimeError("boom")
        return make_signal(frame)


type Spec = Mapping[str, str | int | float]
type Entry = Callable[[Channel, Spec, Callable[[], bool]], None]


def _stub(conn: Channel, spec: Spec, parent_alive: Callable[[], bool]) -> None:
    source = StubSource(
        int(spec.get("frames", 3)), float(spec.get("delay", 0.0)), str(spec.get("marker", ""))
    )
    child.serve(conn, source, StubPipeline(int(spec.get("fail_at", -1))), parent_alive)


def _chatty(conn: Channel, spec: Spec, parent_alive: Callable[[], bool]) -> None:
    sys.stdout.write("junk on stdout\n")
    sys.stdout.flush()
    os.write(1, b"raw junk on fd 1\x1a\n")
    _stub(conn, spec, parent_alive)


def _ignore_stop(conn: Channel, spec: Spec, parent_alive: Callable[[], bool]) -> None:
    child.send_status(conn, "ready", "ok")
    time.sleep(60)


def _die_hard(conn: Channel, spec: Spec, parent_alive: Callable[[], bool]) -> None:
    child.send_status(conn, "ready", "ok")
    assert isinstance(conn, PipeChannel)
    conn.flush(2.0)
    os._exit(3)


def _crash(conn: Channel, spec: Spec, parent_alive: Callable[[], bool]) -> None:
    raise KeyboardInterrupt("secret text that must not cross the pipe")


def _dial_out(conn: Channel, spec: Spec, parent_alive: Callable[[], bool]) -> None:
    try:
        socket.create_connection(("192.0.2.1", 9), timeout=0.1)
    except RuntimeError:
        child.send_status(conn, "error", "pipeline_failed")


REGULAR: dict[str, Entry] = {
    "run_stub": _stub,
    "chatty": _chatty,
    "ignore_stop": _ignore_stop,
    "die_hard": _die_hard,
    "crash": _crash,
    "dial_out": _dial_out,
}


def _hostile(mode: str, conn: PipeChannel) -> None:
    if mode == "send_oversize":
        conn.send_bytes(b"x" * (MAX_MESSAGE_BYTES + 1))
    elif mode == "send_garbage":
        conn.send_bytes(b'{"type": "signal", "body": NaN}')
    conn.flush(2.0)
    time.sleep(60)


def _entry(
    conn: Channel, models_dir: str, spec: Spec, threads: int, parent_alive: Callable[[], bool]
) -> None:
    REGULAR[str(spec["mode"])](conn, spec, parent_alive)


if __name__ == "__main__":
    install_tripwire(lambda _name: None)
    mode = str(child.parse_args(sys.argv[1:])[1]["mode"])
    if mode in REGULAR:
        os._exit(child.run(sys.argv[1:], entry=_entry))
    channel = open_stdio_channel(
        max_incoming=child.MAX_REQUEST_BYTES, max_outgoing=1 << 20, send_timeout_s=2.0
    )
    _hostile(mode, channel)
