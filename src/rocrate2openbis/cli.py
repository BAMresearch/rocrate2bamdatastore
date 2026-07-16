"""Command-line entry point.

Phase 1 implements the **read side**: parse a crate, build the :class:`UploadPlan`, and print it
(``--dry-run``, optionally ``--json``). ``--dry-run`` never contacts openBIS and never prompts. The
write side (a real upload) lands in Phase 2; see IMPLEMENTATION_PLAN.md.
"""

import argparse
import pathlib
import sys
import typing
from collections.abc import Sequence

from rocrate2openbis import __version__
from rocrate2openbis.crate import parser as crate_parser
from rocrate2openbis.crate import reader
from rocrate2openbis.plan import planner, render, spec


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


def _build_plan_output(args: argparse.Namespace) -> str:
    """Parse the crate, build the plan, and render it to text or JSON."""
    crate_path = pathlib.Path(args.crate)
    with reader.open_crate(crate_path) as raw:
        crate = crate_parser.parse(raw)
        plan = planner.build_plan(
            crate, space=args.space, project=args.project, crate_name=crate_path.name
        )
        return render.render_json(plan) if args.json else render.render_text(plan)


def main(argv: Sequence[str] | None = None) -> int:
    """Parse arguments and run. Returns the process exit code."""
    args = build_parser().parse_args(argv)

    if not args.dry_run:
        print(
            "rocrate2openbis: the upload (write side) lands in Phase 2. Re-run with --dry-run to "
            "build and inspect the plan (see IMPLEMENTATION_PLAN.md).",
            file=sys.stderr,
        )
        return 1

    try:
        output = _build_plan_output(args)
    except reader.CrateError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except spec.PlanError as exc:
        print(f"error: plan integrity check failed: {exc}", file=sys.stderr)
        return 2

    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
