# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

`rocrate2openbis` — a Python CLI that uploads the contents of an RO-Crate (the files + provenance
of a computational-workflow run) into the BAM **openBIS** datastore via `pybis`. The input crate
is the one produced by the Snakemake report plugin `snakemake-report-plugin-rocrate` (§14 — it
superseded `snakemake-report-plugin-metadata4ing`), so any
Snakemake workflow that enables that reporter is uploadable with no workflow-specific code.

**Status: prototype — read and write paths working, flat single-collection model.** Done so far:
- **Phase 0** (packaging) — `pyproject.toml`, `src/` layout, entry point, trimmed test fixture.
- **Phase 1** (the read side) — `crate/` (reader + parser), `plan/` (planner + spec/`check_integrity`
  + naming + render), `mapping.py`, `util/` (hashing, preview, Berlin timestamps), and
  `--dry-run` / `--dry-run --json` wired through the CLI.
- **Phase 2** (the write side) — `backend/` (Backend Protocol, in-memory fake, pybis backend),
  `executor.py` (get-or-create/resume, one-sided links, continue-on-error), `mapping.preflight`,
  and the upload CLI. **Verified end-to-end against `playground`** under the (since superseded)
  per-run-collection model (collections, ENTRYs + datasets, EXPERIMENTAL_STEPs, parent/child chain).
  See IMPLEMENTATION_PLAN.md §5a for the openBIS instance-specific facts the live run pinned down
  (upper-case codes, project-level sample identifiers, `$name` step title, BOOLEAN props as real
  bools, the `%Y-%m-%d %H:%M:%S %z` timestamp) — still true, just no longer under a per-run layout.
- **Phase 3** (flat, single-collection model — IMPLEMENTATION_PLAN.md §13) — production crates
  turned out to be single-run, not the 12-run hierarchical aggregate Phases 1–2 were built around.
  `crate/reader.py` no longer detects or unpacks an aggregate; every object the crate produces lands
  in **one** collection, named by the now-required `--collection` flag; object codes are keyed off
  the collection instead of a run key (`plan/naming.py`). **Verified end-to-end against `playground`
  (2026-09-28)** under this new layout — clean, no new instance-specific surprises beyond §5a. Two
  corrections since: the per-step timestamp "bug" warning was removed (it never actually renders in
  openBIS — verified across the full real dataset), and object codes were fixed then unified onto
  **one convention for every object** — `<KIND>_<collection>_<sanitized RO-Crate @id>`, e.g.
  `FILE_TEST_WF_INPUTS_MESH_4_INPUT_YAML` / `STEP_TEST_WF_PROCESSING_STEP_13` — after
  `example/snakemake_wf` (a config-sweep workflow) surfaced collisions (IMPLEMENTATION_PLAN.md
  §13.6). The readable rule name is **not** in a step's code; it lives in its `$name`
  (`GenerateMesh_13`).

All three phases reviewed by the Sonnet lead reviewer; committed on branch
**`phase3-single-collection`** (off `ROCrate2openBIS`, which carries Phases 0–2), pushed to origin.
Full offline `pytest` suite (78 tests), still no `pybis` import.

**Next: Phase 4** — adopt the final openBIS datamodel once it is decided (a one-file change in
`mapping.py`), and file the remaining upstream asks (checksums + the resolved shell command — the
inverted-timestamp report is no longer needed, the new reporter fixed it; IMPLEMENTATION_PLAN.md
§16.2).

**`IMPLEMENTATION_PLAN.md` is the authoritative design and `HANDOVER.md` records the findings behind
it — read both before writing pipeline code.** The plan's §13.5 phasing table (which supersedes the
original §11) is the roadmap; each phase/step is implemented on a branch and reviewed (passing
`pytest`, or `--dry-run` output) before the next.

## Commands

All examples use the prebuilt conda env `openbis`

```bash
conda activate openbis

pytest                                        # full offline suite (no openBIS, no network)
pytest tests/test_smoke.py::test_help_exits_zero   # a single test
black . && isort .                            # format (config in pyproject.toml)
black --check . && isort --check-only .       # CI-style check

rocrate2openbis --help
rocrate2openbis --space 7.7_ARADERMA --project P --collection RUN_1_1 --dry-run tests/test_data/snakemake_wf_rocrate.zip

python tests/test_data/build_fixtures.py      # regenerate fixtures from example/ (needs snakemake-env)
```

## Virtual environment

