"""Command-line entry point.

Two paths, chosen by ``--dry-run``:

- **``--dry-run``** (the read side) parses a crate, builds the :class:`UploadPlan`, and prints it as
  text or ``--json``. It never contacts openBIS and never prompts.
- **the upload** (the write side) additionally logs in, runs ``mapping.preflight``, and executes the
  plan through the pybis backend. ``pybis`` is imported lazily inside :func:`_make_backend`, so the
  dry-run path and the whole test suite stay free of it.
"""

import argparse
import getpass
import logging
import pathlib
import sys
import typing
from collections.abc import Sequence

from rocrate2openbis import __version__, executor, mapping
from rocrate2openbis.backend.base import Backend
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
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="enable DEBUG logging (full tracebacks and pybis/HTTP detail)",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def _make_backend(args: argparse.Namespace) -> Backend:
    """Construct and log into the pybis backend. Isolated so tests can inject a fake one.

    ``pybis`` is imported here, not at module scope, so the dry-run path and the offline suite never
    import it.
    """
    from rocrate2openbis.backend import pybis_backend

    username = args.user or input("openBIS username: ")
    password = getpass.getpass("openBIS password: ")
    backend = pybis_backend.PybisBackend(args.url)
    backend.login(username, password)
    return backend


def _resolve_missing_files(
    missing: list[spec.PlanWarning], policy: str, *, stream: typing.TextIO = sys.stderr
) -> bool:
    """Apply the ``--on-missing-file`` policy. Returns ``True`` to proceed, ``False`` to abort.

    Args:
        missing: The ``MISSING_FILE`` warnings from the plan.
        policy: One of ``ask`` / ``fail`` / ``skip``.
        stream: Where to write the notice (stderr by default).
    """
    print(f"{len(missing)} file(s) declared in the crate are absent from the archive:", file=stream)
    for warning in missing:
        print(f"  - {warning.message}", file=stream)
    if policy == "fail":
        return False
    if policy == "skip":
        print("continuing without those files (--on-missing-file skip)", file=stream)
        return True
    answer = input("continue, uploading everything except those files? [y/N] ").strip().lower()
    return answer in ("y", "yes")


def _print_execution_summary(result: executor.ExecutionResult, *, stream: typing.TextIO) -> None:
    """Print what the executor did."""
    print(
        f"created {result.created_objects} objects "
        f"({result.skipped_objects} already present), "
        f"{result.created_collections} collections, "
        f"attached {result.attached_datasets} datasets "
        f"({result.skipped_datasets} already present), "
        f"linked {result.linked_objects} objects.",
        file=stream,
    )
    if result.failures:
        print(f"{len(result.failures)} failure(s):", file=stream)
        for where, error in result.failures:
            print(f"  - {where}: {error}", file=stream)


def _run_dry_run(args: argparse.Namespace) -> int:
    """Build and print the plan without contacting openBIS."""
    crate_path = pathlib.Path(args.crate)
    with reader.open_crate(crate_path) as raw:
        crate = crate_parser.parse(raw)
        plan = planner.build_plan(
            crate, space=args.space, project=args.project, crate_name=crate_path.name
        )
        print(render.render_json(plan) if args.json else render.render_text(plan))
    return 0


def _run_upload(args: argparse.Namespace) -> int:
    """Build the plan, apply the missing-file policy, then execute it through the backend.

    The executor runs **inside** the crate context so dataset sources (which point into the crate's
    temporary directory) are still on disk when they are attached.
    """
    if args.upload_subcrate_zips:
        print(
            "warning: --upload-subcrate-zips is not implemented yet; subcrate zips are not uploaded",
            file=sys.stderr,
        )

    crate_path = pathlib.Path(args.crate)
    with reader.open_crate(crate_path) as raw:
        crate = crate_parser.parse(raw)
        plan = planner.build_plan(
            crate, space=args.space, project=args.project, crate_name=crate_path.name
        )

        missing = [w for w in plan.warnings if w.kind == spec.MISSING_FILE]
        if missing and not _resolve_missing_files(missing, args.on_missing_file):
            print("aborting: missing files (--on-missing-file)", file=sys.stderr)
            return 2

        try:
            backend = _make_backend(args)
        except Exception as exc:  # noqa: BLE001 — login/connection failure must not traceback
            print(f"error: could not connect to openBIS: {exc}", file=sys.stderr)
            return 2

        try:
            mapping.preflight(backend)  # PreflightError propagates to main() for a clean message
            try:
                result = executor.execute(plan, backend, continue_on_error=not args.fail_fast)
            except Exception as exc:  # noqa: BLE001 — a --fail-fast abort should exit cleanly
                print(f"error: upload failed: {exc}", file=sys.stderr)
                return 1
        finally:
            _logout(backend)

    _print_execution_summary(result, stream=sys.stderr)
    return 0 if result.ok else 1


def _logout(backend: Backend) -> None:
    """Log out if the backend supports it (the fake backend does not)."""
    logout = getattr(backend, "logout", None)
    if callable(logout):
        logout()


def main(argv: Sequence[str] | None = None) -> int:
    """Parse arguments and run. Returns the process exit code."""
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    # openBIS canonicalises space/project/collection/object codes to upper case; send them that way
    # so the identifiers we write match what the instance stores (a lower-case project otherwise
    # creates the collections but then no sample can be attached to them).
    args.space = args.space.upper()
    args.project = args.project.upper()
    try:
        return _run_dry_run(args) if args.dry_run else _run_upload(args)
    except reader.CrateError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except spec.PlanError as exc:
        print(f"error: plan integrity check failed: {exc}", file=sys.stderr)
        return 2
    except mapping.PreflightError as exc:
        print(f"error: openBIS datamodel preflight failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
