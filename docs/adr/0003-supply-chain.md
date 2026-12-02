# ADR 0003: Supply chain controls

Status: accepted (M0).

## Context

Dependency compromise is the most realistic way for this app to leak camera data. The controls below reduce that risk. They do not remove it.

## Decision

- `uv.lock` is committed and contains artifact hashes. Every install uses `uv sync --locked`, so a lock that does not match `pyproject.toml` is an error and nothing is re-resolved silently.
- `[tool.uv] exclude-newer = "2026-11-25T00:00:00Z"` sets a release cooldown of about one week before the resolution date of 2026-12-02. The value is bumped deliberately, in its own change, and the new date is recorded in `docs/PROGRESS.md`.
- `pip-audit` runs in CI against an export of the runtime closure (`uv export --locked --no-dev --all-extras`). A second run covering dev dependencies is informational. Findings are fixed or documented in `docs/PROGRESS.md`. pip-audit queries an advisory database, so that CI step needs network access.
- Binary wheels are preferred for runtime packages. A `no-build` setting for them is a candidate follow-up and is not enabled in M0.
- GitHub Actions are pinned to full commit SHAs, with a comment giving the tag. Dependabot is enabled for the `github-actions` ecosystem only, to keep the pins current. A script (`scripts/check_action_pins.py`) fails CI if a `uses:` line has no 40-character SHA.
- pre-commit uses only `repo: local` hooks, so no remote hook repository is fetched or executed.
- The runtime allowlist test (ADR 0002) runs in CI on Windows and Linux.

## Alternatives

- Floating action tags such as `@v7`: rejected; a moved tag changes the code CI runs.
- Dependabot for Python packages: rejected for now. Lock changes are reviewed by hand, together with the allowlist policy.
- Vendoring all wheels into the repo: rejected; it breaks the 100 MB repository cap.
- Hash-pinned `requirements.txt` instead of `uv.lock`: similar in strength, but `uv.lock` also records resolution for both platforms in one file.

## Consequences

- Updating any dependency is a deliberate act: raise `exclude-newer`, run `uv lock`, review the diff, update the allowlist policy and ADR 0002 if the closure changed, run the security tests.
- Residual risks that remain:
  - A zero-day vulnerability, or a malicious release older than the cooldown that is not yet in an advisory database.
  - A malicious release is avoided only if it is newer than the cutoff or is caught by an advisory; the cooldown is a delay, not a scan.
  - Trust in PyPI, uv, GitHub and the Actions publishers.
  - Hooks and the Stop gate are developer guard rails and can be bypassed. CI is the enforcement point.
- Not verified in M0 at the time of writing: the pip-audit result and CI behaviour on both platforms. These are recorded in `docs/PROGRESS.md` when they have been run.
