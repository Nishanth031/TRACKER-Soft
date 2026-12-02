"""Allow `python -m focus_tracker` to behave like the console script."""

import sys

from focus_tracker.cli import main

if __name__ == "__main__":
    sys.exit(main())
