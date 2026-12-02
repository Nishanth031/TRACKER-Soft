# ADR 0002: Dependency bans and allowlist

Status: accepted (M0).

## Context

The app handles webcam frames and must not transmit anything. Every dependency is code that runs with the user's privileges and can add network paths, large binaries or licence obligations. The brief fixes a short allowlist and a forbidden list. This ADR records the reasons and the process for changing either.

## Decision

The machine-readable policy is `tests/security/approved_runtime_packages.toml`. A test computes the runtime closure of `uv.lock` (runtime dependencies plus the declared extras, ignoring dependency groups) and fails if it contains a forbidden name or any package that is not approved. Changing the policy file requires updating this ADR in the same change.

### Allowlist (direct runtime dependencies)

PySide6-Essentials, onnxruntime, numpy, opencv-python-headless, and the standard library. `onnxruntime-directml` is deferred (ADR 0001).

### Approved transitive closure

Taken from the first lock, versions as resolved on 2026-12-02. Licences are as declared on PyPI and were not independently audited.

| Package | Version | Licence | Why it is present |
|---|---|---|---|
| flatbuffers | 25.12.19 | Apache-2.0 | Required by onnxruntime |
| numpy | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | Direct |
| onnxruntime | 1.32.0 | MIT | Direct |
| opencv-python-headless | 5.1.0.95 | Apache-2.0 (wheel bundles other libraries) | Direct |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause | Required by onnxruntime |
| protobuf | 7.36.2 | BSD-3-Clause | Required by onnxruntime |
| pyside6-essentials | 6.12.0 | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only, used under LGPL-3.0 | Direct |
| shiboken6 | 6.12.0 | same as PySide6 | Required by pyside6-essentials |

`sympy` and `ml_dtypes` are optional extras of onnxruntime and are not in the closure.

### Forbidden packages

| Package | Reason |
|---|---|
| mediapipe | Upstream telemetry behaviour has been reported (issue 6291); large dependency tree. Not re-verified in M0. |
| ultralytics | Its PyPI releases were compromised in December 2024 (advisory PYSEC-2024-154); AGPL licence; pulls torch. |
| torch, torchvision | Large (hundreds of MB), pickle-based model format, not needed for ONNX inference. |
| tensorflow, tensorflow-cpu, tensorflow-intel, tflite-runtime | Same size and format concerns; TFLite is not an allowed runtime model format. |
| onnxruntime-gpu, any `nvidia-*` or `cuda-*` wheel | Large CUDA payloads, and the discrete GPU must never be woken without opt-in. |
| opencv-python, opencv-contrib-python | Conflicts with opencv-python-headless and adds GUI libraries. |
| pyside6, pyside6-addons | Unused Qt modules and size. |
| requests, sentry-sdk, posthog, mixpanel, segment-analytics-python | Network clients and telemetry or analytics SDKs. The app has no network code. |
| Any AGPL or GPL package | Licence incompatibility with MIT distribution. See the PySide6 note in ADR 0001. |

### Dev-only tools

Development tools are not shipped and are outside the runtime closure, so the closure test does not apply to them. Two have copyleft licences and stay dev-only:

- pyinstaller: GPL-2.0-or-later with a bootloader exception that permits bundling non-GPL programs. It builds the release and is not included in it.
- hypothesis: MPL-2.0, used in tests only.

### Process for adding a runtime dependency

1. Write an ADR section with the package, version, licence, size and the reason the standard library or an allowlisted package cannot do the job.
2. Check that it makes no network calls and is not on the forbidden list.
3. Run `uv add`, then add the package and any new transitive packages to the policy file.
4. Run `uv run pytest -q -m security tests/security`.

## Alternatives

- Review dependencies by hand without a test: rejected; it does not catch transitive additions.
- Ban by licence scanner alone: rejected; it does not catch telemetry or size problems.
- Allow dev-time GPL tools under a documented exception: adopted for dev-only tools, with the closure test as the boundary.

## Consequences

- Any new runtime package, direct or transitive, fails CI until it is reviewed and recorded.
- A forbidden package added to a dev group does not fail the runtime test, so dev group changes still need human review.
- The Claude hook that blocks `uv add` of unapproved packages is a convenience. The CI test is the enforcement.
