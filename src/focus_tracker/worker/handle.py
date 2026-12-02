"""Parent-side owner of the worker process.

The worker is a separate interpreter started as ``python -I -m focus_tracker.worker``
with an argument list (never a shell). It shares nothing with the parent: it does
not re-import the parent's ``__main__`` and inherits no parent state. The only
data crossing is length-prefixed JSON over its stdin and stdout, read with a size
cap and the strict decoder, so nothing from the child is ever unpickled (there is
no pickling at all; ADR 0005). Its stderr goes to the null device so a crash text
cannot leak a frame or a path.
"""

from __future__ import annotations

import contextlib
import json
import subprocess
import sys
import time
from collections.abc import Iterator, Mapping, Sequence
from typing import Final

from focus_tracker.core.errors import SchemaError
from focus_tracker.core.signals import SignalFrame
from focus_tracker.worker import child
from focus_tracker.worker.pipe import PipeChannel
from focus_tracker.worker.protocol import MAX_MESSAGE_BYTES, WorkerStatus, decode

STOP_TIMEOUT_S: Final = 2.0
WORKER_COMMAND: Final[tuple[str, ...]] = (
    (sys.executable, "--worker")
    if getattr(sys, "frozen", False)
    else (sys.executable, "-I", "-B", "-m", "focus_tracker.worker")
)
_KILL_TIMEOUT_S: Final = 1.0
_POLL_S: Final = 0.05
_DEAD_GRACE_S: Final = 1.0
_SEND_TIMEOUT_S: Final = 1.0
_NO_WINDOW: Final[int] = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def launch(
    command: Sequence[str],
    models_dir: str,
    source_spec: Mapping[str, str | int | float],
    threads: int,
) -> tuple[subprocess.Popen[bytes], PipeChannel]:
    """Start the worker command with the three arguments and wrap its pipes in a channel."""
    argv = [*command, models_dir, json.dumps(dict(source_spec)), str(threads)]
    process = subprocess.Popen(  # noqa: S603 - argument list, no shell, fixed interpreter
        argv,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        bufsize=0,
        close_fds=True,
        creationflags=_NO_WINDOW,
    )
    if process.stdin is None or process.stdout is None:
        raise OSError("worker pipes were not created")
    channel = PipeChannel(
        process.stdout,
        process.stdin,
        max_incoming=MAX_MESSAGE_BYTES,
        max_outgoing=child.MAX_REQUEST_BYTES,
        send_timeout_s=_SEND_TIMEOUT_S,
    )
    return process, channel


class WorkerHandle:
    """Start, observe and stop one worker process."""

    def __init__(
        self,
        models_dir: str,
        source_spec: Mapping[str, str | int | float],
        threads: int = 2,
        target: Sequence[str] = WORKER_COMMAND,
        stop_timeout_s: float = STOP_TIMEOUT_S,
    ) -> None:
        self._models_dir = models_dir
        self._source_spec = dict(source_spec)
        self._threads = threads
        self._target = tuple(target)
        self._stop_timeout_s = stop_timeout_s
        self._process: subprocess.Popen[bytes] | None = None
        self._conn: PipeChannel | None = None
        self._failed = False
        self._last_status: WorkerStatus | None = None

    @property
    def last_status(self) -> WorkerStatus | None:
        """The most recent status seen, including ones drained during ``stop``."""
        return self._last_status

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def start(self) -> None:
        """Launch the worker. Raises ``TypeError`` if an argument is not a primitive."""
        if self._process is not None:
            raise RuntimeError("worker already started")
        _require_primitives(self._models_dir, self._source_spec, self._threads)
        self._process, self._conn = launch(
            self._target, self._models_dir, self._source_spec, self._threads
        )

    def frames(self, timeout_s: float | None = None) -> Iterator[SignalFrame | WorkerStatus]:
        """Yield decoded messages until the worker ends or ``timeout_s`` passes with none.

        Statuses are yielded in order with frames. A worker that vanishes without a
        ``stopped`` status, or sends an oversize or invalid message, yields an
        ``error`` status and is terminated.
        """
        conn, process = self._conn, self._process
        if conn is None or process is None:
            return
        deadline = None if timeout_s is None else time.monotonic() + timeout_s
        dead_since: float | None = None
        while not self._failed:
            if not conn.poll(_POLL_S):
                if process.poll() is not None:
                    dead_since = dead_since if dead_since is not None else time.monotonic()
                    if time.monotonic() - dead_since >= _DEAD_GRACE_S:
                        if not self._stopped_cleanly():
                            yield self._fail("worker_died")
                        return
                if deadline is not None and time.monotonic() >= deadline:
                    return
                continue
            deadline = None if timeout_s is None else time.monotonic() + timeout_s
            try:
                message = decode(conn.recv_bytes(MAX_MESSAGE_BYTES))
            except EOFError:
                if not self._stopped_cleanly():
                    yield self._fail("worker_died")
                return
            except OSError:
                yield self._fail("message_too_large")
                return
            except SchemaError:
                yield self._fail("message_invalid")
                return
            if isinstance(message, WorkerStatus):
                self._last_status = message
            yield message

    def stop(self) -> bool:
        """Ask the worker to stop; terminate it if it has not exited in time.

        Returns True when it exited by itself. Pending messages are drained so a
        child blocked on a full pipe can finish, and the last status is kept.
        """
        process, conn = self._process, self._conn
        if process is None or conn is None:
            return True
        with contextlib.suppress(OSError, ValueError):
            conn.send_bytes(child.STOP_REQUEST)
        deadline = time.monotonic() + self._stop_timeout_s
        while process.poll() is None and time.monotonic() < deadline:
            self._drain(conn)
            time.sleep(_POLL_S)
        clean = process.poll() is not None
        if not clean:
            process.terminate()
            if not _wait(process, _KILL_TIMEOUT_S):
                process.kill()
                _wait(process, _KILL_TIMEOUT_S)
        conn.join_reader(_KILL_TIMEOUT_S)
        self._drain(conn)
        conn.close()
        self._process = self._conn = None
        return clean

    def _drain(self, conn: PipeChannel) -> None:
        try:
            while conn.poll(0):
                message = decode(conn.recv_bytes(MAX_MESSAGE_BYTES))
                if isinstance(message, WorkerStatus):
                    self._last_status = message
        except (EOFError, OSError, SchemaError):
            return

    def _stopped_cleanly(self) -> bool:
        return self._last_status is not None and self._last_status.kind == "stopped"

    def _fail(self, code: str) -> WorkerStatus:
        self._failed = True
        status = WorkerStatus(kind="error", code=code)
        self._last_status = status
        if self._process is not None and self._process.poll() is None:
            self._process.terminate()
        return status


def _wait(process: subprocess.Popen[bytes], timeout_s: float) -> bool:
    try:
        process.wait(timeout_s)
    except subprocess.TimeoutExpired:
        return False
    return True


def _require_primitives(
    models_dir: str, source_spec: Mapping[str, str | int | float], threads: int
) -> None:
    if type(models_dir) is not str:
        raise TypeError("models_dir must be a str")
    if type(threads) is not int:
        raise TypeError("threads must be an int")
    for key, value in source_spec.items():
        if type(key) is not str or type(value) not in (str, int, float):
            raise TypeError(f"source_spec[{key!r}] must be a str, int or float")