- **Agents always use `conda activate openbis`** for every Python tool (pre-commit, pytest).
- Do **not** create or use a local environment. 
- Humans install via `conda env create -f env.yml && conda activate openbis` or `pip install -e .`.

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
  parent/child, duplicate code, or **provenance cycle** (§17.10). This is what structurally kills
  the old prototype's bug. The cycle check tracks the DFS's *active path*, not merely nodes seen —
  a diamond (one file consumed by two steps that feed one more) is normal here and must pass.

**Two swappable seams** isolate the volatile parts:
- **`mapping.py`** is the *only* module that names openBIS object types and properties. Today:
  files → `ENTRY`, rules → `EXPERIMENTAL_STEP` (`name`, `start_date`, `end_date`, `finished_flag`).
  The real datamodel is decided after the prototype; adopting it is a one-file change here.
- **`backend/`** isolates pybis vs. dry-run vs. tests behind a `Protocol`.

**Data model produced:** every object the crate produces — files as `ENTRY`, rules as
`EXPERIMENTAL_STEP` — lands in the **one** collection named by the required `--collection` flag. A
file that is one step's output and another's input becomes a single ENTRY that links the chain (e.g.
`mesh.msh`). Parent/child links are authored **on the step only**. Object codes follow one
convention for every object — `<KIND>_<collection>_<sanitized RO-Crate @id>` (`plan/naming.py`,
one shared `object_code` helper) — so two crates uploaded into two different collections in the
same space never collide, and two entities within a crate never do either (`@id` is unique per
crate). Idempotency rides on deterministic codes + get-or-create, so re-running resumes.

## Non-obvious facts about the input crate (do not relearn the hard way)

Originally established in `HANDOVER.md §4` against the **superseded** `metadata4ing` reporter;
re-measured against the current `snakemake-report-plugin-rocrate` on 2026-10-08
(IMPLEMENTATION_PLAN.md §16.2). Only crates from the current reporter are in scope (§16).

- **No shell command, no checksums, no author** anywhere in the crate. SHA-256 is computed by us.
  The shell command is deliberately not stored (the Snakefile is uploaded instead).
- **Snakemake job IDs run backwards** — still true: `GenerateMesh_4` → `RunSimulation_3` →
  `PostProcessing_2` → `Convergence_plot_1`. Order steps by data dependency (input∩output), never
  by job id. This is why `_order_steps` exists.
- **A rule can run many times in one report.** A config sweep invokes the same rule once per
  config, so the *stripped* rule name is not unique — codes use the `CreateAction` `@id` and the
  readable per-invocation name lives in `$name` (§13.6).
- **Steps reference `File` entities directly**, and a `File`'s `@id` *is* its crate-relative path,
  so a reference needs no resolution. The `FormalParameter` indirection of the old reporter is gone
  (§16.1); its `FormalParameter`s are workflow *parameter declarations* and are not referenced by
  actions.
- **Per-step timestamps are ISO-8601 with an offset** (`2026-09-28T10:56:31.406+00:00`).
  `util/timestamps.to_openbis` handles this (and `Z`, and nanosecond fractions): a **naive** value is
  *assumed* Berlin, an **aware** one is *converted* to Berlin **preserving the instant** — never
  reinterpreted as if its wall-clock reading were local, which would be silently two hours wrong for
  the `+00:00` the reporter emits (§17.10). Unparseable or absent → the property is **omitted**, not
  written as `""` (§17.7). Never compute a duration (there is deliberately no `Step.duration`).
  *(The old reporter's inverted `endTime` < `startTime` bug is **fixed upstream** — 0 of 17 steps
  inverted. §12 point 5 is retained as the record of why no warning exists.)*
- The parser source must never hardcode producer- or artifact-specific names — a test enforces it.
- `ro-crate-metadata.json` / `provenance.*` are read for parsing but **never uploaded**.

## Conventions

### General
- Remote is `git.bam.de`; **never push to `main`**. Work on a feature branch (the design docs are
  on `ROCrate2openBIS`; Phase 0 is on `phase0-packaging`, Phase 1 on `phase1-read-side`). Confirm
  before pushing.
- `NFDI4IngModelValidationPlatform/` is a **reference-only** clone (gitignored) — do not modify it.
  `black`/`isort` are configured (`pyproject.toml`) to skip it, so `black . && isort .` is safe;
  it is a nested git repo, so if it ever gets touched, restore it with
  `git -C NFDI4IngModelValidationPlatform checkout -- .`.

