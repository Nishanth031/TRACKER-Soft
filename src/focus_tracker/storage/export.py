"""JSON and CSV export of a repository snapshot.

Titles appear only if the snapshot contains them, which the repository does
only when asked. The file is written to a temporary name and renamed so a crash
never leaves a half-written export where the user expects a good one.
"""

# ruff: noqa: PTH100, PTH105, PTH107, PTH110, PTH118, PTH120

from __future__ import annotations

import contextlib
import csv
import json
import logging
import os
import time
from collections import defaultdict
from enum import StrEnum
from typing import IO, Any, Final

from focus_tracker.storage.errors import StorageError
from focus_tracker.storage.repository import Snapshot

EXPORT_FORMAT_VERSION: Final = 1

_log = logging.getLogger(__name__)

_EXISTS_MESSAGE: Final = "The output file already exists. Use --force to replace it."
_TEMP_PREFIX: Final = ".focus-export-"
_TEMP_ATTEMPTS: Final = 5

_CSV_HEADER: Final = (
    "record_type",
    "session_id",
    "t_rel",
    "started_wall",
    "ended_wall",
    "duration_s",
    "from_state",
    "to_state",
    "reason",
    "level",
    "suppressed",
    "detail",
    "category",
    "seconds",
)


class ExportFormat(StrEnum):
    JSON = "json"
    CSV = "csv"


def _value(item: Any) -> Any:
    return None if item is None else item.value


def export_json(snapshot: Snapshot, out: IO[str], *, exported_wall: float | None = None) -> None:
    """Write sessions with their transitions, nudges and category totals nested."""
    transitions: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for tr in snapshot.transitions:
        transitions[tr.session_id].append(
            {
                "t_rel": tr.t_rel,
                "from_state": _value(tr.from_state),
                "to_state": tr.to_state.value,
                "reason": _value(tr.reason),
            }
        )
    nudges: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for nd in snapshot.nudges:
        nudges[nd.session_id].append(
            {
                "t_rel": nd.t_rel,
                "reason": _value(nd.reason),
                "level": None if nd.level is None else int(nd.level),
                "suppressed": nd.suppressed,
                "detail": nd.detail,
            }
        )
    categories: dict[int, dict[str, float]] = defaultdict(dict)
    for ct in snapshot.category_time:
        categories[ct.session_id][ct.category.value] = ct.seconds

    document: dict[str, Any] = {
        "format_version": EXPORT_FORMAT_VERSION,
        "exported_wall": time.time() if exported_wall is None else exported_wall,
        "sessions": [
            {
                "id": s.id,
                "started_wall": s.started_wall,
                "ended_wall": s.ended_wall,
                "duration_s": s.duration_s,
                "transitions": transitions[s.id],
                "nudges": nudges[s.id],
                "category_time": categories[s.id],
            }
            for s in snapshot.sessions
        ],
    }
    if snapshot.titles:
        document["window_titles"] = [
            {"session_id": t.session_id, "t_rel": t.t_rel, "title": t.title}
            for t in snapshot.titles
        ]
    json.dump(document, out, indent=2, allow_nan=False)
    out.write("\n")


def export_csv(snapshot: Snapshot, out: IO[str]) -> None:
    """Write one long-format table; ``record_type`` says which columns apply."""
    with_titles = bool(snapshot.titles)
    header = (*_CSV_HEADER, "title") if with_titles else _CSV_HEADER
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(header)

    def row(**fields: Any) -> list[Any]:
        cells = ["" if fields.get(name) is None else fields[name] for name in header]
        return cells

    for s in snapshot.sessions:
        writer.writerow(
            row(
                record_type="session",
                session_id=s.id,
                started_wall=s.started_wall,
                ended_wall=s.ended_wall,
                duration_s=s.duration_s,
            )
        )
    for tr in snapshot.transitions:
        writer.writerow(
            row(
                record_type="transition",
                session_id=tr.session_id,
                t_rel=tr.t_rel,
                from_state=_value(tr.from_state),
                to_state=tr.to_state.value,
                reason=_value(tr.reason),
            )
        )
    for nd in snapshot.nudges:
        writer.writerow(
            row(
                record_type="nudge",
                session_id=nd.session_id,
                t_rel=nd.t_rel,
                reason=_value(nd.reason),
                level=None if nd.level is None else int(nd.level),
                suppressed=int(nd.suppressed),
                detail=nd.detail,
            )
        )
    for ct in snapshot.category_time:
        writer.writerow(
            row(
                record_type="category_time",
                session_id=ct.session_id,
                category=ct.category.value,
                seconds=ct.seconds,
            )
        )
    for t in snapshot.titles:
        writer.writerow(
            row(record_type="window_title", session_id=t.session_id, t_rel=t.t_rel, title=t.title)
        )


def write_export(
    snapshot: Snapshot, fmt: ExportFormat, out_path: str, *, force: bool = False
) -> None:
    """Write the export through a private temp file, then publish it.

    The temp file is created exclusively (``O_EXCL``) with an unpredictable name
    next to the target, so it cannot be a pre-planted file or link, and it is
    removed on any failure including ``KeyboardInterrupt``.

    Without ``force`` the final step is ``os.link`` then unlink of the temp name.
    ``link`` fails if the target exists, so a file that appears after the early
    check is still never overwritten. On a file system without hard links the
    fallback re-checks and then calls ``os.replace``; a file created in that
    short gap would be replaced. That race cannot be closed with portable stdlib
    calls and is accepted for a single-user command line tool.
    """
    if os.path.exists(out_path) and not force:
        raise StorageError(_EXISTS_MESSAGE)
    directory = os.path.dirname(os.path.abspath(out_path))
    tmp_path = ""
    try:
        fd, tmp_path = _create_temp(directory)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            if fmt is ExportFormat.JSON:
                export_json(snapshot, handle)
            else:
                export_csv(snapshot, handle)
            handle.flush()
            os.fsync(handle.fileno())
        _publish(tmp_path, out_path, force)
    except BaseException as exc:
        if tmp_path:
            _discard(tmp_path)
        if isinstance(exc, OSError):
            raise StorageError("The export could not be written.") from exc
        if isinstance(exc, ValueError):
            raise StorageError(
                "The data holds a non-finite number and cannot be exported."
            ) from exc
        raise
    _log.info("Export written in format %s", fmt)


def _create_temp(directory: str) -> tuple[int, str]:
    for _ in range(_TEMP_ATTEMPTS):
        path = os.path.join(directory, _TEMP_PREFIX + os.urandom(8).hex())
        try:
            return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), path
        except FileExistsError:
            continue
    raise FileExistsError("no unused temporary name")


def _publish(tmp_path: str, out_path: str, force: bool) -> None:
    if force:
        os.replace(tmp_path, out_path)
        return
    try:
        os.link(tmp_path, out_path)
    except FileExistsError:
        raise StorageError(_EXISTS_MESSAGE) from None
    except OSError:
        if os.path.exists(out_path):
            raise StorageError(_EXISTS_MESSAGE) from None
        os.replace(tmp_path, out_path)
        return
    os.remove(tmp_path)


def _discard(path: str) -> None:
    with contextlib.suppress(OSError):
        os.remove(path)
