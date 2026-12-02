"""PreToolUse guard: refuses package installs, remote-code pipes, stray media and hash edits.

This is a guard rail, not a sandbox: regexes can be bypassed by aliases or scripts. The lockfile
allowlist test in CI is the real enforcement.
"""

from __future__ import annotations

import re
import shlex
import sys
from pathlib import Path
from typing import Any, TextIO

from _common import block, load_policy, read_event, repo_root

MEDIA_SUFFIXES = frozenset(
    {
        ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff",
        ".mp4", ".avi", ".mov", ".mkv", ".webm", ".y4m", ".npy",
    }
)  # fmt: skip
ALLOWED_MEDIA_DIRS = ("tests/fixtures/", "docs/media/")
HARD_FORBIDDEN = frozenset(
    {
        "mediapipe", "ultralytics", "torch", "torchvision", "tensorflow", "tensorflow-cpu",
        "tensorflow-intel", "tflite-runtime", "onnxruntime-gpu", "opencv-python",
        "opencv-contrib-python", "pyside6", "pyside6-addons", "requests", "sentry-sdk",
        "posthog", "mixpanel", "segment-analytics-python",
    }
)  # fmt: skip
HARD_FORBIDDEN_PREFIXES = ("nvidia-", "cuda-")

_FETCH = r"(?:curl|wget|iwr|invoke-webrequest|irm|invoke-restmethod)"
_SHELL = r"(?:sh|bash|zsh|python3?|iex|invoke-expression|pwsh|powershell)"
_PIP_MSG = "pip install is blocked; add dependencies with `uv add`."
_EXEC_MSG = "Executing downloaded code is blocked."
COMMAND_RULES: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern, re.IGNORECASE), reason)
    for pattern, reason in (
        (r"\bpip3?\s+install\b", _PIP_MSG),
        (r"-m\s+pip\s+install\b", _PIP_MSG),
        (r"\buv\s+pip\s+install\b", "uv pip install bypasses the lockfile; use `uv add`."),
        (r"\bnpm\s+(?:install|i|add)\b", "npm install is blocked; this project has no JS deps."),
        (r"\b(?:npx|yarn|pnpm)\s+(?:add|install|dlx)\b", "JS package installs are blocked."),
        (rf"\b{_FETCH}\b[^|]*\|\s*{_SHELL}\b", "Piping a download into a shell is blocked."),
        (rf"\b(?:iex|invoke-expression)\b[^;|]*\b{_FETCH}\b", _EXEC_MSG),
        (rf"\b(?:sh|bash|zsh)\s+<\(\s*{_FETCH}\b", _EXEC_MSG),
    )
)
UV_ADD = re.compile(r"\buv\s+add\b([^;&|]*)", re.IGNORECASE)
REDIRECT_MEDIA = re.compile(
    r">>?\s*[\"']?([^\s\"'|;&]+\.(?:" + "|".join(s[1:] for s in sorted(MEDIA_SUFFIXES)) + r"))\b",
    re.IGNORECASE,
)
UV_ADD_VALUE_FLAGS = frozenset(
    {
        "--group", "--optional", "--extra", "--index", "--python", "-p", "--requirements", "-r",
        "--constraint", "-c", "--branch", "--tag", "--rev", "--package", "--project",
        "--directory", "--default-index", "--extra-index-url", "--index-url", "-i",
        "--find-links", "-f", "--marker", "-m",
    }
)  # fmt: skip
SHA_LINE = re.compile(r"^\s*sha256\s*=.*$", re.MULTILINE)
MANIFEST_MSG = (
    "Model hashes are protected: run `uv run python scripts/verify_models.py` after fetching, "
    "and update hashes via scripts/fetch_models.py."
)
MEDIA_MSG = (
    "Writing images or video outside tests/fixtures/ or docs/media/ is blocked "
    "(frames are never persisted)."
)


