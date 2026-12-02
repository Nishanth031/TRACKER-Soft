# Architecture

## Overview

Focus Tracker is a local desktop app with two processes. The UI process (PySide6, `src/focus_tracker/ui/`) owns the session controller, the pure core state machine, the platform watchers and the SQLite storage. A worker process (`src/focus_tracker/worker/`) owns the camera and the vision models and returns only derived signals. The app opens no network connection (`docs/PRIVACY.md`). The core (`src/focus_tracker/core/`) has no Qt and no OS calls and takes time as an injected value, so the decision logic is tested without a camera. By default the worker reads the webcam; it is opened only while a session runs.

## Process model

The UI process starts one vision worker (`worker/handle.py`) as a separate isolated interpreter, `python -I -m focus_tracker.worker`. The worker (`worker/__main__.py`, `worker/child.py`) owns the camera and the models, installs the socket tripwire first, exits if the parent dies or stops reading, and sends only validated `SignalFrame` and `WorkerStatus` messages as capped strict JSON in length-prefixed frames over its stdout (`worker/pipe.py`, `worker/protocol.py`). Frames never leave the worker. Details and the import measurement are in ADR 0005.

## Data flow

1. A source selected by `--source-spec` (`vision/camera.py`) yields frames inside the worker process.
2. `vision/pipeline.py` runs YuNet face detection, the 478-point face mesh (`vision/landmarks.py`), head pose (`vision/head_pose.py`), eye openness (`vision/eye.py`) and the phone detector (`vision/phone.py`). Frames are not kept after each pass and are not written anywhere.
3. `worker/child.py` turns each result into a `SignalFrame` (`core/signals.py`). It sends the frame as length-prefixed strict JSON through the pipe (`worker/pipe.py`, `worker/protocol.py`).
4. The UI side reads the frames through `WorkerSource` (`ui/source.py`) into a bounded queue. The oldest frame is dropped when the queue is full.
5. The platform layer (`platform/`) provides an `ActivitySample` with the foreground category and idle seconds. It carries no title unless the user opts in.
6. `ui/controller.py` (`SessionController`) feeds frames and activity samples into the core: conditions (`core/conditions.py`), the state machine (`core/state_machine.py`) and the nudge policy (`core/policy.py`).
7. Events go to an `EventSink` (`core/sink.py`), implemented by `storage/repository.py`, which writes SQLite in the user data directory. Summaries come from `core/summary.py`.
8. Export and reset run from the CLI (`cli.py`) or the Settings page. They use `storage/export.py` and `storage/repository.py`.

Tests: `tests/integration/test_full_session.py` runs a scripted session through the core and storage. `tests/ui/test_session_flow.py` covers the UI path with fake sources.

## Module map

| Path | Role | Tests |
|---|---|---|
| `core/` | Pure logic: state machine, conditions, debounce, policy, calibration, summary, tiers, config, replay | `tests/unit/core/`, `tests/property/`, `tests/integration/test_replay_scenarios.py` |
| `vision/` | Source abstraction, detectors, landmarks, head pose, eye openness, model hash check (`models.py`) | `tests/unit/vision/`, `tests/security/test_models_hash.py`, `tests/security/test_landmark_parity.py` |
| `worker/` | Worker entry point, child loop, parent handle, pipe, protocol, socket tripwire, parent watch | `tests/unit/worker/`, `tests/security/test_no_network.py`, `tests/integration/test_worker_clip.py` |
| `platform/` | Window, idle, notifier and power adapters behind interfaces, with fakes (`fakes.py`) | `tests/unit/platform/` |
| `storage/` | SQLite, migrations, repository, export, delete, paths, logs, calibration store | `tests/unit/storage/`, `tests/security/test_sql_parameterised.py` |
| `ui/` | PySide6 screens and controller. Imports `core` and `storage`, not worker internals | `tests/ui/` |
| `cli.py`, `__main__.py`, `bench.py`, `eval.py` | Commands: `run`, `bench`, `eval`, `export`, `reset` | `tests/unit/test_cli.py`, `tests/unit/test_bench.py`, `tests/unit/test_eval.py` |
| `scripts/` | Developer tools. Only `fetch_models.py` uses the network | `tests/unit/test_size_gate.py`, `tests/unit/test_check_binaries.py`, `tests/unit/test_check_action_pins.py` |
| `models/` | ONNX files (the optional `yolox_s` is fetch-only) and `manifest.toml` | `tests/security/test_models_hash.py` |

