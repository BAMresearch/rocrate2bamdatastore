"""Regenerate the test fixtures from the example workflows in this repository.

Every fixture is **derived from `example/`**, so when a reporter plugin changes (as in
IMPLEMENTATION_PLAN.md §14) the fixtures are re-cut by running this script rather than by finding
and trimming a crate from somewhere else. Replaces the old ``build_fixture.py`` /
``build_nextflow_fixture.py``, both of which cut fixtures out of crates that existed only on one
machine.

    python tests/test_data/build_fixtures.py                  # regenerate all
    python tests/test_data/build_fixtures.py --list            # show what would be done
    python tests/test_data/build_fixtures.py --only nextflow_wf
    python tests/test_data/build_fixtures.py --skip-run        # re-cut from existing output

**Prerequisites** (this script installs nothing) — see each example's ``readme.md``:

- `snakemake_wf`: the `snakemake-env` conda environment with `snakemake-report-plugin-rocrate`;
- `nextflow_wf`: `nextflow` on ``PATH`` (the `nf-prov` plugin is fetched on first run);
- `conda` on ``PATH`` for both — the workflows build their own environments.

The workflow outputs are dummy files, so no trimming/stubbing step is needed.
"""

from __future__ import annotations

import argparse
import dataclasses
import shutil
import subprocess
import sys
import typing
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = Path(__file__).resolve().parent

CRATE_METADATA = "ro-crate-metadata.json"

#: Engine state that is never part of the crate — caches, databases and logs.
#:
#: ``work/`` is deliberately **not** here. Nextflow keeps every task's working directory there, and
#: a task output is referenced from the crate as ``#task/<hash>/<leaf>``, which resolves to
#: ``work/<hash[:2]>/<hash[2:]>/<leaf>`` — verified 42/42 on this example. Those are the only copy
#: of any intermediate a workflow does not ``publishDir``, so dropping ``work/`` would discard
#: exactly the files §17.8 is about keeping.
#:
#: ``work/conda`` *is* scratch, though (handled in :func:`_is_scratch`): it is Nextflow's conda
#: environment cache (``NXF_CONDA_CACHEDIR`` defaults to ``$workDir/conda``), a materialised env of
#: hundreds of MB that no ``#task/<hash>`` reference ever points into. Where it lands depends only
#: on the cache-dir setting, so a run that happens to cache inside ``work/`` must not bloat the
#: fixture with it.
SCRATCH_NAMES: typing.Final[frozenset[str]] = frozenset({".nextflow", ".snakemake", "__pycache__"})


