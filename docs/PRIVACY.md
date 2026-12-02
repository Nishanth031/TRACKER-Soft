# Privacy

Focus Tracker runs on the user's machine. This page states what the code does and which test checks each claim. Frames come from the webcam (default) or from the synthetic, video-file and blank sources in `README.md`. Camera frames stay in the worker process's memory.

## What is processed

- Frames from the selected source are read inside the worker process (`src/focus_tracker/vision/camera.py`, `src/focus_tracker/worker/`).
- The worker computes face detection (YuNet), 478 face landmarks, head pose, eye openness and phone detection (YOLOX). The code is in `src/focus_tracker/vision/`.
- The worker sends only derived signals to the app: `SignalFrame` and `WorkerStatus` messages (`src/focus_tracker/core/signals.py`, `docs/adr/0005-worker-ipc.md`).
- The foreground application is read as a process name and classified against the user's rules into a category. The core receives the category only. `ActivitySample` has no title field. A window title is read only when a title rule exists or the user opts in (`docs/adr/0006-platform-adapters.md`).
- Idle time is read from the operating system.

## What is stored

Storage is a local SQLite database in the user data directory. On Windows this is `%LOCALAPPDATA%\FocusTracker`. `FOCUS_TRACKER_DATA_DIR` overrides the location. On Linux it is the `focus-tracker` directory under `XDG_DATA_HOME`. Linux paths have not been exercised (`src/focus_tracker/storage/paths.py`).

- Derived events: state changes, nudges and session summaries (`src/focus_tracker/storage/repository.py`, `src/focus_tracker/core/summary.py`).
- Window titles are not stored by default. They are stored only after an explicit opt-in (`tests/unit/storage/test_repository.py`, `test_window_titles_are_not_stored_by_default` and `test_window_titles_are_stored_only_with_opt_in`).
- Calibration, as a JSON file written atomically and validated on load (`src/focus_tracker/storage/calibration_store.py`, `tests/unit/storage/test_calibration_store.py`).
- Local logs, passed through an allowlist redaction filter. Logs contain neither titles nor paths (`tests/unit/storage/test_logs.py`, `test_logs_contain_neither_titles_nor_paths`).
- Settings are held in memory only and are not saved between runs (`docs/adr/0008-ui.md`).

## What never leaves memory

Camera frames and landmark traces are not written to disk, not logged and not sent over the worker pipe. The pipe carries only validated signal and status messages.

- Disk: `tests/security/test_no_frame_persistence.py` runs a full worker pass with `open`, `io.open`, the OpenCV writers and the numpy savers counted and refused, plus an audit hook and directory listings. Native code is not covered by these probes (`docs/THREAT_MODEL.md`).
- Pipe: frames are not part of the protocol. `tests/unit/worker/test_protocol.py` covers the message schema.
- UI: `FrameSource.poll()` returns `SignalFrame` values only, so frames do not reach the UI (`tests/ui/test_source.py`, `docs/adr/0008-ui.md`).

## Network

The app has no network code.

- `tests/security/test_no_network.py` imports the worker and the heavy libraries and runs a full pipeline without a network attempt.
- `tests/ui/test_no_network.py` checks that the UI loads no network-capable module.
- The worker installs a socket tripwire before numpy, OpenCV or ONNX Runtime load. It blocks connect, send and name-resolution calls and refuses non-`AF_UNIX` sockets. Each entry point has a test in `tests/unit/worker/test_tripwire.py`.
- Models are downloaded only by `scripts/fetch_models.py`, a developer script, over HTTPS (`docs/adr/0004-models.md`).

The tripwire is a guard rail, not a sandbox. `ctypes`, native extensions and subprocesses can reach the operating system without passing through it (`docs/THREAT_MODEL.md`).

## OS-level block (opt-in)

Not implemented. No code for an OS-level block exists in `src/` at this version.

## Deleting your data

- Export: `uv run focus-tracker export --format json --out sessions.json` writes a copy to a path you choose. It never overwrites without `--force` (`tests/unit/storage/test_export.py`). The default export contains no window titles (`test_default_export_never_contains_window_titles`).
- Delete: `uv run focus-tracker reset --yes` deletes the database, the calibration and the local logs. Without `--yes` it deletes nothing (`tests/unit/test_cli.py`, `test_reset_without_yes_refuses_and_keeps_rows`). Row and file removal is covered by `tests/unit/storage/test_delete.py`.
- Frames and landmark traces are never stored, so there is nothing to delete for them.
- Closing the window stops the camera and the worker. There is no mode that keeps running in the tray (`docs/adr/0008-ui.md`).

The export and reset commands have been smoke-tested only on an empty scratch data directory (`docs/PROGRESS.md`, M2). Deletion on a real user profile has not been exercised.
