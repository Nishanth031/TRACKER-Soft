# Changelog

All notable changes are recorded here. The format follows Keep a Changelog.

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
