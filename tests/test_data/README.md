# Test crates

Every fixture here is **generated from an example workflow in this repository** — never downloaded,
never cut from a crate that only exists on one machine. That is the point: when a reporter plugin
changes (as in `IMPLEMENTATION_PLAN.md` §14, where the Snakemake plugin moved repositories and
changed its crate shape), the fixtures are re-cut by **running a script**, not by hunting for a new
crate and trimming it.

| Fixture | Generated from | Producer |
|---|---|---|
| `snakemake_wf_rocrate.zip` | `example/snakemake_wf/` | `snakemake-report-plugin-rocrate` 0.1.0 |

## Regenerating

    python tests/test_data/build_fixtures.py            # all
    python tests/test_data/build_fixtures.py --list     # show what would be done
    python tests/test_data/build_fixtures.py --only snakemake_wf

Needs the `snakemake-env` environment with the reporter plugin installed, and `conda` on `PATH` —
see `example/snakemake_wf/readme.md` → requirements. The script runs the workflow, runs the
reporter, and copies the crate here. The workflow's outputs are dummy files, so **no trimming or
stubbing step is needed** and the whole crate is ~31 kB.

After regenerating, expect the counts asserted in `tests/test_planner.py` (54 objects, 37 ENTRY,
17 steps, 37 datasets) to need updating if the workflow or plugin changed what it emits — that is
the fixture doing its job.

## What was removed

Two fixtures were dropped when this became example-derived (recoverable from git history):

- **`fenics_rocrate.zip`** — cut by the old `build_fixture.py` from a 120 MB crate that exists only
  on the original machine, so nobody else could regenerate it. It covered the superseded reporter's
  oldest reference shape, which `IMPLEMENTATION_PLAN.md` §16 puts **out of scope**.
- **`snakemake_rocrate_plugin_upstream.zip`** — the plugin repository's own example, downloaded. It
  checked that our example workflow is not unrepresentative, which was useful once (§14.2 confirmed
  the same two defects on it) but is not worth keeping a downloaded blob for.
