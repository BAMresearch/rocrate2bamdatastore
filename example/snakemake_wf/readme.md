## Snakemake example

A dummy convergence study — five mesh configurations, each meshed → simulated → post-processed,
then one convergence plot — used to exercise the full **run → RO-Crate → openBIS** chain.

Same as [`../nextflow_wf/`](../nextflow_wf/readme.md) with 
**Snakemake**

### requirements

```
conda create -c conda-forge -c bioconda -n snakemake-env snakemake
conda activate snakemake-env
python -m pip install git+https://github.com/snakemake/snakemake-report-plugin-rocrate.git
```

### full chain

1. run the workflow, producing the data

```
conda activate snakemake-env
cd example/snakemake_wf
snakemake --use-conda --cores all results/convergence_plot.png
```

for teh rocrate report, it's better if the snakemake file lifes in the main folder (to link all producing files correctly)

2. run the reporter to get the RO-Crate

```
snakemake --reporter rocrate \
          --report-rocrate-filename wf_rocrate \
          --report-rocrate-main-tool python \
          --cores 1
```

if there is a conda related error check 'conda env export'. If there is an '(CondaExportWarning)', fix it or run 'export PYTHONWARINGS=ignore'.

3. upload with `rocrate2openbis`

```
conda activate openbis
rocrate2openbis --space MY_SPACE --project TESTPROJECT --collection TEST_WF --dry-run wf_rocrate.zip
rocrate2openbis --space MY_SPACE --project TESTPROJECT --collection TEST_WF wf_rocrate.zip
```
