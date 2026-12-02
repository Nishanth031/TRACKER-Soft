"""Command line entry point.

Subcommands are stubs in M0 so the packaging, entry point and CLI contract
(exit code 2 for "not implemented") are fixed before any logic lands.
"""

import argparse
import sys
from collections.abc import Sequence

from focus_tracker import __version__

SUBCOMMANDS = ("run", "bench", "verify", "export", "reset")
NOT_IMPLEMENTED_EXIT = 2


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser with one stub subcommand per planned verb."""
    parser = argparse.ArgumentParser(prog="focus-tracker", description=__doc__)
    parser.add_argument("--version", action="version", version=f"focus-tracker {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in SUBCOMMANDS:
        sub.add_parser(name, help=f"{name} (not implemented in this milestone)")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Parse arguments and report that the chosen subcommand does not exist yet."""
    args = build_parser().parse_args(argv)
    print(f"focus-tracker {args.command}: not implemented in this milestone", file=sys.stderr)
    return NOT_IMPLEMENTED_EXIT
