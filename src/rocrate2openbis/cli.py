"""Command-line entry point.

Phase 0 provides the argument surface and ``--help`` / ``--version`` only. The upload pipeline
(reader → parser → planner → executor) is built in Phases 1–2; see IMPLEMENTATION_PLAN.md.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from rocrate2openbis import __version__


def build_parser() -> argparse.ArgumentParser:
    """Construct the CLI parser (kept separate so it can be unit-tested without running)."""
    parser = argparse.ArgumentParser(
        prog="rocrate2openbis",
        description="Upload the contents of an RO-Crate into the BAM openBIS datastore.",
    )
    parser.add_argument("crate", help="path to the RO-Crate (.zip or directory)")
    parser.add_argument(
        "--space", required=True, help="target openBIS space code, e.g. 7.7_ARADERMA"
    )
    parser.add_argument("--project", required=True, help="target openBIS project code")
    parser.add_argument(
        "--url",
        default="https://playground.datastore.bam.de/",
        help="openBIS instance URL (default: %(default)s)",
    )
    parser.add_argument("--user", help="openBIS username (prompted if omitted)")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="build and print the upload plan without contacting openBIS",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="with --dry-run, emit the plan as JSON",
    )
    parser.add_argument(
        "--on-missing-file",
        choices=("ask", "fail", "skip"),
        default="ask",
        help="a file declared in the crate is absent from the zip (default: %(default)s)",
    )
    parser.add_argument(
        "--upload-subcrate-zips",
        action="store_true",
        help="also upload the aggregate's nested subcrate zips (off by default; doubles storage)",
    )
    parser.add_argument(
        "--fail-fast",
        action="store_true",
        help="stop at the first failing run (default: continue and report at the end)",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Parse arguments and run. Returns the process exit code."""
    build_parser().parse_args(argv)
    print(
        f"rocrate2openbis {__version__}: packaging scaffold only — the upload pipeline is not "
        "implemented yet (see IMPLEMENTATION_PLAN.md, Phases 1–2).",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
