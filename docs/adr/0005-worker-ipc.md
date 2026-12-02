# ADR 0005: Worker process and IPC

Status: accepted (M3).

## Context

Camera frames must stay inside one process and nothing may carry them out. The parent must also survive a misbehaving or compromised child.

## Decision

- The worker is a separate interpreter: `subprocess.Popen([sys.executable, "-I", "-m", "focus_tracker.worker", models_dir, source_spec_json, threads], stdin=PIPE, stdout=PIPE, stderr=DEVNULL)`. It is an argument list, never a shell. `-I` ignores `PYTHON*` variables, the user site and the working directory. `multiprocessing` is not used: a spawned child re-imports the parent's `__main__`, which is the whole GUI application, so it would inherit urllib, pathlib and the rest. `WorkerHandle.start` checks that the arguments are exact `str`, `int` and `float` values (`type(x) is`, so subclasses are refused) before launching.
- Transport is length-prefixed frames over the child's stdin and stdout: a 4-byte big-endian length, then JSON. The reader refuses a length above its cap (16384 bytes from the child, 16 bytes from the parent) before reading the body. There is no pickling anywhere. The parent parses strict JSON (NaN and Infinity rejected), checks the schema version and the exact key set, then builds `SignalFrame` through `from_dict`. An oversize or invalid message marks the worker failed and terminates it.
- Both ends use a reader thread and a writer thread (`worker/pipe.py`), because anonymous pipes cannot be polled on Windows and so a peer that stops reading cannot hold the caller. `send_bytes` waits at most 2 s (1 s in the parent) for room in a bounded queue and then raises `TimeoutError`. In the worker that ends the loop, so the camera is released about 2 s after the parent stops reading. The worker's own stdin and stdout are duplicated for the channel and the originals point at the null device, so a stray `print` cannot corrupt a frame.
- The worker exits, releasing the camera first, when: it gets a `stop` frame; stdin reaches end of file (the parent died or closed the pipe); the parent id changes or, on Windows, a handle to the parent process is signalled (`worker/parent.py`, checked once per frame); or a write to the parent times out or fails. `os._exit` ends the process after a bounded flush, so a writer thread stuck on a hung parent cannot delay the exit.
- `worker/__main__.py` installs the socket tripwire as its first action and only then imports `child`, which imports numpy, cv2 and onnxruntime. The tripwire blocks `connect`, `connect_ex`, `sendto`, `sendmsg`, `create_connection`, `getaddrinfo`, `gethostbyname`, `gethostbyname_ex`, `gethostbyaddr` and `getnameinfo` on `socket` and `_socket`, and creating any socket that is not `AF_UNIX`. The worker reads no environment variable; the `FOCUS_TRACKER_ALLOW_NETWORK` gate belongs to `scripts/` only.
- Status messages carry a fixed kind and a fixed code from a closed set, never free text. The worker reports its current tier as `ready` with the code `tier_eco`, `tier_balanced` or `tier_high`, once after `ok` and again on each change. The top-level handler turns any `BaseException` into the fixed code `worker_crashed` and exits with code 1. The child's stderr is the null device.
- The camera is released in a `finally` block. A parent `terminate()` or `kill()` skips it, so on a forced stop the OS closing process handles releases the camera. M4 must rely on that.
- Stop is a `stop` frame, a 2 s wait, then terminate, then kill.

## Measurement

On Windows 11, Python 3.12, a worker interpreter that had imported the tripwire, `child`, numpy, cv2, onnxruntime and the vision pipeline held 280 modules. `socket`, `select`, `selectors`, `pickle` and `ctypes` were present. `multiprocessing`, `subprocess`, `urllib`, `http`, `ssl`, `email`, `asyncio`, `pathlib` and `importlib.resources` were absent. `tests/integration/test_worker_clip.py` repeats the check inside a worker launched from a parent that has loaded urllib, http, ssl, email, asyncio, pathlib, numpy and cv2. Importing `pathlib` pulls in `urllib.parse`, so worker code and its probes avoid it. Linux was not measured.

## Consequences

- `socket` is loaded in the worker, so the guarantee is the tripwire plus the absence of higher-level stacks, not the absence of `socket`.
- The tripwire is a guard rail; `docs/THREAT_MODEL.md` lists what it does not stop.
- A parent that stalls for more than about 2 s without reading ends the worker. The parent must restart it.
