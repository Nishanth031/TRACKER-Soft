"""Start the worker in the current interpreter, tripwire first.

Two entry points share this: ``python -I -m focus_tracker.worker`` in a source
checkout and ``FocusTracker.exe --worker`` in the frozen build, where there is no
separate interpreter to run a module. The socket tripwire is installed before
``child`` is imported, because importing it pulls in numpy, cv2 and onnxruntime.
"""

import sys
from collections.abc import Sequence

from focus_tracker.worker.tripwire import install_tripwire


def run_worker(argv: Sequence[str]) -> int:
    """Install the tripwire, then run the worker loop; returns the process exit code."""
    sys.dont_write_bytecode = True  # the worker writes nothing to disk, not even .pyc files
    install_tripwire(lambda _name: None)
    from focus_tracker.worker import child

    return child.run(argv)
