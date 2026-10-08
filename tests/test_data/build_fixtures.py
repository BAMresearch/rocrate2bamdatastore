"""Regenerate the test fixtures from the example workflows in this repository.

Replaces the old ``build_fixture.py``, which cut a fixture out of a 120 MB crate that existed only
on one machine. Every fixture is now **derived from `example/`**, so when a reporter plugin changes
(as in IMPLEMENTATION_PLAN.md §14) the fixtures are re-cut by running this script rather than by
finding and trimming a crate from somewhere else.

    python tests/test_data/build_fixtures.py             # regenerate all
    python tests/test_data/build_fixtures.py --list      # show what would be done
    python tests/test_data/build_fixtures.py --only snakemake_wf

**Prerequisites** (this script does not install anything):

- the `snakemake-env` conda environment, with `snakemake-report-plugin-rocrate` installed —
  see `example/snakemake_wf/readme.md` → requirements;
- `conda` on ``PATH`` (the workflow builds `envs/dummy.yml` itself);
- network access the first time, if the plugin still needs fetching.

The workflow outputs are dummy files, so no trimming/stubbing step is needed — the whole crate is
~30 kB and is committed as-is.
"""

from __future__ import annotations

import argparse
import dataclasses
import shutil
import subprocess
import sys
import typing
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = Path(__file__).resolve().parent


@dataclasses.dataclass(frozen=True)
class Fixture:
    """One fixture and the example workflow it is generated from."""

    name: str
    """Short key for ``--only``."""
    workflow_dir: Path
    """Directory holding the workflow sources."""
    target: str
    """Snakemake target that produces the workflow's data."""
    crate_name: str
    """``--report-rocrate-filename`` value (a bare name; the plugin appends ``.zip``)."""
    main_tool: str
    """``--report-rocrate-main-tool`` — required when the env declares several tools (§14.3)."""
    fixture_filename: str
    """Name the crate is committed under in ``tests/test_data/``."""

    @property
    def produced(self) -> Path:
        return self.workflow_dir / f"{self.crate_name}.zip"

    @property
    def destination(self) -> Path:
        return OUT_DIR / self.fixture_filename


FIXTURES: tuple[Fixture, ...] = (
    Fixture(
        name="snakemake_wf",
        workflow_dir=REPO_ROOT / "example" / "snakemake_wf",
        target="results/convergence_plot.png",
        crate_name="wf_rocrate",
        main_tool="python",
        fixture_filename="snakemake_wf_rocrate.zip",
    ),
)


def _run(cmd: list[str], cwd: Path) -> None:
    """Run a command, surfacing its output on failure."""
    print(f"  $ {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if proc.returncode != 0:
        sys.stderr.write(proc.stdout[-4000:])
        sys.stderr.write(proc.stderr[-4000:])
        raise SystemExit(
            f"command failed with exit {proc.returncode}: {' '.join(cmd)}\n"
            "See example/snakemake_wf/readme.md for the prerequisites."
        )


def build(fixture: Fixture, *, snakemake: str = "snakemake") -> None:
    """Run the workflow, run the reporter, and copy the resulting crate into ``tests/test_data``."""
    print(f"[{fixture.name}] {fixture.workflow_dir.relative_to(REPO_ROOT)}")
    if not fixture.workflow_dir.is_dir():
        raise SystemExit(f"workflow directory not found: {fixture.workflow_dir}")

    # 1. produce the data (a no-op if results/ is already complete and up to date)
    _run([snakemake, "--use-conda", "--cores", "all", fixture.target], cwd=fixture.workflow_dir)

    # 2. produce the crate
    _run(
        [
            snakemake,
            "--reporter",
            "rocrate",
            "--report-rocrate-filename",
            fixture.crate_name,
            "--report-rocrate-main-tool",
            fixture.main_tool,
            "--cores",
            "1",
        ],
        cwd=fixture.workflow_dir,
    )

    if not fixture.produced.is_file():
        raise SystemExit(f"reporter did not produce {fixture.produced}")

    shutil.copy2(fixture.produced, fixture.destination)
    size_kb = fixture.destination.stat().st_size / 1024
    print(f"  -> {fixture.destination.relative_to(REPO_ROOT)} ({size_kb:.0f} kB)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--only", help="regenerate just this fixture (see --list)")
    ap.add_argument("--list", action="store_true", help="show the fixtures and exit")
    ap.add_argument(
        "--snakemake", default="snakemake", help="snakemake executable (default: %(default)s)"
    )
    args = ap.parse_args()

    if args.list:
        for f in FIXTURES:
            print(f"{f.name:14} {f.workflow_dir.relative_to(REPO_ROOT)} -> {f.fixture_filename}")
        return

    selected: typing.Iterable[Fixture] = FIXTURES
    if args.only:
        selected = [f for f in FIXTURES if f.name == args.only]
        if not selected:
            raise SystemExit(f"unknown fixture {args.only!r}; see --list")

    for fixture in selected:
        build(fixture, snakemake=args.snakemake)


if __name__ == "__main__":
    main()