## Key decisions

- [ADR 0001](adr/0001-stack.md): PySide6-Essentials, ONNX Runtime, opencv-python-headless and numpy. DirectML is deferred.
- [ADR 0002](adr/0002-dependency-bans-and-allowlist.md): runtime allowlist and forbidden packages. Enforced by `tests/security/test_dependency_allowlist.py`.
- [ADR 0003](adr/0003-supply-chain.md): committed lockfile, `uv sync --locked`, release cooldown through `exclude-newer`, and actions pinned to commit SHAs.
- [ADR 0004](adr/0004-models.md): models pinned by SHA-256 in `models/manifest.toml`. The check and the session build use the same bytes. YOLOX-Nano is trusted on first fetch. Enforced by `tests/security/test_models_hash.py`.
- [ADR 0005](adr/0005-worker-ipc.md): the worker is a separate interpreter started with `-I`. The socket tripwire is installed before numpy, OpenCV or ONNX Runtime load. Frames are length-prefixed strict JSON, and nothing is pickled. Tested by `tests/unit/worker/test_tripwire.py` and `tests/integration/test_worker_clip.py`.
- [ADR 0006](adr/0006-platform-adapters.md): `ctypes` only on Windows, with no pywin32. The core receives categories, not titles. Wayland is reported as unavailable. X11 is not exercised.
- [ADR 0007](adr/0007-tiering.md): a pure tier controller with hysteresis and a user override. It is not yet wired into the worker. Spin-wait is disabled in ONNX Runtime sessions.
- [ADR 0008](adr/0008-ui.md): frames never reach the UI. The camera is stopped on pause, stop, session end, failure and window close. Nudges are silent. There is no keep-running tray mode.
- [ADR 0009](adr/0009-packaging.md): PyInstaller onedir build with pruned Qt modules and bundle checks. The packaged exe cannot read video files.

## Interview notes

The longer answer is in the README section "How I'd explain this in an interview". The points below are not repeated there.

- The tripwire is a guard rail, not a sandbox. `docs/THREAT_MODEL.md` lists what it cannot stop. Use that list when asked about the threat model.
- Worker lifetime is tested with a real hard kill. `tests/integration/test_worker_clip.py` (`test_a_hard_killed_parent_does_not_leave_the_worker_holding_the_camera`) checks that the camera is released.
- The model hash is checked on the same bytes that build the ONNX session. This closes the gap between checking a file and opening it (ADR 0004).
- Where a measured number misses its target (Eco and Balanced CPU, High at 20 fps), the README reports it as measured. Keep it that way when describing the project.

## Core state machine

Source: `docs/plans/M1.md`, sections 6 and 7. The core is tick-driven. All timing uses injected monotonic seconds. Wall-clock time is used only for quiet hours.

### State transition table

Evaluated each tick; first matching row wins. "C(x)" = reason x CONFIRMED, "P(x)" = PENDING, "any" excludes LOOKING_DOWN when reading mode is on.

