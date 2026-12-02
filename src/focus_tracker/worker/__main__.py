"""Entry module of the worker interpreter: ``python -I -m focus_tracker.worker``.

The worker is a fresh interpreter instead of a ``multiprocessing`` child because
a spawned child re-imports the parent's ``__main__``, which is the whole GUI
application. This module imports only the launcher, which installs the socket
tripwire before anything that loads numpy, cv2 or onnxruntime. ``os._exit`` ends
the process so a helper thread stuck writing to a hung parent cannot delay the exit.
"""

import os
import sys

from focus_tracker.worker.launcher import run_worker

if __name__ == "__main__":
    os._exit(run_worker(sys.argv[1:]))
