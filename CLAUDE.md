# Focus Tracker: agent guide

Local-only desktop app. It uses the webcam and the foreground app to nudge a student back to study.

Read `docs/PROGRESS.md` first. Never claim a measurement, result or hardware behaviour you did not run.
The brief is in `docs/brief/` (`MASTER_PROMPT.md`, `RESEARCH_REPORT.md`). Plans are in `docs/plans/`.
Subagents are in `.claude/agents/`. The build is driven by the `/orchestrate` command.

## Non-negotiables (full text: MASTER_PROMPT section 1)
- No network access from the app: no telemetry, update checks, crash reports or remote assets.
- Camera frames and landmark traces are never written to disk, logged or sent anywhere.
- The camera is open only during an active session and is released on stop, exit, crash and pause.
- Forbidden: mediapipe, ultralytics, torch, torchvision, tensorflow, tflite-runtime, onnxruntime-gpu,
  CUDA wheels, opencv-python (non-headless), anything that phones home, anything AGPL or GPL.
- Runtime allowlist: PySide6-Essentials, onnxruntime, numpy, opencv-python-headless, stdlib.
  Anything else needs an ADR. Prefer ctypes over pywin32.
- Models are ONNX only, each with a pinned SHA-256 in `models/manifest.toml`, verified at load.
- Supply chain: committed `uv.lock`, `uv sync --locked`, `exclude-newer` cooldown, pip-audit in CI.
- Capture and inference run in a separate worker process with a socket tripwire.
- No eval, exec, pickle, shelve, `shell=True` or unsafe YAML. Config is TOML via `tomllib`.
- No secrets, personal data, footage or recordings in the repo.
- Do not copy code from GPL or AGPL projects.

## Commands (always through uv)
- `uv sync --locked`
- `uv run pytest -q`
- `uv run pytest -q -m security tests/security`
- `uv run ruff check .` and `uv run ruff format .`
- `uv run mypy`
- `uv run python scripts/size_gate.py [--bundle dist/...]`
- `uv run pip-audit`
- `uv run focus-tracker bench` (from M5)

## Repository map
- `src/focus_tracker/core/`: pure logic. No Qt, no OS calls.
- `src/focus_tracker/vision/`: camera abstraction, detectors, landmarks, pose.
- `src/focus_tracker/worker/`: worker process, IPC, tripwire, tier controller.
- `src/focus_tracker/platform/`: window, idle, notifier, camera adapters behind interfaces with fakes.
- `src/focus_tracker/storage/`: SQLite, migrations, export, delete.
- `src/focus_tracker/ui/`: PySide6 only. May import core and storage, not the worker internals.
- `tests/{unit,property,integration,security,fixtures}/`: media only under `tests/fixtures/`.
- `scripts/`: developer tools. Only `fetch_models.py` may use the network.
- `models/`: ONNX files and manifest. `docs/`: architecture, threat model, ADRs, progress.

## Dependency changes
Use `uv add` only. Then update `tests/security/approved_runtime_packages.toml` and
`docs/adr/0002-dependency-bans-and-allowlist.md`. Never edit `uv.lock` by hand.

## Hooks (`.claude/settings.json`, scripts in `.claude/hooks/`)
- PreToolUse blocks pip or npm installs, `uv add` of unapproved packages, curl or wget piped to a shell,
  image or video writes outside `tests/fixtures/` and `docs/media/`, and manifest hash edits.
- PostToolUse runs `ruff format` on edited Python files.
- Stop runs ruff, format check, mypy, pytest and the size gate. Set `FOCUS_TRACKER_SKIP_STOP_GATE=1`
  to skip it (CI and subagents). If a gate is overridden, record it in `docs/PROGRESS.md`.
- Hooks are a guard rail, not a sandbox. The lockfile test in CI is the real enforcement.

## Style
- Python 3.12, full type hints, small modules. Docstrings explain why, not what.
- No TODOs, dead code, emoji, em-dashes or marketing wording in code or docs.
- Conventional commits. Tests read like specifications.
