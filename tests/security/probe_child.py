"""Worker stand-in that runs the real worker loop, then reports what its process saw.

Run as ``python -I probe_child.py MODE EXTRA_JSON MODELS_DIR SPEC_JSON THREADS``, the
same isolated interpreter and argument shape as the real worker. It installs the
tripwire first, exactly as ``focus_tracker/worker/__main__.py`` does. The report is
one extra JSON frame ``{"probe": ...}`` sent before the process exits, so only
tests that read raw frames (not ``WorkerHandle``) can consume it.

Modes: ``import`` (import the heavy libraries and report), ``selftest`` (attempt two writes
to prove the counters and listings notice them), ``network`` (run the
worker), ``persistence`` (run the worker with every file-writing entry point that
Python can see counted, and listings of the watched directories taken before and
after). It never imports pathlib, which would pull urllib into the measurement.
"""

import os
import sys

from focus_tracker.worker.tripwire import install_tripwire

install_tripwire(lambda _name: None)

import builtins  # noqa: E402
import contextlib  # noqa: E402
import json  # noqa: E402
from collections.abc import Callable, Mapping  # noqa: E402

from focus_tracker.worker import child, tripwire  # noqa: E402
from focus_tracker.worker.protocol import Channel  # noqa: E402

_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
_WRITE_MODE_CHARS = set("wax+")
_LISTING_LIMIT = 20000


def _listing(directory: str) -> list[str]:
    """Every file below ``directory`` with its size, so a changed or new file shows up."""
    found: list[str] = []
    for root, _dirs, files in os.walk(directory):
        for name in files:
            path = os.path.join(root, name)
            try:
                size = os.path.getsize(path)
            except OSError:
                size = -1
            found.append(f"{os.path.relpath(path, directory)}:{size}")
            if len(found) >= _LISTING_LIMIT:
                return sorted(found)
    return sorted(found)


def _snapshot(directories: list[str]) -> dict[str, list[str]]:
    return {directory: _listing(directory) for directory in directories}


def _install_write_counters(writes: list[str]) -> None:
    """Count writes seen through ``builtins.open``, ``io.open``, the audit hook and numpy savers.

    ``ndarray.tofile`` is a method of an immutable C type and cannot be replaced.
    It opens its target through ``builtins.open``, which is counted here, and any
    file it left behind appears in the directory listings.
    """
    import cv2
    import numpy

    real_open = builtins.open

    def counted_open(file: object, mode: str = "r", *args: object, **kwargs: object) -> object:
        if _WRITE_MODE_CHARS & set(str(mode)):
            writes.append("builtins.open")
            raise OSError("writing is not allowed in the worker")
        return real_open(file, mode, *args, **kwargs)  # type: ignore[call-overload]

    builtins.open = counted_open  # type: ignore[assignment]
    sys.modules["io"].open = counted_open  # type: ignore[attr-defined]

    def audit(event: str, args: tuple[object, ...]) -> None:
        if event != "open" or len(args) < 3:
            return
        mode, flags = args[1], args[2]
        by_flags = isinstance(flags, int) and bool(flags & _WRITE_FLAGS)
        by_mode = isinstance(mode, str) and bool(_WRITE_MODE_CHARS & set(mode))
        if by_flags or by_mode:
            writes.append("audit:open")

    sys.addaudithook(audit)

    def counted(name: str) -> Callable[..., None]:
        def wrapper(*_args: object, **_kwargs: object) -> None:
            writes.append(name)
            raise OSError(f"{name} is not allowed in the worker")

        return wrapper

    cv2.imwrite = counted("cv2.imwrite")  # type: ignore[assignment]
    cv2.VideoWriter = counted("cv2.VideoWriter")  # type: ignore[assignment,misc]
    for name in ("save", "savez", "savez_compressed", "savetxt"):
        setattr(numpy, name, counted(f"numpy.{name}"))


def _report(conn: Channel, extra: Mapping[str, object]) -> None:
    loaded = sorted(m for m in sys.modules if m.split(".")[0] in tripwire.FORBIDDEN_MODULES)
    probe = {
        "forbidden_loaded": loaded,
        "pathlib_loaded": "pathlib" in sys.modules,
        "attempts": tripwire.attempts(),
        **extra,
    }
    conn.send_bytes(json.dumps({"probe": probe}).encode())


def _entry(
    mode: str, directories: list[str]
) -> Callable[[Channel, str, Mapping[str, str | int | float], int, Callable[[], bool]], None]:
    def entry(
        conn: Channel,
        models_dir: str,
        spec: Mapping[str, str | int | float],
        threads: int,
        parent_alive: Callable[[], bool],
    ) -> None:
        if mode == "import":
            import cv2  # noqa: F401
            import numpy  # noqa: F401
            import onnxruntime  # noqa: F401

            _report(conn, {})
        elif mode == "network":
            child.main(conn, models_dir, spec, threads, parent_alive)
            _report(conn, {})
        elif mode == "persistence":
            writes: list[str] = []
            before = _snapshot(directories)
            _install_write_counters(writes)
            child.main(conn, models_dir, spec, threads, parent_alive)
            _report(conn, {"writes": writes, "before": before, "after": _snapshot(directories)})
        elif mode == "selftest":
            writes = []
            before = _snapshot(directories)
            _install_write_counters(writes)
            with contextlib.suppress(OSError):
                open(os.path.join(directories[0], "refused"), "wb")  # noqa: SIM115
            os.close(os.open(os.path.join(directories[0], "slipped"), os.O_WRONLY | os.O_CREAT))
            _report(conn, {"writes": writes, "before": before, "after": _snapshot(directories)})
        else:
            raise ValueError("unknown probe mode")

    return entry


if __name__ == "__main__":
    probe_mode, extra_json = sys.argv[1], json.loads(sys.argv[2])
    os._exit(child.run(sys.argv[3:], entry=_entry(probe_mode, extra_json)))
