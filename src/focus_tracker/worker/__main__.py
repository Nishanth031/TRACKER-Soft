"""Entry module of the worker interpreter: ``python -I -m focus_tracker.worker``.

The worker is a fresh interpreter instead of a ``multiprocessing`` child because
a spawned child re-imports the parent's ``__main__``, which is the whole GUI
application. This module is minimal on purpose. Its first action is to install the
socket tripwire, and only after that does it import ``child``, which in turn
imports numpy, cv2 and onnxruntime. ``os._exit`` ends the process so a helper
thread stuck writing to a hung parent cannot delay the exit.
"""

import os
import sys

from focus_tracker.worker.tripwire import install_tripwire

install_tripwire(lambda _name: None)

from focus_tracker.worker import child  # noqa: E402

if __name__ == "__main__":
    os._exit(child.run(sys.argv[1:]))
