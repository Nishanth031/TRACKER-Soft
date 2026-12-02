"""A parent process whose ``__main__`` is as hostile as a real GUI application's.

It imports the modules the worker must never load (urllib, http, ssl, email,
asyncio, pathlib) and the heavy libraries, then launches the probe worker and
prints one JSON line: what the parent had loaded, and what the worker reported.
If the worker were a ``multiprocessing`` child, it would re-import this file and
inherit all of that.
"""

import asyncio  # noqa: F401
import email.message  # noqa: F401
import http.client  # noqa: F401
import json
import pathlib  # noqa: F401
import ssl  # noqa: F401
import sys
import urllib.request  # noqa: F401

import cv2  # noqa: F401
import numpy  # noqa: F401
from worker_probe import run_probe

from focus_tracker.worker.tripwire import FORBIDDEN_MODULES

if __name__ == "__main__":
    mode, models_dir, spec_json = sys.argv[1:4]
    loaded = sorted(m for m in sys.modules if m.split(".")[0] in FORBIDDEN_MODULES)
    run = run_probe(mode, models_dir, json.loads(spec_json))
    report = {
        "parent_forbidden_loaded": loaded,
        "parent_loaded_pathlib": "pathlib" in sys.modules,
        "frames": run.frames,
        "statuses": run.statuses,
        "probe": run.probe,
    }
    print(json.dumps(report))
