# Test crates

Every fixture here is **generated from an example workflow in this repository** — never downloaded,
never cut from a crate that only exists on one machine. That is the point: when a reporter plugin
changes (as in `IMPLEMENTATION_PLAN.md` §14, where the Snakemake plugin moved repositories and
changed its crate shape), the fixtures are re-cut by **running a script**, not by hunting for a new
crate and trimming it.

| Fixture | Generated from | Producer | Status |
|---|---|---|---|
| `snakemake_wf_rocrate.zip` | `example/snakemake_wf/` | `snakemake-report-plugin-rocrate` 0.1.0 | the suite's primary fixture |
| `nextflow_wf_rocrate.zip` | `example/nextflow_wf/` | Nextflow + `nf-prov` 1.8.0 | asserted on by `tests/test_nextflow.py` |

## Regenerating

    python tests/test_data/build_fixtures.py                   # all
    python tests/test_data/build_fixtures.py --list            # show what would be done
    python tests/test_data/build_fixtures.py --only nextflow_wf
    python tests/test_data/build_fixtures.py --skip-run        # re-cut from output already on disk

Prerequisites are per-example and the script installs nothing — see each workflow's `readme.md`.
Both need `conda` on `PATH`; Snakemake additionally needs `snakemake-env` with the reporter plugin,
Nextflow needs `nextflow` (it fetches `nf-prov` itself on first run).

The workflows' outputs are dummy files, so **no trimming or stubbing step is needed**.

`--skip-run` re-cuts a fixture from whatever the workflow last produced, which is useful when only
the packaging changed and re-running would be wasted work.

### The two engines package crates differently

- **Snakemake** — the reporter writes a packaged `.zip`; the script just copies it.
- **Nextflow** — `nf-prov` writes a bare `ro-crate-metadata.json` *into the launch directory*, so
  the script zips the crate itself. **`work/` is included**: a task output is referenced as
  `#task/<hash>/<leaf>` and lives at `work/<hash[:2]>/<hash[2:]>/<leaf>` (42/42 resolve), and it is
  the only copy of any intermediate the workflow does not `publishDir` — see
  `IMPLEMENTATION_PLAN.md` §17.8. Only genuine engine state is excluded (`.nextflow*`,
  `__pycache__`, and `work/conda` — Nextflow's conda-env cache, which a run may materialise inside
  `work/` and which no `#task/<hash>` reference points into).
  It also **saves and restores `nextflow.config`**, because `nf-prov` overwrites that file in place
  with the resolved configuration and would otherwise clobber the committed source.

## The Nextflow fixture

Since **nf-prov 1.8.0** the uploader reads this crate end-to-end (`tests/test_nextflow.py`): inputs
are routed through file params, so each is copied into the crate with a relative `@id` and resolves
— all **17** real steps linked (of the 59 actions; the other 42 are `publish` wrappers) and **0**
files missing, where under `nf-prov` ≤ 1.7.0 it was 0 of 59 linked and 9 missing. See
`IMPLEMENTATION_PLAN.md` §17.3 and `example/nextflow_wf/readme.md`. The fixture holds only the task
`work/` dirs the crate actually references (stale dirs from earlier runs are pruned before zipping).

## What was removed

Fixtures dropped when this became example-derived (all recoverable from git history):

- **`fenics_rocrate.zip`** and its `build_fixture.py` — cut from a 120 MB crate that exists only on
  the original machine. It covered the superseded Snakemake reporter's oldest reference shape,
  which §16 puts **out of scope**.
- **`fenics_nextflow_rocrate.zip`** and its `build_nextflow_fixture.py` — trimmed from an
  externally-obtained Nextflow crate. Replaced by `nextflow_wf_rocrate.zip`, which is generated
  from a workflow in this repository and so can be re-cut when `nf-prov` changes.
- **`snakemake_rocrate_plugin_upstream.zip`** — the plugin repository's own example, downloaded. It
  served its purpose once (§14.2 confirmed the same defects independently of our workflow) and is
  not worth keeping a downloaded blob for.
