# ADR 0009: Packaging

## Status
Accepted (M9).

## Context
The owner needs a double-clickable Windows build. The bundle must stay inside the size
budget (target 250 MB, cap 400 MB), must contain no network-capable Qt modules, and must
ship with checksums and an SBOM.

## Decision
- **PyInstaller onedir**, driven by `scripts/build_exe.py` (argv list through
  `sys.executable -m PyInstaller`, no shell). The spec is `packaging/focus_tracker.spec`
  and the entry point is `packaging/entry.py`, which adds a default `--models-dir` pointing
  at the models folder inside the bundle. `src/` is untouched.
- **Licence exception.** PyInstaller is GPL-2.0-or-later with the bootloader exception. It is
  a build tool in the dev group only. It is not imported by the app and no PyInstaller
  library code is shipped as a library; the bootloader exception permits distributing
  bundles it produces under any licence. The bundle is therefore not GPL. This is an
  exception to the no-GPL rule, which still applies in full to runtime dependencies.
- **Pruning.** The spec excludes QtNetwork, QtWebEngine*, QtQml and QtQuick*, Qt3D,
  QtMultimedia, tkinter, unittest, pydoc and the banned frameworks. `urllib`, `email` and
  `http` are not excluded: `pathlib` imports `urllib.parse` on Python 3.12, so excluding
  it would break the app. After the build the script deletes translations, qml, examples
  and docs directories, the software OpenGL renderer, and the OpenCV FFmpeg plugin (the
  camera uses the OS backend; the plugin only decodes video files).
- **Checks.** `scripts/scan_bundle.py` fails on banned module or library names and
  telemetry strings, and writes `SHA256SUMS`. `scripts/sbom.py` writes a CycloneDX 1.5
  SBOM of the runtime dependency closure from `uv.lock`. `scripts/size_gate.py --bundle`
  enforces the size budget.
- **Release.** `.github/workflows/release.yml` runs on version tags, builds on Windows,
  runs the checks, smoke-starts the exe, and uploads the zip, `SHA256SUMS` and the SBOM.
  Code signing is out of scope; the README will explain SmartScreen warnings.

## Consequences
- The packaged exe cannot run `eval` or `bench` on video files. Those are developer
  commands run from a source checkout.
- The worker process is not exercised by the bundle smoke test, which starts the UI without
  a camera.
