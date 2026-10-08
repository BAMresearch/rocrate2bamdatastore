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

## What was removed, and what coverage went with it

Two fixtures were dropped when this became example-derived (recoverable from git history if needed):

- **`fenics_rocrate.zip`** — cut by the old `build_fixture.py` from a 120 MB crate that exists only
  on the original machine, so nobody else could regenerate it. It was the **only** coverage of the
  oldest reference shape (`FormalParameter` → `workExample`, plugin v1.2.6 — §14.1). Crates in that
  form do still exist in the wild, so that shape is now untested; §15.1 records the SPARQL query
  that handles it, and re-adding a fixture for it would mean committing a crate we cannot
  regenerate. Deliberate trade: reproducibility over breadth.
- **`snakemake_rocrate_plugin_upstream.zip`** — the plugin repository's own example, downloaded. It
  checked that our example workflow is not unrepresentative, which was useful once (§14.2 confirmed
  the same two defects on it) but is not worth keeping a downloaded blob for.

The Berlin-timestamp contract that `fenics_rocrate.zip` used to exercise at crate level is still
covered at unit level by `tests/test_util.py` (`test_localize_attaches_berlin_summer_offset`,
`test_parse_detects_inverted_pair`), so dropping it loses no guarantee — only an integration path.
