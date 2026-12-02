"""The vision worker's main loop.

Camera frames exist only inside this process. They are read, processed and
dropped; only ``SignalFrame`` values go back over the pipe. The module imports
nothing heavy at load time: ``worker/__main__.py`` installs the tripwire first and
cv2, numpy and onnxruntime are imported inside ``main``. ``source.release()`` runs
in a ``finally`` block, and the loop also ends when the parent asks, vanishes or
stops reading, so a dead or hung parent cannot keep the camera on. A parent
``terminate()`` skips the ``finally``; on a forced stop the OS closing the process
handles is what releases the camera.
"""

from __future__ import annotations

import contextlib
import json
import sys
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Final, NoReturn, Protocol

from focus_tracker.core.signals import SignalFrame
from focus_tracker.core.tiers import DEFAULT_TIER, TierProfile, profile_for
from focus_tracker.worker.parent import ParentWatch
from focus_tracker.worker.pipe import open_stdio_channel
from focus_tracker.worker.protocol import (
    MAX_MESSAGE_BYTES,
    Channel,
    StatusKind,
    WorkerStatus,
    encode,
)
from focus_tracker.worker.tripwire import set_reporter

if TYPE_CHECKING:
    from focus_tracker.platform.power import PowerProbe

STOP_REQUEST: Final = b"stop"
MAX_REQUEST_BYTES: Final = 16
SEND_TIMEOUT_S: Final = 2.0
FLUSH_TIMEOUT_S: Final = 1.0

type SourceSpec = dict[str, str | int | float]
type Entry = Callable[
    [Channel, str, Mapping[str, str | int | float], int, Callable[[], bool]], None
]


class FrameSource[F](Protocol):
    """What the loop needs from a camera; ``vision.camera.CameraSource`` satisfies it."""

    def read(self) -> F | None: ...

    def release(self) -> None: ...

    @property
    def released(self) -> bool: ...


class FramePipeline[F](Protocol):
    """What the loop needs from a pipeline; ``vision.pipeline.Pipeline`` satisfies it."""

    def process(self, frame: F) -> SignalFrame: ...


class Governor(Protocol):
    """What the loop needs from ``tiering.TierGovernor``."""

    @property
    def status_code(self) -> str: ...

    def observe(self, signal: SignalFrame) -> bool: ...

    def pace(self) -> None: ...


def send_status(conn: Channel, kind: StatusKind, code: str) -> None:
    """Best-effort status report; a parent that has gone away is not an error here."""
    with contextlib.suppress(OSError, ValueError):
        conn.send_bytes(encode(WorkerStatus(kind=kind, code=code)))


def _always_alive() -> bool:
    return True


def serve[F](
    conn: Channel,
    source: FrameSource[F],
    pipeline: FramePipeline[F],
    parent_alive: Callable[[], bool] = _always_alive,
    governor: Governor | None = None,
) -> None:
    """Pump frames until the source ends, the parent asks to stop or goes, or processing fails.

    A parent that stops reading makes ``send_bytes`` raise ``TimeoutError`` (an
    ``OSError``) within seconds, which ends the loop. The release and the final
    ``stopped`` status are in ``finally`` so a crash inside the pipeline still
    gives the camera back. The release comes before any status that could block on
    a hung parent, and no status is attempted once the link is known to be lost.
    With a governor the loop is paced to the tier's frame rate and each tier change is
    reported as a fixed status code.
    """
    link_lost = False
    try:
        send_status(conn, "ready", "ok")
        if governor is not None:
            send_status(conn, "ready", governor.status_code)
        while parent_alive() and not _stop_requested(conn):
            frame = source.read()
            if frame is None:
                break
            signal = pipeline.process(frame)
            conn.send_bytes(encode(signal))
            if governor is not None:
                if governor.observe(signal):
                    send_status(conn, "ready", governor.status_code)
                governor.pace()
    except OSError:
        link_lost = True
    except Exception:
        send_status(conn, "error", "pipeline_failed")
    finally:
        try:
            source.release()
        except Exception:
            code = "release_failed"
        else:
            code = "released" if source.released else "release_failed"
        if not link_lost:
            send_status(conn, "stopped", code)


