"""A parent for the kill test: launch the stand-in worker, print its pid, keep reading until killed.

It drains the worker's output so the worker is never blocked by a full pipe; the
only thing that can end the worker is this process dying. Run as a plain script,
so ``fakes`` is importable from the same directory.
"""

import sys

import fakes

from focus_tracker.worker.handle import launch

if __name__ == "__main__":
    spec = {"mode": "run_stub", "frames": 0, "delay": 0.01, "marker": sys.argv[1]}
    process, channel = launch(fakes.command(), "models", spec, 1)
    channel.poll(30)
    print(process.pid, flush=True)
    while True:
        try:
            channel.recv_bytes()
        except EOFError:
            break
