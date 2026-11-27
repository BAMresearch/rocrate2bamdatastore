# rocrate2openbis

**UNDER DEVELOPMENT**

Upload the contents of an [RO-Crate](https://www.researchobject.org/ro-crate/) — the files and
provenance of a computational-workflow run — into the BAM **openBIS** datastore.

The crate is the one produced by the Snakemake report plugin
[`snakemake-report-plugin-rocrate`](https://github.com/snakemake/snakemake-report-plugin-rocrate),
so any Snakemake workflow that enables that reporter can be uploaded with no workflow-specific code.
Nextflow runs are also read end-to-end when the [`nf-prov`](https://github.com/nextflow-io/nf-prov)
plugin (≥ 1.8.0) writes the crate and inputs are passed as file params — see
[`example/nextflow_wf/readme.md`](example/nextflow_wf/readme.md).

> **Status: prototype, read and write paths working.** Phases 0–3 are built: crates are single-run,
> and every object lands in the one collection named by `--collection`. Verified end-to-end against
> the `playground` instance, both under the prior per-run-collection model (Phase 2) and the current
> single-collection model (Phase 3). See [`IMPLEMENTATION_PLAN.md`](IMPLEMENTATION_PLAN.md) for the
> design and [`HANDOVER.md`](HANDOVER.md) for the findings behind it.

## Install

With conda (creates the `openbis` environment and installs the package into it):

```bash
conda env create -f env.yml
conda activate openbis
```

Or into an existing Python environment:

```bash
pip install -e .
```

## Usage

```bash
rocrate2openbis --space MY_SPACE --project MY_PROJECT --collection RUN_2026_09_25 path/to/crate.zip
```

You are prompted for your openBIS username and password. The crate is single-run; every object it
produces — files as `ENTRY` objects and rules as `EXPERIMENTAL_STEP` objects, linked by parent/child
relationships — lands in the **one collection** named by `--collection`.

Preview what *would* be uploaded, without contacting openBIS:

```bash
rocrate2openbis --space MY_SPACE --project MY_PROJECT --collection RUN_2026_09_25 --dry-run path/to/crate.zip
```

### Re-running is safe (idempotent)

Every object gets a **deterministic code**, built the same way for every object:

```
<FILE|STEP>_<collection>_<the entity's RO-Crate @id, sanitized>
```

A file's `@id` is its path in the crate, a step's is the workflow's per-job identifier — so
`results/mesh_4/mesh.msh` becomes `FILE_MY_COLLECTION_RESULTS_MESH_4_MESH_MSH` and
`#processing_step_13` becomes `STEP_MY_COLLECTION_PROCESSING_STEP_13`. That gives each object a
stable openBIS identifier `/SPACE/PROJECT/CODE`. Before creating anything, the tool looks that
identifier up exactly:

> **If an object — or its dataset — with the same `/space/project/code` already exists, it is not
> created or re-uploaded.** It is found and skipped.

So re-running the same command is a no-op, and an interrupted upload **resumes**: objects and
datasets already written are skipped and only the missing ones are created. (openBIS upper-cases all
codes and object codes are unique per *space*, so the space/project/collection you pass are
normalised to upper case and the collection name is part of every object code — two different
crates uploaded into two different collections in the same space never collide.)

Codes are identifiers, not labels: a step's code carries its `@id`, while the readable rule name
(`GenerateMesh_13`) is the object's **name** in openBIS, which is what the UI shows.

### Options

| Option | Meaning |
|---|---|
| `--space`, `--project`, `--collection` | target openBIS space, project, and collection (required); every object lands in that one collection |
| `--url` | openBIS instance (default: playground) |
| `--dry-run` [`--json`] | build and print the plan; never contacts openBIS |
| `--on-missing-file {ask,fail,skip}` | a file declared in the crate is absent from the zip (default `ask`) |
| `--fail-fast` | stop at the first failing collection (default: continue and report) |
| `-v`, `--verbose` | DEBUG logging: full tracebacks and pybis/HTTP detail |

## Development

```bash
pip install -e ".[dev]"
pytest                 # offline test suite, runs against tests/test_data/
black . && isort .     # formatting
```

The fixtures in `tests/test_data/` are **generated from the example workflows in this repository**
(`example/snakemake_wf/` and `example/nextflow_wf/`), so they can be re-cut whenever a reporter
plugin changes:

```bash
python tests/test_data/build_fixtures.py             # both
python tests/test_data/build_fixtures.py --only nextflow_wf
```

That needs the `snakemake-env` environment with the reporter plugin installed (Snakemake), or a
`nextflow` env with `nf-prov` (Nextflow) — see each example's `readme.md`
([snakemake](example/snakemake_wf/readme.md), [nextflow](example/nextflow_wf/readme.md)). Details
and the rationale are in [`tests/test_data/README.md`](tests/test_data/README.md).
