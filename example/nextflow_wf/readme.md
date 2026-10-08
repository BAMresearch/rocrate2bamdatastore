## Nextflow example

The same dummy convergence study as [`../snakemake_wf/`](../snakemake_wf/readme.md), ported to
**Nextflow**: five mesh configurations, each meshed → simulated → post-processed, then one
convergence plot over all five. Identical `scripts/`, `inputs/` and published `results/` layout.

It exists to test whether `rocrate2openbis` really is **workflow-tool agnostic** — the premise in
`IMPLEMENTATION_PLAN.md` §1, which §17 (Phase 6) is currently working through. Point the uploader at
this crate and at the Snakemake one and compare.

### requirements

Nextflow needs **Java 17+** and a `conda` on `PATH` (the workflow builds `envs/dummy.yml` itself).
Installing Nextflow from conda brings its own JDK:

```
conda create -c conda-forge -c bioconda -n nextflow nextflow
conda activate nextflow
nextflow -version
```

The RO-Crate comes from the **`nf-prov`** plugin, which Nextflow downloads on first use — so the
first run needs **network access**. It is declared in `nextflow.config` (`nf-prov@1.7.0`, the
version used by the reference crate this example was modelled on). Nothing to pip-install.

### full chain

Note the difference from the Snakemake example: there, the crate is a **separate reporting pass**
(`snakemake --reporter metadata4ing …`). Here `nf-prov` writes the crate **as part of the run**, so
steps 1 and 2 collapse into one command.

1. run the workflow — this also produces the crate

```
conda activate nextflow
cd example/nextflow_wf
nextflow run main.nf
```

Produces:

- `results/mesh_1/` … `results/mesh_5/` — `output_mesh.yaml`, `mesh.msh`, `output_sim.yaml`,
  `sim.xdmf`, `output_post.yaml`, plus the three `log_*.log` files
- `results/convergence_plot.png` and `results/log_convergence_plot.log`
- **`ro-crate-metadata.json`** in this directory — the crate
- `work/` and `.nextflow/` — Nextflow's scratch and state (both gitignored)

> ⚠️ **`nf-prov` overwrites `nextflow.config`.** It records the *resolved* configuration for the
> crate by rewriting this file in place — comments gone, generated keys (`runName`, `workDir`,
> `poolSize`, …) added, and any `-c override.config` you passed baked in. The committed version is
> therefore clobbered by every run. Restore it with `git checkout -- nextflow.config` before
> committing anything else from this folder. (This is also why the reference crate's
> `nextflow.config` looks machine-generated.)

2. upload with `rocrate2openbis`

`nf-prov` writes a bare `ro-crate-metadata.json` next to `main.nf` rather than a packaged `.zip`.
That needs no zipping: the uploader accepts a **directory** as well as a `.zip`, so point it at this
folder. Always dry-run first.

```
conda activate openbis
cd example/nextflow_wf
rocrate2openbis --space 7.7_ARADERMA --project TESTPROJECT --collection NEXTFLOW_WF --dry-run .
rocrate2openbis --space 7.7_ARADERMA --project TESTPROJECT --collection NEXTFLOW_WF .
```

To re-run from scratch, delete `results/`, `work/`, `.nextflow/` and `ro-crate-metadata.json`.
Re-running the uploader into the same `--collection` is a no-op by design (see the main
[`README.md`](../../README.md) → *Re-running is safe*).

### measured result — the uploader does not handle this crate yet

Both workflows were run and both crates uploaded in `--dry-run` on 2026-10-06. Same workflow, same
scripts, same 42 published files:

| | Snakemake | Nextflow |
|---|---|---|
| objects | 53 (36 ENTRY, 17 STEP) | 113 (54 ENTRY, **59** STEP — 42 of them `publish`) |
| datasets | 36 | 45 |
| files wrongly reported `MISSING` | 0 | **9** (all present on disk) |
| steps with any provenance link | all real ones | **0 of 59** |

**The provenance graph comes out empty** — which is the entire point of the tool, so this crate is
not usable yet. It exits 0, so an exit-code check will not catch it. Details and the planned fix are
in `IMPLEMENTATION_PLAN.md` §17 (Phase 6); the short version:

- **Inputs** (`CreateAction.object`) point at `file:///…` absolute paths — *your* machine's paths,
  which is how `nf-prov` records inputs staged from outside the work directory. They are real `File`
  entities, but the uploader matches them by `name` rather than `@id`, so nothing resolves. Same
  cause as the over-long object codes.
- **Outputs** (`result`) point at `#task/<hash>/<leaf>` placeholders carrying only the leaf name —
  and five different files here are called `mesh.msh`. Resolving one requires following the matching
  **`publish`** action, which maps it to the published path. Measured: that bridge covers all 42
  outputs with none unresolved — so `publish` actions are *load-bearing*, not noise.

A lead that did **not** help, so you need not retry it: `nf-prov` warns *"Could not identify process
definition … resulting RO-Crate may be invalid (hint: define each process in a separate module
script)"*. Splitting all four processes into `modules/*.nf` silences the warning but leaves the
result identical — still 0/59 linked.

One difference that is genuinely **not** an uploader bug: **log files appear in the Nextflow crate**
but not the Snakemake one. Both workflows write `log_*.log`, but Snakemake's `log:` outputs are not
declared in its crate, whereas these are declared process outputs. Engine/plugin difference.
