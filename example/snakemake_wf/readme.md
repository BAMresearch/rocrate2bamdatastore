## Snakemake example

A dummy convergence study — five mesh configurations, each meshed → simulated → post-processed,
then one convergence plot — used to exercise the full **run → RO-Crate → openBIS** chain.

### requirements

The reporter plugin **moved and was rewritten**: `izus-fokus/snakemake-report-plugin-metadata4ing`
is superseded by [`snakemake/snakemake-report-plugin-rocrate`](https://github.com/snakemake/snakemake-report-plugin-rocrate).
The reporter name and every flag changed with it (`metadata4ing` → `rocrate`).

```
conda create -c conda-forge -c bioconda -n snakemake-env snakemake
conda activate snakemake-env
python -m pip install git+https://github.com/snakemake/snakemake-report-plugin-rocrate.git
```

> The old plugin is only needed to re-read **crates produced before the move**; it is not required
> for this example. The two can coexist in one environment — the reporter names differ.

### full chain

1. run the workflow, producing the data

```
conda activate snakemake-env
cd example/snakemake_wf
snakemake --use-conda --cores all results/convergence_plot.png
```

2. run the reporter to get the RO-Crate

```
snakemake --reporter rocrate \
          --report-rocrate-filename wf_rocrate \
          --report-rocrate-main-tool python \
          --cores 1
```

Two things differ from the old plugin and will stop you otherwise:

- **`--report-rocrate-main-tool` is required** whenever a rule's environment declares more than one
  tool. Here `envs/dummy.yml` has `python`, `matplotlib` and `pyyaml`, so the run aborts with
  *"Multiple software tools were found"* until you name one.
- **`--report-rocrate-filename` must be a bare name**, not a path — a value containing `/` is
  rejected as *"contains illegal characters"*. The crate is written to the working directory, and
  `.zip` is appended for you.

The plugin validates its own output before writing, and prints
`RO-Crate validation succeeded for profile provenance-run-crate-0.5`.

3. upload with `rocrate2openbis`

```
conda activate openbis
rocrate2openbis --space 7.7_ARADERMA --project TESTPROJECT --collection TEST_WF --dry-run wf_rocrate.zip
rocrate2openbis --space 7.7_ARADERMA --project TESTPROJECT --collection TEST_WF wf_rocrate.zip
```

### status with the new plugin

Measured 2026-10-08 on this workflow, old plugin vs new, same run:

| | metadata4ing 2.0.4 | rocrate 0.1.0 |
|---|---|---|
| objects / steps | 53 / 17 | 54 / 17 |
| files reported `MISSING` | 0 | 0 |
| provenance chain | links | links |
| `start_date` in openBIS format | **17 / 17** | **0 / 17** |
| run-wrapper step | `benchmark`, no links | `workflow run`, 9 parents + 1 child |

**Structurally the new crate is better** — actions reference `File` entities directly instead of
going through `FormalParameter`, so there is one less indirection to resolve. Two things still need
work on our side, both recorded in [`IMPLEMENTATION_PLAN.md`](../../IMPLEMENTATION_PLAN.md) §14:

- **Timestamps.** The new plugin emits ISO-8601 with an offset
  (`2026-09-28T10:56:31.406+00:00`); `util/timestamps.localize_berlin` only parses the old naive
  form, so the raw string passes through and openBIS would reject it. Note these already carry a
  timezone, so they should be *converted*, not reinterpreted as Berlin local time (§12 point 1).
- **The `workflow run` wrapper** declares the run's overall inputs and outputs, so unlike the old
  `benchmark` wrapper it is not caught by the `is_synthetic` rule and uploads with links that
  duplicate the real steps' edges (86 edges vs 76). §14.2 records this as an open decision.