def normalize(name: str) -> str:
    """PEP 503 name normalisation (duplicated from the test helper so hooks stay standalone)."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _requirement_name(token: str) -> str:
    """Bare package name from a requirement string such as `Foo[bar]>=1; python_version<'4'`."""
    return normalize(re.split(r"[\[<>=!~;@\s(]", token, maxsplit=1)[0])


def _is_forbidden(name: str, policy: dict[str, Any] | None) -> bool:
    names = set(HARD_FORBIDDEN)
    prefixes = list(HARD_FORBIDDEN_PREFIXES)
    if policy:
        forbidden = policy.get("forbidden", {})
        names |= {normalize(n) for n in forbidden.get("names", [])}
        prefixes += [str(p) for p in forbidden.get("prefixes", [])]
    return name in names or name.startswith(tuple(prefixes))


def _check_uv_add(args: str, policy: dict[str, Any] | None) -> str | None:
    try:
        tokens = shlex.split(args, posix=True)
    except ValueError:
        tokens = args.split()
    dev = False
    packages: list[str] = []
    skip_next = False
    for i, tok in enumerate(tokens):
        if skip_next:
            skip_next = False
            continue
        if tok == "--dev":
            dev = True
        elif tok == "--group":
            dev = dev or (i + 1 < len(tokens) and tokens[i + 1] == "dev")
            skip_next = True
        elif tok.startswith("--group="):
            dev = dev or tok == "--group=dev"
        elif tok in UV_ADD_VALUE_FLAGS:
            skip_next = True
        elif not tok.startswith("-"):
            packages.append(_requirement_name(tok))
    approved = None
    if policy:
        approved = {normalize(n) for n in policy.get("approved", {}).get("direct", [])}
    for name in packages:
        if _is_forbidden(name, policy):
            return f"`{name}` is a forbidden dependency (see ADR 0002)."
        if not dev and approved is not None and name not in approved:
            return (
                f"`{name}` is not an approved runtime dependency; use `--dev` for tooling or "
                "update the allowlist and ADR 0002 first."
            )
    return None


def _media_blocked(path: str, repo: Path) -> bool:
    if Path(path).suffix.lower() not in MEDIA_SUFFIXES:
        return False
    candidate = Path(path)
    resolved = (candidate if candidate.is_absolute() else repo / candidate).resolve()
    root = repo.resolve()
    return not any(resolved.is_relative_to(root / d) for d in ALLOWED_MEDIA_DIRS)


def check_command(cmd: str, repo: Path | None = None) -> str | None:
    """Return the reason a shell command must be blocked, or None to allow it."""
    repo = repo or repo_root()
    flat = re.sub(r"\s+", " ", cmd)
    for pattern, reason in COMMAND_RULES:
        if pattern.search(flat):
            return reason
    policy = load_policy(repo)
    for match in UV_ADD.finditer(flat):
        add_reason = _check_uv_add(match.group(1), policy)
        if add_reason:
            return add_reason
    for match in REDIRECT_MEDIA.finditer(flat):
        if _media_blocked(match.group(1), repo):
            return MEDIA_MSG
    return None


def _sha_lines(text: str) -> list[str]:
    return [line.strip() for line in SHA_LINE.findall(text)]


def check_write(
    path: str, content: str | None, old: str | None, new: str | None, repo: Path | None = None
) -> str | None:
    """Return the reason a file write/edit must be blocked, or None to allow it."""
    repo = repo or repo_root()
    if _media_blocked(path, repo):
        return MEDIA_MSG
    if path.replace("\\", "/").endswith("models/manifest.toml"):
        candidate = Path(path)
        target = candidate if candidate.is_absolute() else repo / candidate
        if content is not None:
            try:
                current = target.read_text(encoding="utf-8")
            except OSError:
                current = ""
            if _sha_lines(current) != _sha_lines(content):
                return MANIFEST_MSG
        elif _sha_lines(old or "") != _sha_lines(new or ""):
            return MANIFEST_MSG
    return None


def _check_event(event: dict[str, Any], repo: Path) -> str | None:
    tool = event.get("tool_name")
    inp = event.get("tool_input")
    if not isinstance(inp, dict):
        return None
    if tool in ("Bash", "PowerShell"):
        command = inp.get("command")
        return check_command(command, repo) if isinstance(command, str) else None
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        path = inp.get("file_path") or inp.get("notebook_path")
        if not isinstance(path, str):
            return None
        edits = inp.get("edits")
        if tool == "MultiEdit" and isinstance(edits, list):
            for edit in edits:
                if isinstance(edit, dict):
                    reason = check_write(
                        path, None, edit.get("old_string"), edit.get("new_string"), repo
                    )
                    if reason:
                        return reason
            return check_write(path, None, "", "", repo)
        return check_write(
            path, inp.get("content"), inp.get("old_string"), inp.get("new_string"), repo
        )
    return None


def main(stdin: TextIO = sys.stdin) -> int:
    """Hook entry point: 0 allows, 2 blocks with a reason on stderr."""
    event = read_event(stdin)
    if event is None:
        print("pre_tool_guard: unreadable hook input, allowing.", file=sys.stderr)
        return 0
    reason = _check_event(event, repo_root())
    return block(reason) if reason else 0


if __name__ == "__main__":
    sys.exit(main())