### Implementation plans
- Structure into logical phases, each isolated and committed on its own.
- Each phase **requires** review before being declared done and being committed
- Plan **must** include an instruction to:
  - (a) spawn a "Lead reviewer" subagent using Sonnet to manage a comprehensive code review (see section Code review below).
  - (b) commit after **each** phase's review + corrections
- Ask for clarification if anything is ambiguous before producing the plan.
- tests need to be passed for each commit

### Code review (Lead reviewer)
- Sonnet "Lead reviewer" subagent runs `git diff origin/main...HEAD`, categorises changes, spawns Haiku specialist subagents in parallel for relevant domains, then synthesises a unified review.
- Testing + documentation specialists are almost always involved unless the change is trivial.
- Lead reviewer **must** read the specialist roster from **`reviewers.md`**.

### Worktree
- When asked to create one, use `../datastore_onboarding_<featurename>`

### Testing
- Test files live under `tests/` with names matching `test_*.py`. Run `pytest` from the repo root.
- The suite is **fully offline** — no pybis, no server, no credentials. This holds because `pybis`
  is imported only inside `backend/pybis_backend.py` (Phase 2); keep it that way.
- Test data is **generated from the example workflows in this repository**, never downloaded or
  cut from a crate that lives on one machine:
  `snakemake_wf_rocrate.zip` ← `example/snakemake_wf/`, `nextflow_wf_rocrate.zip` ←
  `example/nextflow_wf/`. Regenerate with `python tests/test_data/build_fixtures.py`
  (`--only <name>`, or `--skip-run` to re-cut from output already on disk); prerequisites are in
  each example's `readme.md`. Outputs are dummy files, so no trimming is needed.
  **Keep this property**: when a reporter plugin changes, fixtures are re-cut by running the
  script, which is what made the §14 plugin move cheap to diagnose.
- **The Nextflow fixture is asserted on** by `tests/test_nextflow.py` — since **nf-prov 1.8.0**
  (inputs routed through file params; §17.3) the uploader reads it end-to-end: all 17 real steps
  linked, 0 files missing, where under `nf-prov` ≤ 1.7.0 it was 0 of 59 linked and 9 missing.
  **Verified end-to-end against live openBIS 2026-10-16** (dry-run + real upload). See
  `tests/test_data/README.md`.
- `tests/conftest.py`'s `crate_dir` fixture extracts the fixture zip into a directory, for tests
  that need to mutate a file on disk (e.g. delete one to exercise the missing-file policy).


### Code Style Guidelines

#### Formatting & imports
- Line length **100** (Ruff/Black compatible). 4-space indent. Double quotes. Trailing commas in multi-line literals.
- Ruff/isort `profile = "black"`: stdlib → third-party → local, blank line between groups.
- `from __future__ import annotations` **only when actually needed** (forward refs, mutually recursive types). On 3.13, `X | Y` and `list[int]` work natively.
- Use `import datetime as dt`, `import typing` (shortened aliases). Circular-prone imports under `if typing.TYPE_CHECKING:`.

#### Type annotations
- **Every file does `import typing` at the top** (user requirement).
- Fully annotate public signatures (`-> None` included).
- PEP 604 unions (`X | None`, not `Optional[X]`). Lowercase builtin generics (`list[...]`, not `List[...]`).
- `typing.Self` for self-class returns (3.11+), not `from __future__ import annotations`.
- Prefer `assert isinstance(x, SomeClass)` for narrowing over `typing.cast(...)`.
- Prefer `isinstance(x, int | None)` over `x is not None and isinstance(x, int)`.
- Every `# type: ignore` carries an error code AND a short reason. Bare ignores banned.
- Class attributes typed in `__init__` or as dataclass fields.

#### Naming
- Modules/packages `snake_case`. Classes `PascalCase`. Functions/variables `snake_case`. True constants + Enum members `UPPER_SNAKE_CASE`. Private helpers prefixed `_`.

#### Docstrings
- Google style (`pydocstyle convention = "google"`). Every public module/class/function has one. `Args:` / `Returns:` / `Raises:` where applicable.

#### Error handling
- Module-level `logger = logging.getLogger(__name__)`.
- `assert` is fine for internal invariants. **Never** for user-facing validation — raise typed exceptions.
- No bare `except: pass` — at minimum log and re-raise, or catch a typed exception.


