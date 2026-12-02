"""Local persistence of aggregate session data only. Never stores frames."""

from focus_tracker.storage.db import DATA_TABLES, MIGRATIONS, Migration, connect, migrate
from focus_tracker.storage.errors import DataDirError, MigrationError, StorageError
from focus_tracker.storage.export import (
    EXPORT_FORMAT_VERSION,
    ExportFormat,
    export_csv,
    export_json,
    write_export,
)
from focus_tracker.storage.logs import (
    RedactingFilter,
    SizeRotatingFileHandler,
    configure_logging,
    log_files,
)
from focus_tracker.storage.paths import (
    DB_FILENAME,
    ENV_OVERRIDE,
    LOG_FILENAME,
    ensure_data_dir,
    resolve_data_dir,
)
from focus_tracker.storage.repository import (
    CategoryTimeRecord,
    NudgeRecord,
    Repository,
    SessionRecord,
    Snapshot,
    TitleRecord,
    TransitionRecord,
)

__all__ = [
    "DATA_TABLES",
    "DB_FILENAME",
    "ENV_OVERRIDE",
    "EXPORT_FORMAT_VERSION",
    "LOG_FILENAME",
    "MIGRATIONS",
    "CategoryTimeRecord",
    "DataDirError",
    "ExportFormat",
    "Migration",
    "MigrationError",
    "NudgeRecord",
    "RedactingFilter",
    "Repository",
    "SessionRecord",
    "SizeRotatingFileHandler",
    "Snapshot",
    "StorageError",
    "TitleRecord",
    "TransitionRecord",
    "configure_logging",
    "connect",
    "ensure_data_dir",
    "export_csv",
    "export_json",
    "log_files",
    "migrate",
    "resolve_data_dir",
    "write_export",
]
