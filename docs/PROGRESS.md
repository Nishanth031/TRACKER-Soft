# Progress

## How to read

One section per milestone, newest last. Each section lists what was done, the commands run and their real results, and anything not verified.

## M0 Foundations

Status: done locally on Windows 11 (2026-12-02). CI not run: no GitHub remote or `gh` auth yet.

What changed: repo skeleton, `pyproject.toml` (Python 3.12, `exclude-newer = 2026-11-25`), `uv.lock`, allowlist and forbidden-package tests, Claude Code hooks and settings, size and binary gates, pre-commit config, CI workflow pinned to commit SHAs, licence, `CLAUDE.md`, doc skeletons, ADRs 0001 to 0003.

Gate results (verifier run, local Windows):

| Gate | Result | Detail |
|---|---|---|
| ruff check | pass | All checks passed |
| ruff format --check | pass | 56 files already formatted |
| mypy | pass | no issues in 16 source files |
| pytest -q --cov | pass | 128 passed, 1 skipped (symlinks unavailable on this machine) |
| tests/security | pass | 4 passed |
| pip-audit (runtime export) | pass | No known vulnerabilities found |
| size gate | pass | repo total 372.2 KB |
| check_action_pins | pass | 1 workflow file |
| check_binaries | pass | 74 files |
| verify_models | not applicable | arrives in M3 |

Coverage: whole package 77% (22 statements; `__main__.py` uncovered). `core/` has no statements yet.

Allowlist failure demo: a scratch copy of `uv.lock` with `mediapipe` added as a runtime dependency made 3 of 4 allowlist tests fail with `forbidden package in runtime closure: mediapipe`. The real lock passes 4 of 4.

Runtime closure (8): flatbuffers 25.12.19, numpy 2.5.5, onnxruntime 1.32.0, opencv-python-headless 5.1.0.95, packaging 26.4, protobuf 7.36.2, pyside6-essentials 6.12.0, shiboken6 6.12.0.

Open items:
- CI on Windows and Ubuntu not exercised (needs a GitHub repo).
- DirectML extra deferred (ADR 0001): it cannot be installed alongside `onnxruntime`.
- The Stop hook has not been exercised end to end through Claude Code.
- If `.claude/settings.json` exists without the hook scripts, the PreToolUse hook blocks every command.

## M1 Core logic

Status: gates passed locally on Windows 11 (2026-12-02). CI not run. Scope is core only: no camera and no OS activity capture; inputs are scripted or fake signals.

What changed: core logic under `src/focus_tracker/core/` per `docs/plans/M1.md` (state machine, condition evaluator, nudge policy, config, replay).

Gate results (verifier run, local Windows):

| Gate | Result | Detail |
|---|---|---|
| ruff check | pass | All checks passed |
| ruff format --check | pass | 86 files already formatted |
| mypy | pass | no issues in 27 source files |
| pytest, HYPOTHESIS_PROFILE=ci (full suite) | pass | 391 passed, 1 skipped (symlinks) |
| tests/integration | pass | 11 passed (10 scripted scenarios plus an uncalibrated variant) |
| purity test | pass | importing core loads none of PySide6, cv2, numpy, onnxruntime, socket, urllib, http, ssl |
| tests/security | pass | 4 passed |

Coverage: `focus_tracker.core` 98.80% branch coverage. `--cov-fail-under=90` met.

Decisions:
- `defaults.toml` is read with plain `open`, not `importlib.resources` as the plan states. `importlib.resources` pulls in `urllib`, which core must not load.
- Escalation is timed from entering DISTRACTED. It is cut short when an opening cue is suppressed.
- DROWSY gives one break suggestion and never escalates.
- Away gives no nudge.

Open items:
- Thresholds are untuned initial guesses until evaluation clips exist. Retune from the M8 evaluation.
- The test `test_idle_only_before_start_or_after_stop` was close to vacuous. The lead made it strict, and it then found that stopping emits the move to Idle before SESSION_ENDED; the test now requires exactly that order.
- Not exercised: camera input, real OS activity signals, real-hardware runs, CI on Windows and Ubuntu.

## M2 Storage and CLI

Status: gates passed locally on Windows 11 (2026-12-02). CI not run. An independent review found nothing blocking. Its 3 important and 6 minor findings were fixed, each with a test.

What changed: SQLite storage (WAL, numbered migrations, parameterised SQL only), an `EventSink` protocol, JSON and CSV export, delete-all with checkpoint and VACUUM, local rotating logs with an allowlist redaction filter, and the CLI commands `export` and `reset`. `run`, `bench` and `verify` exit 2 with "not implemented yet".

