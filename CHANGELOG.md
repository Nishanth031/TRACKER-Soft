# Changelog

All notable changes are recorded here. The format follows Keep a Changelog.

## 0.1.2

- Time in apps on the distracting list now counts against focus (Windows foreground-app and idle watchers; window titles are never read).
- Settings are saved to `settings.toml` in the data folder and apply to the next session.
- The worker follows the chosen tier (Auto, Eco, Balanced, High) and runs at below-normal priority.
- The worker never writes bytecode (`.pyc`) files; on a fresh checkout it used to, which the no-persistence test caught.
- Lower CPU: OpenCV is capped at two threads and EcoQoS is not requested. On the development laptop's webcam Eco fell from 50.5 to 15.1 percent of one core and Balanced from 189.7 to 32.7.

## 0.1.1

- The app now uses the webcam by default (`--camera-index` picks another device). In 0.1.0 the camera never opened.
- The packaged exe starts its worker as `FocusTracker.exe --worker`, with the network tripwire installed before any heavy import.
- mypy now passes on Linux for the Windows-only platform code.

## [0.1.0]

First release, tagged `v0.1.0` on 3a7981c after CI passed on GitHub. The release workflow published `FocusTracker-windows.zip`, an SBOM and checksums.

### Added
- Core logic: state machine, condition evaluator, nudge policy, TOML config, replay.
- SQLite storage with migrations, JSON and CSV export, delete-all, local redacted logs.
- Models pinned by SHA-256 in `models/manifest.toml` (YuNet, YOLOX-Nano, a 478-point face mesh, optional YOLOX-S), with `fetch_models.py` and `verify_models.py`.
- Vision pipeline and a worker process with a socket tripwire and length-prefixed JSON over pipes.
- Platform adapters: Windows window and idle watchers, notifier, X11 adapter, Wayland reported as unavailable, fakes.
- Tier controller, power helpers and `focus-tracker bench`.
- PySide6 UI shell: start, session, summary, history and settings screens, light and dark themes.
- Calibration core and session summary.
- Evaluation harness (`focus-tracker eval`).
- Windows bundle build script, SBOM script, bundle scanner and size gate.
- `scripts/gen_notices.py` and generated `THIRD_PARTY_NOTICES.md`.
- Issue templates.

### Known gaps
- Live camera capture, the calibration screen and persistent settings are not implemented.
- Thresholds are untuned; no evaluation on real clips.
