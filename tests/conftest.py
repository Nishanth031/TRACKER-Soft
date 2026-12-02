"""Shared pytest configuration.

Hypothesis runs with its default profile locally. CI selects the ``ci`` profile
(by ``CI`` or ``HYPOTHESIS_PROFILE``), which is derandomized so a failure there
is reproducible and a green run is not luck.
"""

from __future__ import annotations

import os

from hypothesis import settings

settings.register_profile("ci", derandomize=True, deadline=None, print_blob=True)
settings.register_profile("default")

_profile = os.environ.get("HYPOTHESIS_PROFILE") or ("ci" if os.environ.get("CI") else "default")
settings.load_profile(_profile)
