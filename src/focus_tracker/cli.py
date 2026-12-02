"""Command line entry point.

``export`` and ``reset`` work on the local database. ``verify`` hashes the model
files against the manifest. ``run`` and ``bench`` stay stubs that exit 2 without
opening storage, so a stub can never create the data directory or touch personal data.

``os.path`` is used instead of ``pathlib`` because ``pathlib`` loads ``urllib``
on CPython 3.12 and this module must stay free of networking-adjacent imports.
"""

import argparse
import logging
import os
import sqlite3
import sys
from collections.abc import Sequence

from focus_tracker import __version__
from focus_tracker.storage import (
    DB_FILENAME,
    ExportFormat,
    Repository,
    StorageError,
    configure_logging,
    log_files,
    resolve_data_dir,
    write_export,
)
from focus_tracker.vision.models import ModelIntegrityError, load_verified_bytes, read_manifest

STUB_SUBCOMMANDS = ("run", "bench")
SUBCOMMANDS = (*STUB_SUBCOMMANDS, "verify", "export", "reset")
DEFAULT_MODELS_DIR = os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir, "models")
)
EXIT_OK = 0
EXIT_ERROR = 1
NOT_IMPLEMENTED_EXIT = 2

_DB_SIDE_SUFFIXES = ("", "-wal", "-shm", "-journal")


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser: stubs for unbuilt verbs, real export and reset."""
    parser = argparse.ArgumentParser(prog="focus-tracker", description=__doc__)
    parser.add_argument("--version", action="version", version=f"focus-tracker {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in STUB_SUBCOMMANDS:
        sub.add_parser(name, help=f"{name} (not implemented yet)")
    verify = sub.add_parser("verify", help="check model files against models/manifest.toml")
    verify.add_argument("--models-dir", default=DEFAULT_MODELS_DIR, help="folder with the manifest")
    export = sub.add_parser("export", help="write stored session data to a file")
    export.add_argument(
        "--format", required=True, choices=[f.value for f in ExportFormat], help="output format"
    )
    export.add_argument("--out", required=True, help="path of the file to write")
    export.add_argument("--force", action="store_true", help="replace --out if it already exists")
    reset = sub.add_parser("reset", help="delete all stored data and logs")
    reset.add_argument("--yes", action="store_true", help="confirm that everything is deleted")
    return parser


def _fail(command: str, message: str) -> int:
    print(f"focus-tracker {command}: {message}", file=sys.stderr)
    return EXIT_ERROR


def _detach(handler: logging.Handler) -> None:
    """Release the log file; Windows cannot delete a file that is still open."""
    logging.getLogger("focus_tracker").removeHandler(handler)
    handler.close()


def _db_files(data_dir: str) -> list[str]:
    """The database and its sidecar files, by their known names only."""
    return [os.path.join(data_dir, DB_FILENAME + suffix) for suffix in _DB_SIDE_SUFFIXES]


def _verify(models_dir: str) -> int:
    """Hash each present model; pending or tampered fails, an unfetched optional one is skipped."""
    try:
        specs = read_manifest(models_dir)
    except ModelIntegrityError as exc:
        return _fail("verify", str(exc))
    checked = 0
    for name, spec in specs.items():
        if spec.optional and not os.path.exists(os.path.join(models_dir, spec.file)):
            print(f"focus-tracker verify: {name} not fetched, optional", file=sys.stderr)
            continue
        try:
            load_verified_bytes(name, models_dir)
        except ModelIntegrityError as exc:
            return _fail("verify", str(exc))
        checked += 1
    print(f"focus-tracker verify: {checked} models OK", file=sys.stderr)
    return EXIT_OK


def _export(fmt: str, out: str, force: bool) -> int:
    data_dir = resolve_data_dir()
    if not os.path.isfile(os.path.join(data_dir, DB_FILENAME)):
        return _fail("export", "No data recorded yet; nothing to export.")
    handler = configure_logging(data_dir)
    try:
        with Repository.open_readonly(data_dir) as repo:
            snapshot = repo.snapshot()
        write_export(snapshot, ExportFormat(fmt), out, force=force)
    finally:
        _detach(handler)
    rows = (
        len(snapshot.sessions)
        + len(snapshot.transitions)
        + len(snapshot.nudges)
        + len(snapshot.category_time)
    )
    print(f"focus-tracker export: wrote {rows} rows", file=sys.stderr)
    return EXIT_OK


def _remove_all(paths: Sequence[str]) -> list[str]:
    """Delete each existing file; return the basenames that could not be removed."""
    remaining: list[str] = []
    for path in paths:
        if not os.path.lexists(path):
            continue
        try:
            os.remove(path)
        except OSError:
            remaining.append(os.path.basename(path))
    return remaining


def _delete_rows(data_dir: str) -> bool:
    """Empty the database in place; False if it cannot be opened or emptied."""
    if not os.path.isfile(os.path.join(data_dir, DB_FILENAME)):
        return True
    try:
        with Repository.open(data_dir) as repo:
            repo.delete_all()
    except (StorageError, sqlite3.Error):
        return False
    return True


def _reset(confirmed: bool) -> int:
    if not confirmed:
        return _fail("reset", "refusing to delete your data without --yes. Run again with --yes.")
    data_dir = resolve_data_dir()
    if not any(os.path.lexists(p) for p in _db_files(data_dir)) and not log_files(data_dir):
        print("focus-tracker reset: Nothing to delete.", file=sys.stderr)
        return EXIT_OK
    handler = configure_logging(data_dir)
    try:
        emptied = _delete_rows(data_dir)
    finally:
        _detach(handler)
    remaining = _remove_all(log_files(data_dir))
    if not emptied:
        remaining += _remove_all(_db_files(data_dir))
    if remaining:
        return _fail(
            "reset",
            f"could not remove {', '.join(remaining)}. "
            "Close any program using them and run reset --yes again.",
        )
    print("focus-tracker reset: all stored data and logs deleted", file=sys.stderr)
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    """Run the chosen subcommand and map storage failures to a one-line exit 1."""
    args = build_parser().parse_args(argv)
    command: str = args.command
    if command in STUB_SUBCOMMANDS:
        print(f"focus-tracker {command}: not implemented yet", file=sys.stderr)
        return NOT_IMPLEMENTED_EXIT
    try:
        if command == "verify":
            return _verify(args.models_dir)
        if command == "export":
            return _export(args.format, args.out, args.force)
        return _reset(args.yes)
    except StorageError as exc:
        return _fail(command, str(exc))
