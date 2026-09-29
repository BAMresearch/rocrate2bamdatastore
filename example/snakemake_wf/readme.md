## Snakemake example

### requirements
```
conda create -c conda-forge -c bioconda -n snakemake-env snakemake
conda activate snakemake-env
python -m pip install git+https://github.com/izus-fokus/snakemake-report-plugin-metadata4ing
```

### full chain
1. run workflow for producing data
```
conda activate snakemake-env
cd snakemake_wf
snakemake --use-conda --cores all results/convergence_plot.png
```

2. run reporter plugin to get rocrate
```
conda activate snakemake-env
snakemake --reporter metadata4ing --report-metadata4ing-profile provenance-run-crate-0.5 --report-metadata4ing-filename wf_rocrate --cores 1
```

3. run rocrate2openbis for uploading
```
conda activate openbis
rocrate2openbis --space 7.7_ARADERMACHER --project TESTPROJECT --collection TEST_WF --dry-run wf_rocrate.zip 
rocrate2openbis --space 7.7_ARADERMACHER --project TESTPROJECT --collection TEST_WF wf_rocrate.zip 
```
