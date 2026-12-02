# ADR 0001: Technology stack

Status: accepted (M0). Versions checked 2026-12-02 against the PyPI index; see `docs/research/M0-versions.md`.

## Context

The product is a native desktop app for Windows 11 (primary) and Linux. It must run on CPU-only laptops, make no network connections, and keep the installed size within 250 MB (hard cap 400 MB). The runtime dependency set must be small enough to review by hand.

## Decision

- Python 3.12, managed with uv. `requires-python = ">=3.12,<3.13"`.
- PySide6-Essentials for the UI (Qt for Python). Not PySide6 (the full meta-package) and not PySide6-Addons, which add modules the app does not use.
- ONNX Runtime (the CPU `onnxruntime` package) for model inference.
- opencv-python-headless for capture, resizing, face detection (YuNet) and head pose. Not `opencv-python`, which ships GUI bindings and conflicts with the headless build.
- numpy for array work, including NMS for the phone detector.
- hatchling as the build backend. It is used at build time only and is not a runtime dependency.

Runtime closure resolved by `uv lock` under the cooldown:

| Package | Version |
|---|---|
| flatbuffers | 25.12.19 |
| numpy | 2.5.5 |
| onnxruntime | 1.32.0 |
| opencv-python-headless | 5.1.0.95 |
| packaging | 26.4 |
| protobuf | 7.36.2 |
| pyside6-essentials | 6.12.0 |
| shiboken6 | 6.12.0 |

### PySide6 licensing

PySide6-Essentials is licensed LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only. We use it under LGPL-3.0: the Qt libraries are linked dynamically, are not modified, and are shipped as separate files that a user can replace. The brief (MASTER_PROMPT section 1, rule 4) bans GPL-licensed dependencies and, in rule 5, allowlists PySide6-Essentials. These two statements are in tension because the package is dual-licensed with GPL options. We resolve it by taking the LGPL-3.0 option and record the discrepancy here. The packaging step (M9) must keep the Qt libraries dynamically linked and replaceable, and `THIRD_PARTY_NOTICES.md` (M10) must carry the LGPL text.

### DirectML deferred

DirectML is not part of M0. It moves to the stretch list, which MASTER_PROMPT section 11 already names as the place for a DirectML opt-in.

- `onnxruntime-directml` and `onnxruntime` both install the `onnxruntime` import package, so they cannot be co-installed.
- uv `conflicts` can declare that two extras or groups exclude each other. It cannot exclude a base dependency, and `onnxruntime` is a base dependency.
- The latest `onnxruntime-directml` on the index is 1.24.4, against 1.32.0 for `onnxruntime`.
- `onnxruntime-directml` declares `sympy` as an unconditional dependency, which also pulls `mpmath`. This enlarges the runtime closure.

## Alternatives

- Electron or Tauri: rejected. The brief requires a native Qt app with no web view, and a bundled browser engine is a large attack and size surface.
- MediaPipe: rejected. It is on the forbidden list (ADR 0002).
- Full PySide6 or PySide6-Addons: rejected for size and for unused modules.
- Making `onnxruntime` itself an extra so the DirectML build can replace it: rejected for M0. It breaks the plain `uv sync` path and the allowlist test would have to model two mutually exclusive bases.
- setuptools or flit as build backend: viable. hatchling was chosen as a small, widely used backend that uv supports directly.

## Consequences

- The closure has eight packages, all with published wheels for Windows and Linux on CPython 3.12 according to the PyPI listing.
- GPU opt-in is not available until the stretch work. CPU inference is the only supported path in v1.
- The LGPL choice constrains packaging: no static linking of Qt, no modified Qt, and a documented way to replace the libraries.
- The allowlist test (`tests/security/test_dependency_allowlist.py`) fails if the closure grows beyond the approved set.
- Not verified here: wheel contents, bundled third-party libraries inside the OpenCV wheel (it bundles FFmpeg, which is LGPL), and runtime network behaviour of the dependencies. These are tracked for M9 and M10.
