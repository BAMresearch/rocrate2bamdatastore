# rocrate2openbis

Upload the contents of an [RO-Crate](https://www.researchobject.org/ro-crate/) — the files and
provenance of a computational-workflow run — into the BAM **openBIS** datastore.

The crate is the one produced by the Snakemake report plugin
[`snakemake-report-plugin-metadata4ing`](https://github.com/izus-fokus/snakemake-report-plugin-metadata4ing),
so any Snakemake workflow that enables that reporter can be uploaded with no workflow-specific code.

> **Status: work in progress.** This is a prototype. Phase 0 (packaging) is in place; the upload
> pipeline (Phases 1–2) is being built. See [`IMPLEMENTATION_PLAN.md`](IMPLEMENTATION_PLAN.md) for
> the design and [`HANDOVER.md`](HANDOVER.md) for the findings behind it.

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

### Options

| Option | Meaning |
|---|---|
| `--space`, `--project` | target openBIS space and project (required) |
| `--url` | openBIS instance (default: playground) |
| `--dry-run` [`--json`] | build and print the plan; never contacts openBIS |
| `--on-missing-file {ask,fail,skip}` | a file declared in the crate is absent from the zip (default `ask`) |
| `--upload-subcrate-zips` | also upload the aggregate's nested subcrate zips (off; doubles storage) |
| `--fail-fast` | stop at the first failing run (default: continue and report) |

## Development

```bash
pip install -e ".[dev]"
pytest                 # offline test suite, runs against tests/test_data/
black . && isort .     # formatting
```

The fixture in `tests/test_data/` is a trimmed copy of the real crate (all metadata kept, the heavy
`mesh.msh` / `solution_field_data.zip` payloads stubbed). Rebuild it from the real 120 MB crate
with `python tests/test_data/build_fixture.py`.
