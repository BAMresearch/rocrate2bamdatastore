## Nextflow example

The same dummy convergence study as [`../snakemake_wf/`](../snakemake_wf/readme.md), ported to
**Nextflow**: five mesh configurations, each meshed → simulated → post-processed, then one
convergence plot over all five. Identical `scripts/`, `inputs/` and published `results/` layout.

It exists to test whether `rocrate2openbis` really is **workflow-tool agnostic** — the premise in
`IMPLEMENTATION_PLAN.md` §1, which §14 (Phase 6) is currently working through. Point the uploader at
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

### what to compare, and expected differences

Phase 6 (`IMPLEMENTATION_PLAN.md` §14) is open precisely because a Nextflow crate exercises paths
the uploader was never built for. When comparing the two crates, these differences are **expected
and are not uploader bugs**:

- **Log files appear in the Nextflow crate.** Both workflows write `log_*.log` into `results/`, but
  Snakemake's `log:` outputs are not declared in its crate, whereas these are declared process
  outputs and so do appear. An engine/plugin difference, not ours.
- **`publish` steps.** `publishDir` makes Nextflow record a `publish` action per published file,
  which currently shows up as an extra `EXPERIMENTAL_STEP`. What those actions are *for* is an open
  question in §14.3.
- **No `Snakefile` → script spine.** That link topology (§6) is specific to how the Snakemake crate
  declares its workflow file; `main.nf` is the `mainEntity` here but the spine is not reconstructed.

If the dry-run reports files as `MISSING` that plainly exist, or object codes that look absurdly
long, that is defect 1/2 in §14.1 — already known, being chased upstream, **not** something to
debug here.
