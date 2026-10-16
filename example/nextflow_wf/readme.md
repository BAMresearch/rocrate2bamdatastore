## Nextflow example

A dummy convergence study — five mesh configurations, each meshed → simulated → post-processed,
then one convergence plot — used to exercise the full **run → RO-Crate → openBIS** chain.

Same as [`../snakemake_wf/`](../snakemake_wf/readme.md) with 
**Nextflow**

### requirements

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

> **Note — inputs are declared as `params` on purpose.** nf-prov ≥ 1.8.0 recognises a file param, **copies the file into the crate**, and gives it a *relative* `<param>/<basename>` `@id`. Otherwise absolute pathes, which are difficult to upload.

### full chain

No separate step required as in Snakemake.
Nextflow `nf-prov` writes the crate **as part of the run**.

1. run the workflow — this also produces the crate

```
conda activate nextflow
cd example/nextflow_wf
nextflow run main.nf
```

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

> **Note ** Nextflow RO-Crate has an additional CreateAction step `publish`mirroring the `copy`step from work directory to result directory. It will be also uploaded to openbis

```
conda activate openbis
cd example/nextflow_wf
rocrate2openbis --space 7.7_ARADERMA --project TESTPROJECT --collection NEXTFLOW_WF --dry-run .
rocrate2openbis --space 7.7_ARADERMA --project TESTPROJECT --collection NEXTFLOW_WF .
```

To re-run from scratch, delete `results/`, `work/`, `.nextflow/`, the copied `*_script/` and
`mesh*_input/` dirs, and `ro-crate-metadata.json`.