| Gate | Result | Detail |
|---|---|---|
| ruff check / format | pass | 104 files formatted |
| mypy | pass | no issues in 34 source files |
| pytest, HYPOTHESIS_PROFILE=ci | pass | 535 passed, 2 skipped (symlinks; POSIX permission bits) |
| coverage | pass | package 98% branch; storage 95.9% (`--cov-fail-under=90`) |
| size gate | pass | |

CLI smoke on an empty scratch data dir: `export` exits 1 with "No data recorded yet; nothing to export.", `reset --yes` says "Nothing to delete.", and no data dir is created.

Review fixes:
- Log redaction is now an allowlist, and short titles such as "Inbox" are redacted.
- `reset` deletes corrupt, locked or newer-schema databases by their known file names.
- `cli` and `__main__` no longer import `pathlib` (purity test extended to them).
- Exports use an exclusive temp file and never overwrite without `--force`.
- JSON export rejects non-finite numbers.
- `export` and `reset` create nothing on a clean machine.
- Windows UNC and driveless data dirs are rejected.
- Row counts and snapshots read inside one transaction.

Decisions: storage uses `os.path` because `pathlib` imports `urllib.parse` on Python 3.12, and it uses its own rotating handler because `logging.handlers` imports `socket` and `pickle` (both checked on this interpreter). A read-only export leaves empty `-wal` and `-shm` files beside the database, because SQLite needs them to read a WAL database.

Open items: the POSIX permission test was not exercised on this host. The stop-gate hook now decodes subprocess output as UTF-8 (it crashed on cp1252 output before).
## Gate run for M3 to M7 (2026-12-02, lead, Windows 11, i7-12650HX)

| Gate | Result |
|---|---|
| `ruff check .` | All checks passed |
| `ruff format --check .` | 213 files already formatted |
| `mypy` | no issues in 84 source files |
| `pytest -q --cov --cov-branch` (HYPOTHESIS_PROFILE=ci) | 1008 passed, 4 skipped (platform-specific), total coverage 91% |
| `pytest -q -m security tests/security` | 43 passed (implementer run) |
| `scripts/verify_models.py` | 3 models OK, yolox_s fetched and verified (optional) |
| `scripts/size_gate.py` | PASS |

CI not run: no GitHub auth.

## M3 Models, vision, worker

- Models pinned in `models/manifest.toml`: YuNet 2023mar, YOLOX-Nano, 478-point face mesh (sha256 d16e5a55...31e3e9). The face mesh weights are byte-identical to our own regeneration from Google's `.task` (docs/research/M3-facemesh-regen.md).
- Landmark parity test passes against a TF 2.22.0 reference that the owner ran by hand (tests/fixtures/face/PROVENANCE.md).
- The worker is a `python -I -m focus_tracker.worker` subprocess with length-prefixed JSON over its pipes. The tripwire is installed before numpy, cv2 or onnxruntime load. Measured worker import set: 280 modules, with no multiprocessing, subprocess, urllib, http, ssl, email, asyncio or pathlib.
- Reviewer pass done. Findings fixed: tripwire gaps (sendto, sendmsg, gethostby*, getnameinfo, `_socket`), the worker staying alive after a parent kill (now under 5 s, tested with a real hard kill), crash status and stderr, stale provenance, a stronger persistence probe.
- Not exercised: the POSIX parent-death and AF_UNIX paths. `ndarray.tofile` cannot be wrapped; the probe covers it through `open`, the audit hook and directory listings.

## M4 Platform adapters

- Windows ctypes window and idle watchers, notifier, classifier, X11 adapter (no new dependency), Wayland reported as unavailable, fakes.
- Real Windows sample on this machine: the foreground app was read (`claude.exe`) and idle time read 152 s.
- Not measured: the DSHOW vs MSMF camera comparison (no live camera source exists yet). X11 and Linux not exercised on a real OS.

## M5 Tiers and bench

- `core/tiers.py` (Eco 5 fps, Balanced 12, High 30; hysteresis and battery caps), `platform/power.py` (priority, EcoQoS, battery, CPU meter; Windows calls tested for real), `focus-tracker bench`, ADR 0007.
- The first bench showed ONNX Runtime spin-wait using about 2 cores at 5 fps. `create_session` now sets `session.intra_op.allow_spinning=0`.
- Bench after that change (lead run, 10 s per tier, real models, synthetic face fixture, 2 ORT threads; CPU is percent of one core; latencies p50/p95 ms):

| Tier | Phone model | fps | CPU % | RSS MB | detect | landmarks | pose | phone |
|---|---|---|---|---|---|---|---|---|
| eco | yolox_nano | 5.0/5 | 16.6 | 148 | 9.4/9.9 | 11.0/12.7 | 0.6/0.7 | 12.5/14.0 |
| balanced | yolox_nano | 12.0/12 | 55.2 | 153 | 9.8/10.8 | 11.9/14.3 | 0.7/0.9 | 12.5/13.8 |
| high | yolox_s | 20.0/30 | 138.1 | 266 | 8.6/9.9 | 6.5/10.7 | 0.5/0.7 | 122.8/128.5 |

