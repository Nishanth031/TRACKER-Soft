# Focus Tracker

Focus Tracker is a local-only desktop app that uses the webcam and the foreground application to notice when a student drifts away from studying, and nudges them back. Everything runs on the user's machine. The app has no network code.

Version 0.1.0. Developed and run on Windows 11. Linux code paths exist but have not been run on a real Linux desktop.

## Screenshots

No screenshots or demo clip are committed yet. The slots below point at files that will be added under `docs/media/`; the shots to take are listed in `docs/media/README.md`.

| Slot | File (not yet present) |
|---|---|
| Main window during a session | `docs/media/session.png` |
| Calibration | `docs/media/calibration.png` |
| Nudge notification | `docs/media/nudge.png` |
| Session summary | `docs/media/summary.png` |
| Settings and privacy page | `docs/media/settings.png` |
| `focus-tracker bench` output | `docs/media/bench.png` |
| Demo clip, 30 to 60 seconds | `docs/media/demo.gif` |

## Install, test, run

Requirements: Python 3.12 and [uv](https://docs.astral.sh/uv/).

```
uv sync --locked
uv run python scripts/fetch_models.py
uv run python scripts/verify_models.py
uv run pytest -q
```

`scripts/fetch_models.py` is the only script that uses the network. It downloads the ONNX models into `models/` and refuses any file whose SHA-256 differs from `models/manifest.toml`. `scripts/verify_models.py` and `uv run focus-tracker verify` only hash local files. The optional `yolox_s` model is fetched by naming it: `uv run python scripts/fetch_models.py yolox_s`.

Run the app:

```
uv run focus-tracker run
uv run focus-tracker run --source-spec '{"kind":"synthetic","image_path":"tests/fixtures/face/face_frame.png"}'
```

With no `--source-spec` the app uses the webcam (`{"kind": "camera", "index": 0, "backend": "auto"}`; `--camera-index` picks another device). The camera opens only when a session starts and is released on pause, stop and exit. On Windows `auto` tries DirectShow, then Media Foundation. `--source-spec` takes a JSON object that selects another input for the worker process (`source_from_spec` in `src/focus_tracker/vision/camera.py`):

| kind | keys | Use |
|---|---|---|
| `synthetic` | `image_path`, optional `present`, `absent` (frame counts) | a still image moved through a present, absent, present script |
| `video` | `path`, optional `max_side` | decode a video file you supply |
| `blank` | optional `frames`, `width`, `height` | black frames, for lifecycle tests |

In PowerShell, escape the inner double quotes or put the JSON in a variable. Other app options: `--theme`, `--data-dir`, `--models-dir`.

Other commands:

```
uv run focus-tracker bench [--seconds 10] [--tier eco|balanced|high]
uv run focus-tracker eval tests/fixtures/eval/synthetic_labels.toml
uv run focus-tracker export --format json --out sessions.json [--force]
uv run focus-tracker reset --yes
```

`reset --yes` deletes the database, calibration and local logs. Without `--yes` it deletes nothing.

Build the Windows bundle (PyInstaller is a dev dependency, used only to build):

```
uv run python scripts/build_exe.py
```

The output is `dist/FocusTracker/FocusTracker.exe`. Release checksums and an SBOM are produced by `.github/workflows/release.yml`, which has not been run (see limitations).

Developer checks: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`, `uv run pytest -q -m security tests/security`, `uv run python scripts/size_gate.py`.

## Privacy

What is enforced, and by which test:

- No network from the app. Importing the worker and the heavy libraries loads no network-capable module, and a full pipeline run makes no network attempt: `tests/security/test_no_network.py`. The worker installs a socket tripwire before numpy, OpenCV or ONNX Runtime load.
- No frames or landmarks on disk. The vision and worker code contains no file-writing call, and a full worker run is probed for writes: `tests/security/test_no_frame_persistence.py`.
- No `eval`, `exec`, `pickle`, `shell=True` or similar constructs in the source tree: `tests/security/test_no_forbidden_calls.py`.
- Runtime dependencies are limited to an allowlist, and forbidden packages fail the build: `tests/security/test_dependency_allowlist.py`.
- Model files are verified against pinned SHA-256 hashes at load: `tests/security/test_models_hash.py`.
- SQL is parameterised only: `tests/security/test_sql_parameterised.py`.
- Closing the window stops the capture source and the worker: a UI test under `tests/ui/`.
- Only derived events (state changes, nudges, summaries) are stored locally. `export` writes them to a file you choose and `reset --yes` deletes them. See `docs/PRIVACY.md` and `docs/THREAT_MODEL.md`.

These tests check the code paths that exist. Release on stop, exit, crash and pause is tested against fake sources. With the real webcam on the development laptop, a session opened the camera on start and released it on stop, and the camera reopened afterwards (`docs/PROGRESS.md`).

## How it works

1. A worker process (`python -I -m focus_tracker.worker`) reads frames from a source, runs YuNet face detection, a 478-point face mesh, head pose and a YOLOX phone detector, and sends only small validated signal messages to the app over a pipe.
2. The platform layer reads the foreground application and idle time (Windows through ctypes; an X11 adapter exists; Wayland is reported as unavailable).
3. A pure core state machine turns these signals into Focused, Drifting, Distracted, Away, Paused, Break and Idle, with debouncing, cooldowns, quiet hours and a gentle escalation. No sound is ever played. The transition table is in `docs/ARCHITECTURE.md`.
4. A tier controller picks 5, 12 or 30 frames per second (Eco, Balanced, High). It is not yet connected to the worker.
5. SQLite stores events and summaries locally.

Decisions are recorded in `docs/adr/`.

## Measured performance

From `uv run focus-tracker bench` on one machine (Windows 11, i7-12650HX), 10 s per tier, real models, a synthetic face image, 2 ONNX Runtime threads. CPU is percent of one core. Latencies are p50/p95 in ms. RSS accumulates across tiers within one run.

| Tier | Phone model | fps (achieved/target) | CPU % | RSS MB | detect | landmarks | pose | phone |
|---|---|---|---|---|---|---|---|---|
| eco | yolox_nano | 5.0/5 | 16.6 | 148 | 9.4/9.9 | 11.0/12.7 | 0.6/0.7 | 12.5/14.0 |
| balanced | yolox_nano | 12.0/12 | 55.2 | 153 | 9.8/10.8 | 11.9/14.3 | 0.7/0.9 | 12.5/13.8 |
| high | yolox_s | 20.0/30 | 138.1 | 266 | 8.6/9.9 | 6.5/10.7 | 0.5/0.7 | 122.8/128.5 |

Eco and Balanced are above the 8 to 12 percent CPU budget set in the research report, and High reaches 20 fps, not 30, on this CPU. Battery behaviour was not measured.

Windows bundle `dist/FocusTracker`: 233.9 MiB on disk in 117 files (sum of file sizes, lead rebuild recorded in `docs/PROGRESS.md`), against a 250 MB target and 400 MB cap in ADR 0009. `scripts/scan_bundle.py` fails the build on any package outside the runtime allowlist or any TLS library.

Test suite: the last full gate run and coverage are recorded in `docs/PROGRESS.md`; `core/` branch coverage was 98.8 percent at M1.

## Evaluation

Pending. No real clips have been recorded, so no accuracy, recall or false-alert numbers are published. The harness (`focus-tracker eval`) and its metrics are described in `docs/EVALUATION.md`; the tables it prints for `tests/fixtures/eval/` come from a synthetic script and only show that the harness works. Detection thresholds are untuned initial guesses.

## Known limitations / not exercised

- The webcam was tested on one Windows laptop only. The DirectShow and Media Foundation backends were not compared.
- The tier controller is not wired into the worker.
- Settings are held in memory only and are not saved between runs.
- The calibration wizard is tested offscreen with a fake source only; it has not been used with a real camera.
- The packaged exe runs the worker as `FocusTracker.exe --worker`; it cannot read video files.
- No evaluation on real footage; thresholds are guesses.
- Not verified: a real display session, tray balloons, high DPI.
- Not exercised: Linux and X11 on a real machine, Wayland, POSIX parent-death and AF_UNIX paths, battery behaviour.
- The `v0.1.0` release zip built by GitHub has not been downloaded and run; only the local build was smoke-tested, offscreen. No Linux build or installer is published.
- No screenshots or demo clip are committed.
- The YOLOX-Nano hash is trust on first fetch (ADR 0004). The face mesh ONNX comes from a single third-party upload; our own regeneration from Google's published model has byte-identical weights (tensor names differ).
- PySide6 is used under its LGPL-3.0 option; see `THIRD_PARTY_NOTICES.md`.

## How I'd explain this in an interview

The problem: a student wants a nudge when attention drifts, but a webcam app is a privacy risk. The design starts from what must never happen: frames leaving the process, frames reaching disk, or any network call. I made those properties testable rather than promised. Capture and inference run in a separate worker process with a socket tripwire installed before the heavy libraries load, the worker sends only small validated JSON signals, and security tests probe for writes and network modules.

The decision logic is pure Python with no Qt and no OS calls, driven by injected time. That let me write a state machine with a transition table, a condition evaluator with debouncing and a nudge policy, and test them with scripted scenarios and property tests without a camera. The cost is that real signals are only as good as the models, and the thresholds are guesses until I record real clips.

Supply chain: four runtime dependencies on an allowlist, a committed lockfile with a release-age cooldown, a pinned hash for every model, and tests that fail if a forbidden package appears. I chose ONNX Runtime and OpenCV over MediaPipe to keep the dependency set small and auditable, and regenerated the face mesh model to check the third-party upload.

Measured: the first bench showed ONNX Runtime spin-waiting used about two cores at 5 fps; disabling spinning fixed that. Eco costs 16.6 percent of a core and High 138 percent. Not measured: accuracy on real footage, battery. I would say so before being asked.

## Licence

MIT. See `LICENSE` and `THIRD_PARTY_NOTICES.md`.
