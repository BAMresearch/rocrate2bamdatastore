# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

`rocrate2openbis` — a Python CLI that uploads the contents of an RO-Crate (the files + provenance
of a computational-workflow run) into the BAM **openBIS** datastore via `pybis`. The input crate
is the one produced by the Snakemake report plugin `snakemake-report-plugin-metadata4ing`, so any
Snakemake workflow that enables that reporter is uploadable with no workflow-specific code.

**Status: prototype under active construction.** Phase 0 (packaging) is done; the upload pipeline
is being built phase by phase. **`IMPLEMENTATION_PLAN.md` is the authoritative design and
`HANDOVER.md` records the findings behind it — read both before writing pipeline code.** The plan's
§11 phasing table is the roadmap; the intent is that each phase/step is implemented on a branch and
reviewed (passing `pytest`, or `--dry-run` output) before the next.

## Commands

```bash
pip install -e ".[dev]"          # editable install + dev tools (needed for pytest — src/ layout)
# or: conda env create -f env.yml && conda activate openbis   # conda env installs the package too

pytest                                        # full offline suite (no openBIS, no network)
pytest tests/test_smoke.py::test_help_exits_zero   # a single test
black . && isort .                            # format (config in pyproject.toml)
black --check . && isort --check-only .       # CI-style check

rocrate2openbis --help
rocrate2openbis --space 7.7_ARADERMA --project P --dry-run tests/test_data/fenics_rocrate.zip

python tests/test_data/build_fixture.py       # rebuild the trimmed fixture from the real crate
```

## Architecture (the big picture)

The one load-bearing decision: **planning is separated from execution.**

- A **pure, network-free planner** (`plan/`) turns a parsed crate into a serialisable `UploadPlan`
  (`plan/spec.py` dataclasses + `UploadPlan.check_integrity()`; `plan/planner.py` builds it;
  `plan/naming.py` mints deterministic openBIS codes; `plan/render.py` prints it).
- An **executor** (`executor.py`) + **backend** (`backend/`) write that plan to openBIS.

Consequences that everything else depends on:
- `--dry-run` is a backend, not scattered `if`s — it builds and prints the plan, never constructs
  `Openbis`, never prompts. The offline test suite asserts on the plan (and its `--json` form).
- **`pybis` is imported only inside `backend/pybis_backend.py`.** Keep it that way so the suite
  runs with no server and no credentials. Tests use `backend/fake_backend.py`.
- Link integrity is an assertable property: `check_integrity()` raises on any dangling
  parent/child or duplicate code. This is what structurally kills the old prototype's bug.

**Two swappable seams** isolate the volatile parts:
- **`mapping.py`** is the *only* module that names openBIS object types and properties. Today:
  files → `ENTRY`, rules → `EXPERIMENTAL_STEP` (`name`, `start_date`, `end_date`, `finished_flag`).
  The real datamodel is decided after the prototype; adopting it is a one-file change here.
- **`backend/`** isolates pybis vs. dry-run vs. tests behind a `Protocol`.

**Data model produced:** one collection per crate run-subfolder (`RUN_1_1`, …) plus a `WORKFLOW`
collection. Every file is **one ENTRY, deduped by SHA-256** — a file identical across runs (the
scripts, the Snakefile) is hoisted to `WORKFLOW` and linked to every step that uses it; a file that
is one step's output and another's input becomes a single ENTRY that links the chain. Parent/child
links are authored **on the step only**. Idempotency rides on deterministic codes + get-or-create,
so re-running resumes.

## Non-obvious facts about the input crate (do not relearn the hard way)

These are verified in `HANDOVER.md §4` and drive the design:
- **No shell command, no checksums, no author** anywhere in the crate. SHA-256 is computed by us
  (it is the dedup key). The shell command is deliberately not stored (the Snakefile is uploaded).
- **Per-step start/end times are inverted** (`endTime` precedes `startTime`) — an upstream bug.
  Store them verbatim; never compute a duration. There is deliberately no `Step.duration`.
- **Snakemake job IDs run backwards.** Order steps by data dependency (input∩output), never by job
  id or by the corrupt timestamps.
- Nested-crate detection is **structural** — never hardcode `"Fenics"` or the run-folder names
  (a test enforces this). Timestamps are written as **Europe/Berlin** local time.
- `ro-crate-metadata.json` / `provenance.*` are read for parsing but **never uploaded**.

## Repo conventions

- Remote is `git.bam.de`; **never push to `main`**. Work on a feature branch (the design docs are
  on `ROCrate2openBIS`; Phase 0 is on `phase0-packaging`). Confirm before pushing.
- `NFDI4IngModelValidationPlatform/` is a **reference-only** clone (gitignored) — do not modify it.
- Test data: the committed fixture `tests/test_data/fenics_rocrate.zip` is a trimmed crate (all
  metadata real, `mesh.msh` / `solution_field_data.zip` stubbed). The real 120 MB crate lives at
  `fenics-aggregate-rocrate/` (gitignored); rebuild the fixture with `build_fixture.py`.
- Python ≥ 3.10, typed throughout (`from __future__ import annotations`, frozen dataclasses,
  `typing.Protocol` for seams). black/isort line length 100.