- Eco is cheaper than High. Eco and Balanced are above the report's 8 to 12% budget, and High with YOLOX-S reaches 20 fps, not 30, on this CPU. RSS is cumulative across tiers in one run.
- Not done: the tier controller is not yet wired into the worker. Battery behaviour not measured.

## M6 UI shell

- PySide6 screens (start, in session, summary, history, settings, calibration slot), light and dark tokens, tray only when available with an in-window banner fallback, ADR 0008.
- Tests: every screen launches offscreen, a full fake session flow, WCAG AA contrast on every token pair, closing the window calls `stop()` on the source and the worker handle, no network modules loaded.
- Not done: settings are held in memory only; no live camera source exists, so without `--source-spec` the app shows "Camera off". Not verified: a real display, tray balloons, high DPI.
- Reviewer pass: pending.

## M7 Calibration and summary (core half)

- `core/calibrate.py` (three phases, robust median, per-phase failure reasons), `core/summary.py`, `storage/calibration_store.py` (atomic JSON, strict validation).
- `tests/integration/test_full_session.py`: a scripted 72 s session through the real core and storage gives the expected summary, and calibration offsets change the outcome.
- Calibration thresholds are starting values, not measurements.
- Calibration wizard screen (b239f32) and app wiring (357e115): the saved calibration loads at startup; a load failure shows one line and continues uncalibrated. Offscreen tests with a fake source and clock only.

## M6 review fixes (357e115)

Reviewer found 6 important and 3 minor issues, nothing blocking. Fixed: a failed source start left the UI stuck in "running"; reader-thread exceptions were silent; the camera handle could be stopped while the reader was mid-read (the handle is now stopped first, then the reader joined); the frame queue was unbounded and leaked frames into the next run (now bounded at 256 and drained); the contrast test now derives its pairs from the stylesheet rules; the repository always closes. Lead check: the pipe channel guards its inbox with one condition, so an overlapping read during stop cannot corrupt it. Not tested: `app.main` itself (blocks in `exec()`).

## M8 Evaluation harness (70de73e)

- `focus-tracker eval <labels.toml> [--predictions ...]` prints per-state precision, recall, F1, a confusion matrix, onset latency and false nudges per hour (docs/EVALUATION.md).
- Only a synthetic scripted fixture is included. Real results are pending recorded clips; none are published.

## M9 Packaging (05ebf7a)

- PyInstaller 6.22.3 onedir, dev-only build tool (GPL-2.0-or-later with the bootloader exception; ADR 0002, 0009). OpenCV's FFmpeg plugin is pruned, so the packaged exe cannot read video files.
- Lead rebuild after the UI fixes: `scripts/build_exe.py` completed; bundle 236.6 MiB, 124 files; `size_gate.py --bundle` PASS; `scan_bundle.py` PASS (wrote dist/SHA256SUMS).
- Lead smoke test of `dist/FocusTracker/FocusTracker.exe` with `QT_QPA_PLATFORM=offscreen` and a temp `--data-dir`: alive after 8 s, 54 MB working set, empty stderr, created only the SQLite database files. No camera or worker ran (no `--source-spec`), and a visible window was not checked.
- Final review (M9) found `yaml` and `charset_normalizer` (outside the runtime allowlist) and the TLS libraries in the bundle; the name-only scan had missed them. Fixed: spec excludes, and `scan_bundle.py` now fails on any `_internal` package outside the allowlist and on TLS or asyncio binaries (tested). The new scan failed the old bundle on those four entries. Lead rebuild: 233.9 MiB, 117 files, scan PASS, size gate PASS, exe alive after 8 s offscreen with empty stderr.
- Known gap: the frozen exe cannot launch the worker (`sys.executable -I -m ...` points at the app). Irrelevant until a live camera source exists; recorded in README and LIMITATIONS.
- The review did not finish: camera release per path, tripwire ordering and ADR text were not re-reviewed at M9 (they were covered by the M3 review and the security suite, 43 passed).
- Not done: Linux AppImage, installer; the release workflow has never run on GitHub.

## M10 Docs and 0.1.0

- README, CHANGELOG, generated THIRD_PARTY_NOTICES (`scripts/gen_notices.py --check` in tests), issue templates, version 0.1.0.
- Not verified: the README steps from a clean clone; CI on GitHub (no auth).

## Final gate run for 0.1.0 (2026-12-02, lead, Windows 11, i7-12650HX)

