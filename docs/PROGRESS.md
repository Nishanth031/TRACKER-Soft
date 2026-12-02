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
