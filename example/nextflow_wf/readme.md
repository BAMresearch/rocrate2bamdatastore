## Nextflow example

The same dummy convergence study as [`../snakemake_wf/`](../snakemake_wf/readme.md), ported to
**Nextflow**: five mesh configurations, each meshed → simulated → post-processed, then one
convergence plot over all five. Identical `scripts/`, `inputs/` and published `results/` layout.

It exists to test whether `rocrate2openbis` really is **workflow-tool agnostic** — the premise in
`IMPLEMENTATION_PLAN.md` §1. As of nf-prov 1.8.0 the uploader reads this crate end-to-end with no
Nextflow-specific code (see *measured result* below); point it at this crate and at the Snakemake
one and compare.

### requirements

Nextflow needs **Java 17+** and a `conda` on `PATH` (the workflow builds `envs/dummy.yml` itself).
Installing Nextflow from conda brings its own JDK:

```
conda create -c conda-forge -c bioconda -n nextflow nextflow
conda activate nextflow
nextflow -version
```

The RO-Crate comes from the **`nf-prov`** plugin, which Nextflow downloads on first use — so the
first run needs **network access**. It is declared in `nextflow.config` as **`nf-prov@1.8.0`**,
which in turn requires **Nextflow ≥ 26.10.0**. If your conda Nextflow is older, update it with
`nextflow self-update` (or pin one run: `export NXF_VER=26.10.0`) — bioconda can lag a new release
by a few days. Nothing to pip-install.

> **Note — inputs are declared as `params` on purpose.** Every input file (the four `scripts/` and
> the five `inputs/mesh_N/input.yaml`) is its own `params.*` entry in `main.nf`, declared
> `format: file-path` in `nextflow_schema.json`. nf-prov ≥ 1.8.0 recognises a file param, **copies
> the file into the crate**, and gives it a *relative* `<param>/<basename>` `@id`. Passing inputs
> any other way (e.g. `file("${projectDir}/…")` straight in the workflow body) makes Nextflow core's
> `PathNormalizer` emit an absolute `file:///…` `@id` instead, which the uploader cannot resolve to
> bytes in the crate — see `IMPLEMENTATION_PLAN.md` §17.3. The trade-off is that each input now
> exists twice on disk: once at its source and once copied under `<param>/`.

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
- `meshing_script/`, `sim_script/`, …, `mesh1_input/` … `mesh5_input/` — the input files nf-prov
  copied into the crate, one dir per file param (gitignored)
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

To re-run from scratch, delete `results/`, `work/`, `.nextflow/`, the copied `*_script/` and
`mesh*_input/` dirs, and `ro-crate-metadata.json`.
Re-running the uploader into the same `--collection` is a no-op by design (see the main
[`README.md`](../../README.md) → *Re-running is safe*).

### measured result — the uploader reads this crate end-to-end

Measured in `--dry-run` on 2026-10-16 with **nf-prov 1.8.0** and inputs routed through file params:

| | Snakemake | Nextflow |
|---|---|---|
| objects | 53 (36 ENTRY, 17 STEP) | 114 (55 ENTRY, **59** STEP — 42 of them `publish`) |
| datasets | 36 | 55 |
| files reported `MISSING` | 0 | **0** (was 9 under nf-prov ≤ 1.7.0) |
| real steps with a provenance link | all | **17 of 17** (was 0 of 59) |

The per-mesh chain links correctly — `GenerateMesh → RunSimulation → PostProcessing →
ConvergencePlot` through the shared files — and `check_integrity` passes. The fix was entirely on
the **producer** side (file params, above); the uploader needed no Nextflow-specific code, because
the copied-in inputs are plain crate-relative `File` entities the shared SPARQL link query already
matches (`IMPLEMENTATION_PLAN.md` §15 / §17.3).

Two things are the same as before and are *not* uploader bugs:

- **Outputs** (`result`) point at `#task/<hash>/<leaf>` placeholders, resolved to the published path
  by the matching **`publish`** action — so the 42 `publish` actions are *load-bearing*, not noise
  (they appear as synthetic wrapper steps). The one residual absolute path, `main.nf`'s
  `#module/*` tool `url`, is metadata the uploader never resolves to bytes.
- A lead that did **not** help, so you need not retry it: `nf-prov` warns *"Could not identify
  process definition … (hint: define each process in a separate module script)"*. Splitting the
  processes into `modules/*.nf` silences the warning but changes nothing in the result.

One difference that is genuinely **not** an uploader bug: **log files appear in the Nextflow crate**
but not the Snakemake one. Both workflows write `log_*.log`, but Snakemake's `log:` outputs are not
declared in its crate, whereas these are declared process outputs. Engine/plugin difference.