| Gate | Result |
|---|---|
| `uv sync --locked` | ok |
| `ruff check .` | All checks passed |
| `ruff format --check .` | 227 files already formatted |
| `mypy` | no issues in 89 source files |
| `pytest -q --cov --cov-branch` (HYPOTHESIS_PROFILE=ci, offscreen) | 1053 passed, 4 skipped, total coverage 91% |
| `pytest -q -m security tests/security` | 43 passed |
| `scripts/verify_models.py` | 3 models OK, yolox_s verified (optional) |
| `scripts/size_gate.py` (repo) | PASS |
| `scripts/gen_notices.py --check` | exit 0 |
| `pip-audit` | no known vulnerabilities (the local package itself is not on PyPI) |
| bundle: `scan_bundle.py` and `size_gate.py --bundle` | PASS, PASS (233.9 MiB, 117 files) |

CI not run: no GitHub auth. Nothing pushed.

## GitHub CI and the v0.1.0 release (2026-12-02)

- Pushed to github.com/Nishanth031/TRACKER-Soft. Before the first push, the Claude co-author trailer was removed from every commit message at the owner's request; all commits are authored by the owner.
- First CI run on 3b4f916 (run 46879850576): 9 of 10 jobs passed (tests, security, size, lint, audit on Ubuntu and Windows). `typecheck` failed: mypy on Ubuntu could not see the Windows-only ctypes calls in `platform/power.py` and `platform/windows.py` (15 errors, reproduced locally with `mypy --platform linux`).
- Fix 3a7981c: look up `ctypes.get_last_error` and `set_last_error` per call and annotate the kernel32 handle as `Any`. mypy passes for Linux and Windows locally. CI on 3a7981c: success.
- Tagged `v0.1.0` on 3a7981c. Release workflow run 46880696502: success. Published assets: `FocusTracker-windows.zip` (91.1 MB), `sbom.cdx.json`, `SHA256SUMS`, `SHA256SUMS-release.txt`.
- Not verified: the zip built by GitHub has not been downloaded and run. No Linux AppImage or installer.

## Live webcam and frozen worker (2026-12-02)

- The owner reported that the 0.1.0 app never used the camera. Cause: no webcam source existed, the UI fell back to an idle source, and the frozen exe could not start the worker.
- Added `kind: camera` (`LiveCameraSource`; Windows tries DSHOW, MSMF, then ANY; buffer 1, 640x480 requested). The UI defaults to it, with `--camera-index`. The frozen exe runs the worker as `FocusTracker.exe --worker`, dispatched in `packaging/entry.py` before any heavy import; `worker/launcher.py` installs the tripwire before importing `child`.
- Real webcam, source tree, worker only (implementer run): 63 and 58 frames in two 5 s runs (12.4 and 11.3 fps), clean `stopped:released` each time, camera reopened on the second run.
- Real webcam, frozen `dist/FocusTracker/FocusTracker.exe --worker` (implementer run): 59 and 60 frames in two 5 s runs, clean release both times.
- Lead end-to-end run, 15 s, real webcam through the worker, `Session` and `SessionController`: 162 frames (about 11 fps), 127 with a face, median absolute yaw 13 degrees; the state held FOCUSED throughout, which matches a person at the desk; the source was inactive after stop. Only counts were printed and nothing was saved.
- Gates: ruff, format (228 files), mypy on Windows and Linux (90 files), pytest 1070 passed and 4 skipped, security 43 passed, bundle scan and size gate PASS.
- Not verified: a full session in the visible exe window; AWAY and DISTRACTED transitions on the real camera (the person stayed at the desk during the runs).

## Windows wiring: activity, saved settings, tiers in the worker (2026-12-02)

- Owner asked to finish Windows first and set Linux aside (Linux CI still runs).
- The UI passes an `ActivityMonitor` (real Windows window and idle watchers, distracting-apps list, titles never requested) to each session; failures show one line. Settings are saved to `settings.toml` in the data dir and applied to new sessions; the tier choice goes to the worker spec. Tested with fakes and a temp dir only.
- The worker runs `TierController`, paces frames to the tier, follows `phone_every` and the phone model, lowers its priority and reports the tier as a status.
- EcoQoS is not requested and OpenCV threads are capped at 2; measured table in ADR 0007 (Eco 15.1 percent, Balanced 32.7, High 93.6 of one core on the real webcam, down from 50.5, 189.7 and 229.7).
- A hard kill of the measuring parent left no worker running 6 s later (parent-death watch with the real camera).
- Gates: ruff, format (236 files), mypy on Windows and Linux (94 files), pytest 1123 passed and 4 skipped, security 43 passed, size gate PASS.
- Not verified: Auto mode on the real camera, energy and battery, the real Windows watchers inside the running app.