def _run(cmd: list[str], cwd: Path, hint: str) -> None:
    """Run a command, surfacing its output on failure."""
    print(f"  $ {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if proc.returncode != 0:
        sys.stderr.write(proc.stdout[-4000:])
        sys.stderr.write(proc.stderr[-4000:])
        raise SystemExit(f"command failed with exit {proc.returncode}: {' '.join(cmd)}\nSee {hint}")


def _is_scratch(relative: Path) -> bool:
    """Whether a path sits inside an engine's scratch area (or is an engine log)."""
    return (
        any(part in SCRATCH_NAMES for part in relative.parts)
        or relative.name.startswith(".nextflow")
        or relative.parts[:2] == ("work", "conda")  # Nextflow's conda env cache; see SCRATCH_NAMES
    )


def _zip_crate(source_dir: Path, destination: Path) -> None:
    """Zip a crate that the reporter wrote *in place* (metadata + payload, minus engine state).

    Includes the engine's working directory — see :data:`SCRATCH_NAMES` for why that is payload
    rather than scratch. Entries are added in sorted order so re-cutting produces a comparable
    archive.
    """
    if not (source_dir / CRATE_METADATA).is_file():
        raise SystemExit(f"no {CRATE_METADATA} in {source_dir} — did the reporter run?")

    members = sorted(
        p
        for p in source_dir.rglob("*")
        if p.is_file() and not _is_scratch(p.relative_to(source_dir))
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in members:
            zf.write(path, path.relative_to(source_dir).as_posix())


@dataclasses.dataclass(frozen=True)
class SnakemakeFixture:
    """A fixture from a Snakemake workflow reported by ``snakemake-report-plugin-rocrate``.

    The reporter writes a packaged ``.zip`` itself, so this only has to run it and copy the result.
    """

    name: str
    workflow_dir: Path
    fixture_filename: str
    target: str
    """Snakemake target that produces the workflow's data."""
    crate_name: str
    """``--report-rocrate-filename`` — must be a bare name, not a path (§14.3)."""
    main_tool: str
    """``--report-rocrate-main-tool`` — required when the env declares several tools (§14.3)."""

    def build(self, *, skip_run: bool, executables: dict[str, str]) -> None:
        hint = "example/snakemake_wf/readme.md for the prerequisites."
        snakemake = executables.get("snakemake", "snakemake")
        produced = self.workflow_dir / f"{self.crate_name}.zip"

        if not skip_run:
            _run(
                [snakemake, "--use-conda", "--cores", "all", self.target],
                cwd=self.workflow_dir,
                hint=hint,
            )
            _run(
                [
                    snakemake,
                    "--reporter",
                    "rocrate",
                    "--report-rocrate-filename",
                    self.crate_name,
                    "--report-rocrate-main-tool",
                    self.main_tool,
                    "--cores",
                    "1",
                ],
                cwd=self.workflow_dir,
                hint=hint,
            )

        if not produced.is_file():
            raise SystemExit(f"reporter did not produce {produced}")
        shutil.copy2(produced, OUT_DIR / self.fixture_filename)


@dataclasses.dataclass(frozen=True)
class NextflowFixture:
    """A fixture from a Nextflow workflow reported by the ``nf-prov`` plugin.

    Differs from Snakemake in three ways that this class exists to absorb:

    1. the crate is produced **during** the run, not by a second reporting pass;
    2. ``nf-prov`` writes a bare ``ro-crate-metadata.json`` *in the launch directory* rather than a
       packaged archive, so the crate has to be zipped here;
    3. ``nf-prov`` **overwrites ``nextflow.config``** in place with the resolved configuration,
       clobbering the committed file — so its bytes are saved and restored around the run.
    """

    name: str
    workflow_dir: Path
    fixture_filename: str
    script: str = "main.nf"

    def build(self, *, skip_run: bool, executables: dict[str, str]) -> None:
        hint = "example/nextflow_wf/readme.md for the prerequisites."
        nextflow = executables.get("nextflow", "nextflow")
        config = self.workflow_dir / "nextflow.config"

        if not skip_run:
            saved = config.read_bytes() if config.is_file() else None
            try:
                _run([nextflow, "run", self.script], cwd=self.workflow_dir, hint=hint)
            finally:
                # nf-prov rewrites nextflow.config with the resolved config; put ours back so the
                # committed source is not silently replaced by a generated one.
                if saved is not None and config.read_bytes() != saved:
                    config.write_bytes(saved)
                    print("  (restored nextflow.config, which nf-prov overwrote)")

        # Zipped *after* the restore above, deliberately: the fixture then carries the committed
        # (commented) nextflow.config rather than nf-prov's generated one. The crate records only
        # the file's @id and encodingFormat — no checksum — so the fixture stays self-consistent,
        # and anyone inspecting it sees the readable source.
        _zip_crate(self.workflow_dir, OUT_DIR / self.fixture_filename)


Fixture = SnakemakeFixture | NextflowFixture

FIXTURES: tuple[Fixture, ...] = (
    SnakemakeFixture(
        name="snakemake_wf",
        workflow_dir=REPO_ROOT / "example" / "snakemake_wf",
        fixture_filename="snakemake_wf_rocrate.zip",
        target="results/convergence_plot.png",
        crate_name="wf_rocrate",
        main_tool="python",
    ),
    NextflowFixture(
        name="nextflow_wf",
        workflow_dir=REPO_ROOT / "example" / "nextflow_wf",
        fixture_filename="nextflow_wf_rocrate.zip",
    ),
)


def build(fixture: Fixture, *, skip_run: bool, executables: dict[str, str]) -> None:
    """Produce one fixture and report where it landed."""
    print(f"[{fixture.name}] {fixture.workflow_dir.relative_to(REPO_ROOT)}")
    if not fixture.workflow_dir.is_dir():
        raise SystemExit(f"workflow directory not found: {fixture.workflow_dir}")

    fixture.build(skip_run=skip_run, executables=executables)

    destination = OUT_DIR / fixture.fixture_filename
    size_kb = destination.stat().st_size / 1024
    print(f"  -> {destination.relative_to(REPO_ROOT)} ({size_kb:.0f} kB)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--only", help="regenerate just this fixture (see --list)")
    ap.add_argument("--list", action="store_true", help="show the fixtures and exit")
    ap.add_argument(
        "--skip-run",
        action="store_true",
        help="do not run the workflow; re-cut the fixture from output already on disk",
    )
    ap.add_argument("--snakemake", default="snakemake", help="snakemake executable")
    ap.add_argument("--nextflow", default="nextflow", help="nextflow executable")
    args = ap.parse_args()

    if args.list:
        for f in FIXTURES:
            kind = type(f).__name__.replace("Fixture", "")
            print(
                f"{f.name:14} {kind:10} "
                f"{f.workflow_dir.relative_to(REPO_ROOT)} -> {f.fixture_filename}"
            )
        return

    selected: typing.Sequence[Fixture] = FIXTURES
    if args.only:
        selected = [f for f in FIXTURES if f.name == args.only]
        if not selected:
            raise SystemExit(f"unknown fixture {args.only!r}; see --list")

    executables = {"snakemake": args.snakemake, "nextflow": args.nextflow}
    for fixture in selected:
        build(fixture, skip_run=args.skip_run, executables=executables)


if __name__ == "__main__":
    main()
