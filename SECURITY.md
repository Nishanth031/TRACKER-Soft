# Security Policy

## Supported versions

| Version | Supported |
|---|---|
| 0.1.x | Yes |
| anything else | No |

No published 0.1.x build exists yet. The release workflow (`.github/workflows/release.yml`) has not been run, and the repository has no GitHub remote yet (`docs/PROGRESS.md`).

## Reporting a vulnerability

Open a private GitHub security advisory for this repository. Do not report a vulnerability in a public issue or pull request. No email address is published for this project. The advisory route becomes available once the repository is on GitHub. No response time is committed.

## Scope

In scope: the code under `src/focus_tracker/`, `scripts/`, `models/manifest.toml`, the packaging files, and the CI and release workflows. The guarantees that matter most are the ones in `docs/PRIVACY.md` and `docs/THREAT_MODEL.md`:

- the app makes no network connection;
- camera frames and landmark traces are not written to disk, logged or sent anywhere;
- the camera is released on stop, pause, exit and crash;
- a model file that does not match its pinned SHA-256 is not loaded;
- no `eval`, `exec`, `pickle`, `shell=True` or unsafe YAML in the source tree.

Out of scope:

- vulnerabilities in upstream dependencies or models. Report those upstream. The pinned hashes are in `models/manifest.toml`.
- the residual risks listed under "Bypasses that remain" in `docs/THREAT_MODEL.md`. They are known and documented. A report that shows a path beyond the documented one is in scope.
- an attacker who already runs code as the same user.
- live camera capture, which is not implemented.
- SmartScreen warnings on the unsigned Windows build (`docs/adr/0009-packaging.md`).

## Security design summary

See `docs/THREAT_MODEL.md` and `docs/PRIVACY.md`.