def _stop_requested(conn: Channel) -> bool:
    """A stop request, or end of stream on stdin (the parent is gone), both mean stop."""
    try:
        if not conn.poll(0):
            return False
        return conn.recv_bytes(MAX_REQUEST_BYTES) == STOP_REQUEST
    except EOFError:
        return True


def main(
    conn: Channel,
    models_dir: str,
    source_spec: Mapping[str, str | int | float],
    threads: int,
    parent_alive: Callable[[], bool] = _always_alive,
    power: PowerProbe | None = None,
) -> None:
    """Build the vision stack and serve; the tripwire is already installed by the entry module.

    The pipeline is built before the camera is opened so a failed model check
    never switches the camera on. Power calls happen here, in the worker process,
    after the tripwire and before any model or camera work. Bytecode caching is
    switched off first: the lazy imports below would otherwise write ``.pyc`` files
    on a fresh checkout, and the worker writes nothing to disk.
    """
    sys.dont_write_bytecode = True
    try:
        from focus_tracker.platform.power import get_power
        from focus_tracker.vision.models import ModelIntegrityError
        from focus_tracker.vision.pipeline import PhoneModels, build_pipeline
        from focus_tracker.worker.tiering import (
            lower_footprint,
            make_governor,
            parse_tier,
            small_model_fetched,
        )

        probe = power if power is not None else get_power()
        lower_footprint(probe)
        pinned = parse_tier(source_spec)
        small = small_model_fetched(models_dir)
        phones = PhoneModels(models_dir, threads)
        initial = profile_for(pinned if pinned is not None else DEFAULT_TIER, small)

        try:
            pipeline = build_pipeline(models_dir, threads, initial, phones)
        except ModelIntegrityError:
            send_status(conn, "error", "model_integrity")
            return
        except FileNotFoundError:
            send_status(conn, "error", "model_missing")
            return
        from focus_tracker.vision.camera import source_from_spec

        try:
            source = source_from_spec(source_spec)
        except Exception:
            send_status(conn, "error", "camera_open_failed")
            return

        def apply(profile: TierProfile) -> None:
            pipeline.use_phone(phones.get(profile.phone_model), profile.phone_every)

        governor = make_governor(pinned, small, probe, apply)
    except Exception:
        send_status(conn, "error", "pipeline_failed")
        return
    serve(conn, source, pipeline, parent_alive, governor)


def _reject_constant(token: str) -> NoReturn:
    raise ValueError(f"non-finite constant {token} is not allowed")


def parse_args(argv: Sequence[str]) -> tuple[str, SourceSpec, int]:
    """Read ``models_dir``, the source spec as JSON, and the thread count; raise ``ValueError``."""
    if len(argv) != 3:
        raise ValueError("expected models_dir, source spec and threads")
    models_dir, raw_spec, raw_threads = argv
    spec = json.loads(raw_spec, parse_constant=_reject_constant)
    if not isinstance(spec, dict):
        raise ValueError("source spec must be an object")
    for key, value in spec.items():
        if type(key) is not str or type(value) not in (str, int, float):
            raise ValueError("source spec values must be str, int or float")
    if not raw_threads.isascii() or not raw_threads.isdigit():
        raise ValueError("threads must be a non-negative integer")
    return models_dir, spec, int(raw_threads)


def run(argv: Sequence[str], entry: Entry = main) -> int:
    """Process entry: open the pipe channel, run, and always end with a fixed status.

    ``entry`` is ``main`` in production; tests substitute a stub with the same
    signature so the real channel, parent watch and crash handler are exercised.

    Any ``BaseException`` becomes the fixed ``worker_crashed`` status and exit
    code 1; no exception text, path or traceback leaves the process.
    """
    channel = open_stdio_channel(
        max_incoming=MAX_REQUEST_BYTES,
        max_outgoing=MAX_MESSAGE_BYTES,
        send_timeout_s=SEND_TIMEOUT_S,
    )
    set_reporter(lambda _name: send_status(channel, "security", "network_attempt"))
    code = 0
    try:
        models_dir, spec, threads = parse_args(argv)
        entry(channel, models_dir, spec, threads, ParentWatch().alive)
    except BaseException:
        send_status(channel, "error", "worker_crashed")
        code = 1
    channel.flush(FLUSH_TIMEOUT_S)
    return code