| # | From | Trigger | To | Events |
|---|---|---|---|---|
| 1 | IDLE | START | FOCUSED | SESSION_STARTED, TRANSITION |
| 2 | any non-IDLE | STOP | IDLE | TRANSITION, SESSION_ENDED; all debouncers and policy reset |
| 3 | FOCUSED/DRIFTING/DISTRACTED/AWAY | PAUSE | PAUSED | TRANSITION (prior state remembered only for reporting) |
| 4 | PAUSED | RESUME | FOCUSED | TRANSITION; evaluator reset, so conditions re-accumulate from zero |
| 5 | FOCUSED/DRIFTING/DISTRACTED/AWAY | BREAK(d) | BREAK | TRANSITION; break ends at now + d (default 300 s) |
| 6 | BREAK | END_BREAK or elapsed | FOCUSED | TRANSITION; evaluator reset |
| 7 | PAUSED/BREAK/IDLE | any Conditions | unchanged | none (conditions ignored) |
| 8 | active (FOCUSED/DRIFTING/DISTRACTED/AWAY) | C(ABSENT) | AWAY | TRANSITION(reason=ABSENT); no nudge |
| 9 | active | C(PHONE) > C(APP) > C(LOOKING_AWAY) > C(LOOKING_DOWN) > C(DROWSY) | DISTRACTED | TRANSITION(reason=top); policy: rising-edge NUDGE CUE (DROWSY: break-suggestion CUE) |
| 10 | DISTRACTED | top confirmed reason changes | DISTRACTED | no transition; reason change recorded as detail on next nudge only |
| 11 | FOCUSED | any P(x) | DRIFTING | TRANSITION(reason=x); no nudge |
| 12 | DRIFTING/DISTRACTED/AWAY | all reasons NONE (clear_s applied by the condition evaluator) | FOCUSED | TRANSITION |
| 13 | DISTRACTED | no C but some P | DRIFTING | TRANSITION (de-escalation; escalation timer resets) |
| 14 | AWAY | face back, others NONE (clear_s applied by the condition evaluator) | FOCUSED | TRANSITION |
| 15 | any | SET_READING_MODE(b) | unchanged | no event; LOOKING_DOWN levels dropped immediately if b |
| 16 | DISTRACTED (stays) | continuous >= notify_after_s / prompt_after_s | DISTRACTED | NUDGE NOTIFY / PROMPT (PROMPT only if prompt_enabled) |

Notes:

- Returning to FOCUSED waits for the condition to be clear for `clear_s` (2 s) in the condition evaluator only. The state machine adds no second wait (rows 12 and 14).
- Phone verdict: CONFIRMED steps to PENDING after 2 s, then to NONE after a further 2 s.
- Policy gates every NUDGE: quiet hours give NUDGE_SUPPRESSED("quiet_hours"); same reason fired less than `cooldown_s` ago gives NUDGE_SUPPRESSED("cooldown"); any nudge less than `min_gap_s` ago gives NUDGE_SUPPRESSED("min_gap").
- Escalation timers (row 16) count only continuous DISTRACTED time.
- No sound, no alarm, at any level.

### Defaults

All defaults are initial guesses. They are to be retuned from the M8 evaluation.

| Section | Key | Default |
|---|---|---|
| thresholds | face_min_conf | 0.6 |
| thresholds | drift_onset_s | 1.5 |
| thresholds | clear_s | 2.0 |
| thresholds | stale_after_s | 3.0 |
| thresholds | absent_s | 5.0 |
| thresholds | looking_away_s | 6.0 |
| thresholds | looking_down_s | 20.0 |
| thresholds | app_s | 10.0 |
| thresholds | yaw_margin_deg | 25.0 |
| thresholds | pitch_margin_deg | 20.0 |
| thresholds | iris_off_x | 0.6 |
| thresholds | phone_k | 2 |
| thresholds | phone_n | 3 |
| thresholds | phone_min_conf | 0.45 |
| thresholds | phone_min_area | 0.004 |
| thresholds | ear_closed_ratio | 0.6 |
| thresholds | perclos_window_s | 60.0 |
| thresholds | perclos_min_data_s | 30.0 |
| thresholds | perclos_drowsy | 0.30 |
| thresholds | idle_away_s | 120.0 |
| uncalibrated | yaw_margin_deg | 30.0 |
| uncalibrated | pitch_margin_deg | 25.0 |
| uncalibrated | duration_scale | 1.5 |
| policy | cooldown_s | 120.0 |
| policy | min_gap_s | 30.0 |
| policy | notify_after_s | 60.0 |
| policy | prompt_after_s | 300.0 |
| policy | prompt_enabled | true |
| policy | drowsy_cooldown_s | 600.0 |
| quiet_hours | windows | [] (example: "22:00-07:00") |
