"""Storage failures, kept apart so callers can print one actionable line without a traceback."""

from __future__ import annotations


class StorageError(Exception):
    """A read, write, export or delete could not be completed."""


class DataDirError(StorageError):
    """The data directory cannot be resolved or created."""


class MigrationError(StorageError):
    """The database schema cannot be brought to the version this code expects."""
