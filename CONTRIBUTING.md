# Contributing

## Setup

Requirements: Python 3.12 and [uv](https://docs.astral.sh/uv/).

```
uv sync --locked
```

Models are needed for the vision tests and the bench. `scripts/fetch_models.py` is the only script that uses the network. It refuses any file whose SHA-256 differs from `models/manifest.toml`. `scripts/verify_models.py` only hashes local files.

## Commands

Run everything through uv.

```
uv run pytest -q
uv run pytest -q -m security tests/security
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run python scripts/size_gate.py
uv run pip-audit
uv run focus-tracker bench
```

The Claude Code Stop hook runs ruff, the format check, mypy, pytest and the size gate. `FOCUS_TRACKER_SKIP_STOP_GATE=1` skips it. Record any skipped gate in `docs/PROGRESS.md`.

## Commit style

Use conventional commits. Code and docs contain no emoji, no em-dashes, no marketing wording and no TODO comments.

## Dependency policy

- The runtime allowlist is PySide6-Essentials, onnxruntime, numpy, opencv-python-headless and the standard library (`docs/adr/0002-dependency-bans-and-allowlist.md`).
- Add a dependency with `uv add` only. In the same change, update `tests/security/approved_runtime_packages.toml` and `docs/adr/0002-dependency-bans-and-allowlist.md`.
- Never edit `uv.lock` by hand.
- Anything beyond the allowlist needs an ADR first.
- Raising `exclude-newer` is a separate change. Record the new date in `docs/PROGRESS.md` (`docs/adr/0003-supply-chain.md`).
- Dev-only tools are outside the runtime closure test, so changes to the dev group still need a human review.

## Tests

- Layout: `tests/unit/`, `tests/property/`, `tests/integration/`, `tests/security/` and `tests/ui/`. Media files go only under `tests/fixtures/`.
- Tests read like specifications. Name each test after the behaviour it checks.
- Do not commit camera footage, recordings, secrets or personal data.
- Windows-only paths are tested on Windows. POSIX paths have not been exercised (`docs/LIMITATIONS.md`).
- Property tests use Hypothesis. The gate runs used `HYPOTHESIS_PROFILE=ci`.
