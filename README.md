# rocrate2openbis

Upload the contents of an [RO-Crate](https://www.researchobject.org/ro-crate/) — the files and
provenance of a computational-workflow run — into the BAM **openBIS** datastore.

The crate is the one produced by the Snakemake report plugin
[`snakemake-report-plugin-metadata4ing`](https://github.com/izus-fokus/snakemake-report-plugin-metadata4ing),
so any Snakemake workflow that enables that reporter can be uploaded with no workflow-specific code.

> **Status: prototype, read and write paths working.** Phases 0–2 are built; the upload has been
> verified end-to-end against the `playground` instance. See
> [`IMPLEMENTATION_PLAN.md`](IMPLEMENTATION_PLAN.md) for the design and
> [`HANDOVER.md`](HANDOVER.md) for the findings behind it.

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
rocrate2openbis --space 7.7_ARADERMA --project MY_PROJECT path/to/crate.zip
```

You are prompted for your openBIS username and password. Each run (subfolder) of the crate becomes
a **collection**; files become `ENTRY` objects and rules become `EXPERIMENTAL_STEP` objects, linked
by parent/child relationships.

Preview what *would* be uploaded, without contacting openBIS:

```bash
rocrate2openbis --space 7.7_ARADERMA --project MY_PROJECT --dry-run path/to/crate.zip
```

### Re-running is safe (idempotent)

Every object gets a **deterministic code** derived from the crate (`FILE_1_1_MESH_MSH`,
`STEP_1_1_CREATE_MESH`, collection `RUN_1_1`), which gives it a stable openBIS identifier
`/SPACE/PROJECT/CODE`. Before creating anything, the tool looks that identifier up exactly:

> **If an object — or its dataset — with the same `/space/project/code` already exists, it is not
> created or re-uploaded.** It is found and skipped.

So re-running the same command is a no-op, and an interrupted upload **resumes**: objects and
datasets already written are skipped and only the missing ones are created. (openBIS upper-cases all
codes and object codes are unique per *space*, so the space/project you pass are normalised to upper
case and the run key is part of every code.)

### Options

| Option | Meaning |
|---|---|
| `--space`, `--project` | target openBIS space and project (required) |
| `--url` | openBIS instance (default: playground) |
| `--dry-run` [`--json`] | build and print the plan; never contacts openBIS |
| `--on-missing-file {ask,fail,skip}` | a file declared in the crate is absent from the zip (default `ask`) |
| `--upload-subcrate-zips` | also upload the aggregate's nested subcrate zips (off; doubles storage) |
| `--fail-fast` | stop at the first failing run (default: continue and report) |
| `-v`, `--verbose` | DEBUG logging: full tracebacks and pybis/HTTP detail |

## Development

```bash
pip install -e ".[dev]"
pytest                 # offline test suite, runs against tests/test_data/
black . && isort .     # formatting
```

The fixture in `tests/test_data/` is a trimmed copy of the real crate (all metadata kept, the heavy
`mesh.msh` / `solution_field_data.zip` payloads stubbed). Rebuild it from the real 120 MB crate
with `python tests/test_data/build_fixture.py`.
