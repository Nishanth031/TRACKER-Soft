"""Error types for the core package.

Both derive from ``ValueError`` so callers that only care about "bad input" can
catch one type, while the IPC and config layers can still tell them apart.
"""

from __future__ import annotations


class SchemaError(ValueError):
    """A signal, activity or calibration payload failed validation at the trust boundary."""


class ConfigError(ValueError):
    """A configuration source is malformed; the message names the file, key and allowed range."""
