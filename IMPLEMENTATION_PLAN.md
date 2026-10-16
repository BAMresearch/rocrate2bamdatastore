# Implementation proposal — `rocrate2openbis`

A python module that uploads the contents of an RO-Crate into the BAM openBIS datastore.

Read [`HANDOVER.md`](HANDOVER.md) first — it establishes the facts this design is built on.

**Implementation status (see §13.5).** This document is the authoritative design. **Phases 0–3 are
built** (branch `phase3-single-collection`, off `ROCrate2openBIS` which carries Phases 0–2): the
read side (`crate/`, `plan/`, `mapping.py`, `util/`, `--dry-run`), the write side (`backend/`,
`executor.py`, `mapping.preflight`, the upload CLI), and Phase 3's flat single-collection model
(§13) — `crate/reader.py` no longer detects or unpacks an aggregate, every object lands in one
collection named by the required `--collection` flag, and object codes are keyed off the collection
instead of a run key. The full offline `pytest` suite passes (78 tests). **Verified end-to-end
against `playground`** — Phase 2's write path under the (since superseded) per-run-collection model
(see §5a for the instance facts that live run surfaced), and Phase 3's single-collection model
separately, live-write-confirmed clean with no new instance-specific surprises.

```
rocrate2openbis --space 7.7_ARADERMA --project MY_PROJECT --collection RUN_2026_09_24 path/to/crate.zip
```

The user is prompted for openBIS username and password. Every object the crate produces lands in
the one named collection (§13). **§13 supersedes the aggregate-era parts of §4–§9** below — those
sections describe the pre-Phase-3 design and are kept as a historical record, each marked where it
was superseded. The old Phase 3 (adopt the final datamodel) and the §8a re-run-by-identifier
question are pushed out to Phase 4, unaffected in substance.

---

## 1. Design premise: two moving targets

Two things are *known* to be changing, and the architecture exists mainly to absorb them cheaply:

1. **`snakemake-report-plugin-metadata4ing` is still under development.** It will gain fields we
   currently do without (e.g. checksums). We build against what exists today and fold in
   additions later.
2. **The openBIS datamodel is temporary.** For the prototype the rule objects use the existing
   `EXPERIMENTAL_STEP` type and the files use `ENTRY`. The *final* object types are decided
   **after** the prototype, so nothing here commits to a specific future datamodel.

So: **the volatile pieces are each isolated behind one swappable module.**

| Seam | Absorbs | File |
|---|---|---|
| **Mapping** | the eventual real object types (today: `ENTRY` / `EXPERIMENTAL_STEP`) | `mapping.py` |
| **Backend** | pybis vs. dry-run vs. tests | `backend/*.py` |

The mapping module is the *only* place that names openBIS types and properties, so adopting the
final datamodel later is an edit to that one file.

## 2. Design premise: separate planning from execution

This is the single most important structural decision.

A **pure, network-free planner** turns a crate into a serialisable `UploadPlan`. An **executor**
then writes that plan to openBIS. Nothing else touches the network.

Why it is worth the extra layer:

- **`--dry-run` becomes trivial and trustworthy.** Build the plan, print it, exit. It never
  constructs `Openbis`, never asks for a password, and works with pybis not even installed.
- **Tests need almost no mocking.** They build a plan from the real `fenics_rocrate.zip` and
  assert on the resulting data structure.
- **Link integrity becomes an assertable property.** `plan.check_integrity()` raises if any
  parent/child reference dangles or any object code is duplicated. The bug that broke the
  earlier upload script (HANDOVER §5) becomes *impossible to ship*, rather than merely fixed.

---

## 3. Layout

Built in Phases 0–1 unless marked `[Phase 2]`.

```
pyproject.toml                     # console_script `rocrate2openbis`, black/isort/pytest config
src/rocrate2openbis/
  cli.py                           # argparse (+ getpass in Phase 2). No business logic.
  crate/
    reader.py                      # zip|dir → tempdir; generic nested-crate detection
    jsonld.py                      # tiny @graph helpers (index_by_id, @type/@id dereference)
    model.py                       # frozen dataclasses: Crate, Run, FileEntity, Step, Tool
    parser.py                      # @graph → model; dependency-based step ordering
  mapping.py                       # ← the one module that names ENTRY / EXPERIMENTAL_STEP + properties
  plan/
    spec.py                        # ObjectSpec / CollectionSpec / DatasetSpec / UploadPlan
    planner.py                     # Crate → UploadPlan   (pure; no network)
    naming.py                      # openBIS code sanitisation
    render.py                      # plan → text / JSON  (the --dry-run output)
  backend/                         # [Phase 2]
    base.py                        # [Phase 2] ← Backend Protocol
    pybis_backend.py               # [Phase 2] the only module that imports pybis
    fake_backend.py                # [Phase 2] in-memory, for tests
  executor.py                      # [Phase 2] UploadPlan + Backend → writes; get-or-create; resume
  util/
    hashing.py                     # streaming SHA-256 — the dedup key
    preview.py                     # yaml/json preview, size-capped
    timestamps.py                  # naive crate strings → Europe/Berlin; parse-only for warnings
README.md                          # user-facing guide (install + usage)
tests/
  test_data/                       # the trimmed crate fixture (+ build_fixture.py)
  ...                              # offline tests, run with pytest
```

`crate/model.py` deliberately has **no `Parameter` dataclass** — aggregate config/metric
`PropertyValue`s are Phase 4 (§11). The synthetic `benchmark` step and the `Tool` list cover what
Phase 1 needs.

**Dependencies: `pybis` + `PyYAML`. Nothing else.**

Deliberately **not** using the `rocrate` python library or `rdflib`. The crate metadata is a flat
JSON-LD `@graph`; a small `@id → node` dereference helper is ~40 lines and does exactly what we
need. ro-crate-py's object model assumes a single unzipped crate directory and would fight the
nested-zip layout. `rdflib` only becomes justified if we later want units out of
`provenance.ttl` (Phase 4).

There is **no Snakefile parser and no command-extraction code**: the shell command is not stored
(see §6), so the Snakefile is treated as an ordinary payload file.

### Why a separate `plan/` package

`plan/` is the **pure, network-free planning layer** — the concrete realisation of the §2
plan/execute split. It turns a parsed `Crate` (plus a `Mapping`) into a fully-materialised,
serialisable `UploadPlan` *without touching the network*:

- `plan/spec.py` — the serialisable dataclasses `ObjectSpec`, `CollectionSpec`, `DatasetSpec`,
  `UploadPlan`, describing *what would be created*, plus `UploadPlan.check_integrity()`.
- `plan/planner.py` — `Crate + Mapping → UploadPlan`, holding the SHA-256 dedup registry (§6).
- `plan/naming.py` — deterministic openBIS code sanitisation (`RUN_1_1`, `FILE_1_1_MESH_MSH`, …).
- `plan/render.py` — `UploadPlan → text / JSON` for `--dry-run`.

It is called `plan/` because it produces the **plan of the upload**, decoupled from *writing* it
(that is `executor.py` + `backend/`). This decoupling is what makes `--dry-run` trustworthy, lets
the whole test suite run offline, and turns link-integrity into an assertable property of a data
structure rather than something you discover mid-upload.

---

## 3a. Conventions, tooling & process

**Conventions live in [`CLAUDE.md`](CLAUDE.md), not here** — packaging/tooling, code style, typing,
the test layout and fixture rules, and the phase/review process (each phase built on a branch,
reviewed by the Sonnet lead reviewer per `reviewers.md`, then committed). This document is the
*design*; `CLAUDE.md` is *how we work*. The only tooling facts load-bearing for the design are the
dependency choice (`pybis` + `PyYAML`, nothing else — §3) and that the whole suite runs offline
(§10).

---

## 4. Reading the crate

> **Superseded by §13.** `crate/reader.py` no longer detects or unpacks a nested aggregate — a
> crate is always one run. The subsection below is kept as a historical record of the mechanism
> that used to live here.

### Nested-crate detection — generic, no hardcoding *(removed, §13.1)*

The test artifact happens to have 12 subfolders and files named `Fenics-*.zip`. **None of that may
appear in the code.** Detection is structural:

1. Parse the root `ro-crate-metadata.json`; take the root `Dataset`'s `hasPart`.
2. For each `hasPart` member that resolves to a `.zip` on disk, check whether its `namelist()`
   contains `ro-crate-metadata.json` at depth ≤ 1.
3. **≥ 1 hit → aggregate crate.** Extract each into a temp dir and recurse.
   **0 hits → single-run crate**, handled by exactly the same code path with one run.

`run_key` = the name of the **directory containing** the zip (`1_1`), not the zip's stem
(`Fenics-1_1`) — the directory name is the plugin-neutral wildcard value.

A test asserts the string `"Fenics"` does not occur in the parser source, so this stays honest
(still true post-§13 — see `test_reader_and_parser_source_are_generic`).

### Step ordering — from dependencies, not job ids or timestamps

Per HANDOVER §4.2 and §4.4, **both** the job id and the timestamps are unusable for ordering. So
order is derived from the data:

> step B depends on step A ⟺ `set(B.inputs) ∩ set(A.outputs) ≠ ∅`

which the `FormalParameter`s give us directly. Deterministic tie-break on descending job id.

### The synthetic `benchmark` step

Detected **structurally** — `is_synthetic = not step.inputs and not step.outputs` — never by
matching the string `"benchmark"`. It becomes an `EXPERIMENTAL_STEP` like any other step, but with
**no parent/child links**: links are authored only where the `CreateAction` declares them (parents
from `object`, children from `result`), and the synthetic wrapper declares neither. Its `start_date`
/ `end_date` are still the only non-inverted interval in the crate, so it is kept as a standalone
run-timing anchor rather than being dropped.

### Timestamps are kept verbatim

`Step.start_time` / `end_time` are **`str`**, byte-identical to the crate, never parsed into a
`datetime` in the model. The mapping localizes them to Europe/Berlin when it writes the step's
`start_date` / `end_date` (§5), using them exactly as reported — even when the localized values
come out equal (§5, §12). There is deliberately **no `Step.duration` property** — you cannot
accidentally compute a nonsense number if the API does not offer one.

---

## 5. The openBIS mapping — `ENTRY` + `EXPERIMENTAL_STEP`

`mapping.py` is the single module that names openBIS object types and their properties. Nothing
outside it mentions `ENTRY`, `EXPERIMENTAL_STEP`, `$name` or `$document`. That is what will make
adopting the final datamodel (decided after the prototype) a one-file change.

`mapping.preflight(backend)` verifies the object types and their mandatory properties actually
exist on the instance — **before a single byte is uploaded**, so a datamodel mismatch fails in
two seconds rather than 1.4 GB in.

### `ENTRY` — a file

| Property | Value |
|---|---|
| `$name` | the file's crate-relative path (`_EXTERNAL/parameters_1_1.json`) |
| `$document` | sha256 · size · encodingFormat · produced-by / consumed-by · **preview** (yaml/json only) |
| `$show_in_project_overview` | `false` |

### `EXPERIMENTAL_STEP` — a rule / computation

Property set confirmed against `trying/test_bammasterdata.ipynb` (branch `testing`)
(`name, show_in_project_overview, finished_flag, start_date, end_date, …, notes, …`).

| Property | Value |
|---|---|
| `$name` | the rule name (`create_mesh`) — the built-in title property (**not** a plain `name`; confirmed live, §5a) |
| `start_date` | the `CreateAction`'s `startTime`, localized (§12) |
| `end_date` | the `CreateAction`'s `endTime`, localized (§12) |
| `finished_flag` | `true` |
| `notes` *(optional)* | software/tool list + the RO-Crate action id |

Notes on this choice:

- `start_date` / `end_date` are **TIMESTAMP** in standard ELN-LIMS. The crate strings are naive
  (no timezone); we interpret them as **Europe/Berlin local time** and attach the DST-correct
  offset via `zoneinfo` (so the June runs get `+02:00`), formatted as `%Y-%m-%d %H:%M:%S %z` —
  the one form openBIS keeps the offset for (confirmed live; §12).
- **The real per-step inversion (HANDOVER §4.2, ~1–2 ms) is smaller than openBIS's whole-second
  TIMESTAMP resolution**, verified across all 24 real steps in the full aggregate source: every one
  falls within the same whole second, so `start_date` and `end_date` always render *equal*, never
  visibly `end_date < start_date` (confirmed live, 2026-09-28). There is nothing to warn about at
  the resolution openBIS actually stores — `start_date` / `end_date` are written exactly as
  reported, equal or not, never turned into a bogus computed duration, and no longer specially
  flagged (a `negative_duration` warning + a "!!" note existed through Phase 3; both removed once
  live data showed the "bug" never actually surfaces in openBIS). The upstream timing issue itself
  is still real and still worth reporting to the plugin (§11/§13.5 Phase 4) — only the tool's own
  warning is gone.
- This replaces the earlier `TASK` stand-in and **removes the dummy `responsible_person` /
  `last_check` / `check_interval`** entirely — `EXPERIMENTAL_STEP` has native date fields, so no
  property needs to be faked.

**The shell command is deliberately not stored.** The Snakefile is part of the crate and carries
every rule's command; lifting it out added a large, fragile parser for little gain. Anyone who
needs the command opens the Snakefile ENTRY (§6). This removes the entire command-extraction
subsystem from the design.

The final object types are decided after the prototype; because only this module names types and
properties, adopting them touches nothing else.

### 5a. Instance-specific facts confirmed by the Phase 2 live run

The offline suite (a fake backend) cannot model these; the first `playground` upload surfaced them,
and each is now handled in the code (see the `Phase 2 live fixes` commit). They are the things to
re-check if the target instance or datamodel changes:

- **Codes are upper-cased.** openBIS canonicalises space/project/collection/object codes to upper
  case. The CLI upper-cases `--space` / `--project`; object/collection codes are already upper
  (`naming.py`). A lower-case project otherwise creates the collections but then no sample attaches.
- **Samples are project-level.** This instance stores samples as `/space/project/code`, not
  `/space/code`. The `Backend` protocol threads `project` through every sample-addressing call.
- **`EXPERIMENTAL_STEP` title is `$name`.** The type has no plain `name` property (preflight's
  `$`-stripping normalisation hid this; the literal code matters at write time).
- **BOOLEAN properties need real bools.** `$show_in_project_overview` / `finished_flag` are
  BOOLEAN; the string `"false"` is rejected. `mapping.to_backend_properties` converts them at the
  pybis boundary (the plan stays string-typed and serialisable).
- **TIMESTAMP format** — see §12.

---

## 6. Snakefile & shared-file handling

> **Partially superseded by §13.** There is no more cross-run dedup/hoisting (§13.1: one crate, no
> `WORKFLOW`), but the Snakefile→script linking topology below is unchanged — it now just resolves
> within a single crate's `code_of` map instead of across runs.

Two things the crate forces us to handle well: files that repeat *identically* across runs (the
scripts and the Snakefile), and the Snakefile as the workflow definition.

### Avoiding duplicate uploads — dedup by content *(cross-run hoisting removed, §13.1)*

- **The dedup key is the file's SHA-256.** The planner runs two passes: pass 1 hashes every file
  in every run; pass 2 places each file.
- **A file whose SHA-256 appears in more than one run → one `ENTRY` + one dataset in the
  `WORKFLOW` collection**, linked (parent/child) to every step across all runs that uses it.
- **A file whose SHA-256 is unique to one run → stays in that run's collection.**

Applied uniformly, with no special-casing, this gives exactly what we want. Verified against the
artifact: there is **one** Snakefile and **one** copy of each script by content across all 12
runs (`create_mesh.py`, `run_simulation.py`, `Snakefile` each identical everywhere), while
`mesh.msh`, `solution_*`, and `parameters_<run>.json` genuinely differ per run. So:

- `create_mesh.py`, `run_simulation.py`, `Snakefile` → **one `ENTRY` each in `WORKFLOW`**.
- everything run-specific → a per-run `ENTRY`.
- **no file is uploaded more than once.**

### The Snakefile

- **Uploaded** as one `ENTRY` + `RAW_DATA` dataset. (The crate's own `ro-crate-metadata.json` /
  `provenance.*` files are read for parsing but **not** uploaded — see §7.)
- **Linked** as the **parent of the script `ENTRY`s** (the files with
  `encodingFormat: text/x-python` / `@type` including `SoftwareSourceCode`), which are themselves
  already parents of the rule steps that call them:

  ```
  Snakefile ──▶ create_mesh.py ──▶ [create_mesh] ──▶ mesh.msh ──▶ [run_simulation] ──▶ results
            └─▶ run_simulation.py ──────────────────────────────────▶┘
  ```

  A tidy definitional spine rooted at the Snakefile — unchanged by §13, just no longer spanning a
  `WORKFLOW` collection since everything is already in the one collection.

This parent-of-the-scripts topology is the **chosen** one. Considered and rejected: Snakefile as
parent of each run's synthetic `benchmark` step (12 links instead of 2); and modelling the
Snakefile / `#snakemake` as a `SOFTWARE` object (deferred — needs a software object type, which
this round deliberately avoids committing to).

---

## 7. The data model in openBIS *(layout superseded by §13 — see below)*

```
/SPACE/PROJECT/
  <COLLECTION>  every ENTRY and EXPERIMENTAL_STEP the crate produces — one collection,
                named by the required --collection flag (§13)
```

The `WORKFLOW` + per-run-collection layout this section originally described no longer applies —
there is only one run and one collection now (§13.1).

### Each file becomes exactly one ENTRY, linked to every rule that uses it

- **`mesh.msh`** is `create_mesh`'s output *and* `run_simulation`'s input → **one** ENTRY, child of
  the first step and parent of the second. **The chain links.** *This is the earlier script's bug,
  eliminated by construction.*
- **`_EXTERNAL/parameters_1_1.json`** feeds *both* steps → one ENTRY, parent of both.
- **`create_mesh.py`, `run_simulation.py`, `Snakefile`** each get their own ENTRY, linked by the
  Snakefile spine (§6) — no cross-run hoisting or dedup needed now that there is one run per
  invocation.

Links are authored **on the step only** (`parents` = inputs, `children` = outputs). Never write
both sides — pybis then issues redundant, conflicting relationship updates.

### Datasets

The file itself is attached to its ENTRY as a `RAW_DATA` dataset (`ELN_PREVIEW` only for images,
and only on request — `ELN_PREVIEW` makes an image the object's *thumbnail*, which is wrong for a
result plot).

The crate's metadata/provenance files (`ro-crate-metadata.json`, `provenance.jsonld`,
`provenance.ttl`) are **read for parsing but never uploaded** — they are machine artifacts, not
results.

---

## 8. Idempotency and recovery

Every object gets a **deterministic code** — `<KIND>_<collection>_<sanitized RO-Crate @id>`, e.g.
`FILE_RUN_2026_09_25_MESH_MSH` and `STEP_RUN_2026_09_25_PROCESSING_STEP_2` for a crate uploaded
with `--collection RUN_2026_09_25` (§13.2) — and every write is get-or-create by that code.

- **Re-running the same command is a no-op.** Crash partway through → rerun the identical command
  → objects already written are found and skipped, the rest resume. That is the entire recovery
  story, and it is why deterministic codes matter more than anything else here.
- **Lookup is an exact identifier fetch**, not a `where={'$name': …}` property search. Even with
  that earlier path bug fixed, that fuzzy indexed search stays unreliable immediately after a
  write.
- **Object codes are unique per *space*, not per collection** — so the collection name *must* be in
  the code, or one crate's `mesh.msh` collides with another's uploaded into a different collection
  in the same space (§13.2).
- **Create the object first, attach its dataset second.** A failed upload — the likeliest failure,
  a large result file over the network — then leaves the graph intact, and the rerun retries only
  the upload.
- **Refresh the openBIS session before linking.** A large upload can outlive a session; without
  this you get a mysterious 401 during the final linking pass.
- `--continue-on-error` (default **on**): a failure partway through the collection is recorded
  rather than aborting the whole upload. Exit code 1 if anything failed.
- **Missing files.** A file the crate declares but the zip does not contain cannot be hashed,
  deduped, or attached. The planner records a `MISSING_FILE` warning and still creates the
  object (no dataset, no sha256, so the provenance links survive). Before the executor writes
  anything, the CLI **stops and lets the user decide**: `--on-missing-file ask` (default — prompt
  fail-or-continue), `fail` (abort), or `skip` (continue, uploading everything except the missing
  files). `--dry-run` only reports them.

### 8a. The re-run check is by identifier, not by content

Exactly what get-or-create compares — this is the **limit of the guarantee above**, and it is not
what the SHA-256 is for:

| Check | Where | What it actually asks |
|---|---|---|
| object | `executor.py` `_write_object` → `pybis_backend.object_exists` | does `get_sample("/SPACE/PROJECT/CODE")` succeed? |
| dataset | `executor.py` `_write_object` → `pybis_backend.object_has_dataset` | does the object have **any** dataset of that type? |

**Neither consults the file's SHA-256.** The hash is computed (`plan/planner.py`) and recorded as
a value inside the ENTRY's `$document` (`mapping.py`). It never enters the object code —
`plan/naming.py` mints `FILE_{collection}_{sanitized @id}` — and it is never read back from openBIS
and compared.

**Consequence.** If a file's *content* changes while its path, target collection and rule name stay
the same, the re-run **silently skips it**: openBIS keeps the old bytes and the old `$document`
(carrying the old sha256), and nothing warns. Fix a script, re-execute, upload the new crate into
the same `--collection` — the `mesh.msh` bytes differ but still map to the same
`FILE_<collection>_MESH_MSH` code, so the object and its dataset are found and skipped. The stored
hash stays self-consistent with the stored dataset, so no later contradiction is detectable either;
the object is simply **stale with respect to the crate you handed it**.

Two smaller corollaries of the same "skip if present" rule:

- **Properties are never refreshed** on an existing object — `_write_object` skips `create_object`
  wholesale, so a changed `$name` / `$document` does not propagate.
- **The linking pass is *not* skipped.** `_link_objects` re-issues `set_parents` / `set_children`
  for every existing object on every re-run. The values are identical, so it is harmless, but a
  "no-op" re-run still does that network work.

This is a **limitation of the design as built, not a bug**: the §8 guarantee was always *same
crate → same result*, and it holds. It starts to matter the moment a crate is **regenerated for a
re-executed run**, which is exactly what happens when a workflow is fixed and re-run — so it must
be decided before the tool is handed to other people. Options, cheapest first (**not yet decided —
§12.5**):

1. **Warn on drift.** Compare the plan's sha256 against the one already recorded in the object's
   `$document`; emit a `CONTENT_CHANGED` warning and skip as today. One extra backend read per
   object, nothing re-uploaded. *(Recommended first step — it converts a silent failure into a
   loud one without committing to an update policy.)*
2. **`--update`.** On drift, re-attach the dataset and refresh the properties. Needs a policy for
   the old dataset (openBIS keeps both unless one is deleted).
3. **Content in the code** — e.g. a short hash suffix, making a changed file a *different* object.
   **Rejected:** it destroys the stable identifier that resume depends on, and multiplies objects
   per run.

---

## 9. `--dry-run`

`--dry-run` is a *backend*, not an `if` scattered through the code. The CLI short-circuits before
constructing `Openbis` and before `getpass`.

The block below is captured verbatim from `rocrate2openbis --dry-run` against the committed
single-run fixture (§13.4); against a real, unstubbed crate the sizes are larger and the profile
may differ, but the shape — one collection, everything in it — is exactly this.

```
$ rocrate2openbis --space 7.7_ARADERMA --project P --collection RUN_2026_09_25 --dry-run fenics_rocrate.zip

Crate:   fenics_rocrate.zip (provenance-run-crate-0.5)
Target:  /7.7_ARADERMA/P

COLLECTION /7.7_ARADERMA/P/RUN_2026_09_25    [CREATE]
  ENTRY  FILE_RUN_2026_09_25_CREATE_MESH_PY create_mesh.py                        3.3 kB  +RAW_DATA
  ENTRY  FILE_RUN_2026_09_25_EXTERNAL_PARAMETERS_1_1_JSON _EXTERNAL/parameters_1_1.json          270 B  +RAW_DATA  [preview]
  ENTRY  FILE_RUN_2026_09_25_MESH_MSH     mesh.msh                                67 B  +RAW_DATA
  ENTRY  FILE_RUN_2026_09_25_RUN_SIMULATION_PY run_simulation.py                    11.3 kB  +RAW_DATA
  ENTRY  FILE_RUN_2026_09_25_SNAKEFILE    Snakefile                              945 B  +RAW_DATA
           children → FILE_RUN_2026_09_25_CREATE_MESH_PY, FILE_RUN_2026_09_25_RUN_SIMULATION_PY
  ENTRY  FILE_RUN_2026_09_25_SOLUTION_FIELD_DATA_ZIP solution_field_data.zip                180 B  +RAW_DATA
  ENTRY  FILE_RUN_2026_09_25_SOLUTION_METRICS_JSON solution_metrics.json                  429 B  +RAW_DATA  [preview]
  EXPERIMENTAL_STEP  STEP_RUN_2026_09_25_PROCESSING_STEP_2 create_mesh_2      [job 2]
           parents  ← FILE_RUN_2026_09_25_CREATE_MESH_PY, FILE_RUN_2026_09_25_EXTERNAL_PARAMETERS_1_1_JSON
           children → FILE_RUN_2026_09_25_MESH_MSH
           start_date 2026-06-30 18:59:12 +0200   end_date 2026-06-30 18:59:12 +0200   finished_flag true
  EXPERIMENTAL_STEP  STEP_RUN_2026_09_25_PROCESSING_STEP_1 run_simulation_1   [job 1]
           parents  ← FILE_RUN_2026_09_25_RUN_SIMULATION_PY, FILE_RUN_2026_09_25_EXTERNAL_PARAMETERS_1_1_JSON, FILE_RUN_2026_09_25_MESH_MSH
           children → FILE_RUN_2026_09_25_SOLUTION_FIELD_DATA_ZIP, FILE_RUN_2026_09_25_SOLUTION_METRICS_JSON
           start_date 2026-06-30 18:59:14 +0200   end_date 2026-06-30 18:59:14 +0200   finished_flag true
  EXPERIMENTAL_STEP  STEP_RUN_2026_09_25_PROCESSING_STEP_BENCHMARK benchmark          [synthetic wrapper]
           start_date 2026-06-30 18:59:12 +0200   end_date 2026-06-30 18:59:14 +0200   finished_flag true

SUMMARY   1 collections · 10 objects (7 ENTRY, 3 EXPERIMENTAL_STEP) · 7 datasets · ~16.5 kB
WARNINGS  0 missing file(s)
```

Two things in that output are deliberate, not typos: `create_mesh_2`'s `start_date` and `end_date`
are **equal** (§12 point 5), and the step **codes** carry the crate's `@id`
(`…PROCESSING_STEP_2`) while the readable rule name sits in the column beside it — that is the
object's `$name` (§13.2, §13.6).

`--dry-run --json` emits the machine-readable `UploadPlan`. **The tests assert on that JSON.**

---

## 10. Testing

Run with **`pytest`** from the repo root. All tests are offline, against the trimmed crate fixture
in `tests/test_data/` (fixture rules in `CLAUDE.md` → Testing). `pybis` is imported only inside
`backend/pybis_backend.py`, so the suite runs with no server and no credentials.

The fixture and the two rows below marked *(§13)* changed with the flat single-collection model;
the rest of the table predates it but still holds.

The tests that earn their keep:

| Test | Guards against |
|---|---|
| `mesh.msh` yields **one** object, appearing as `create_mesh`'s child *and* `run_simulation`'s parent | **the exact bug that killed the earlier script** |
| every parent/child key resolves in the registry | dangling links become unshippable |
| `create_mesh` (job **2**) sorts *before* `run_simulation` (job **1**) | the reversed-job-id trap |
| the Snakefile ENTRY is a parent of both script ENTRYs | the linking topology |
| the model `Step` keeps `startTime` / `endTime` verbatim and has no `duration`; the mapping localizes them to Europe/Berlin (`+02:00` for the June runs) on `start_date` / `end_date`, used as reported even when equal | timestamp handling, timezone, and silent bogus durations |
| the parser source contains no `"Fenics"` / hardcoded folder names | genericity, mechanically enforced |
| two ids that sanitize to the same code (not merely the same basename, §13.6) make the planner raise (not silently overwrite) | file-code collisions become unshippable |
| a crate declaring a file absent from the zip emits a `MISSING_FILE` warning; the object is still created (no dataset, links intact) | the planner side of the missing-file policy |
| *(§13)* every object's `collection` equals the sanitised `--collection` value | the single-collection model actually lands everything in one place |
| *(§13.6)* files that share a basename but live in different directories, and rules invoked more than once in one report, mint distinct codes | the config-sweep collision found via `example/snakemake_wf` |
| *[Phase 2]* running the plan twice against the fake backend creates 0 objects the second time | idempotency (needs the executor + fake backend) |
| *[Phase 2]* `--on-missing-file fail` aborts, `skip` continues without that dataset | the executor-side missing-file policy |
| *[open — §8a]* re-running with **changed file content** under the same code is detected, not silently skipped | the stale-object failure mode. **No test covers this today**, because the behaviour it would pin down is undecided (§12.5) |

Phase 1 implemented every non-`[Phase 2]` row above; Phase 3 (§13) dropped the aggregate-specific
rows (cross-run SHA-256 hoisting into `WORKFLOW`, the second non-aggregate fixture) since there is
only one crate shape now. Current count: 71 tests (`pytest -q`).

A live snakemake → RO-Crate → openBIS integration test is out of scope for this offline suite and
deferred until the prototype works on the fixture (§11).

---

## 11. Phasing

| Phase | Content | Needs credentials? |
|---|---|---|
| **0** | packaging: `pyproject.toml` (with black/isort/pytest config), `src/` layout, entry point, `--help`, the user-facing `README.md`, and the trimmed `tests/test_data/` fixture | no |
| **1** | **the read side**: reader, parser, hashing, preview, mapping (`ENTRY` + `EXPERIMENTAL_STEP`), planner, `--dry-run` (+`--json`), full offline test suite | **no** |
| **2** | **the write side**: pybis backend, executor, get-or-create, dataset attach, preflight, resume. First live upload to `playground` under a throwaway project | yes |
| **3** | **finalise the datamodel** once the real object types are decided — adopt them in the single `mapping.py`; file the upstream bug reports (inverted per-step timestamps — *since fixed upstream, §16.2*; ask the plugin to add checksums and the resolved shell command to the crate) | — |
| **4** | *optional*: `provenance.jsonld` via rdflib → units, and as a cross-check on the step ordering; aggregate config/metric `PropertyValue`s → parameter objects | — |

**Phase 1 carries most of the difficulty and needs no openBIS access at all.** It is reviewable
end-to-end — you can see the exact objects, links and datasets the tool *would* create — before a
single byte is written to the datastore. Ship and review it before starting Phase 2.

Each phase (and, within a phase, each self-contained step) is implemented by a **dedicated
subagent** with a scoped task, and reviewed — passing `pytest`, or the `--dry-run` output —
before the next step starts.

### End-to-end integration test (deferred)

The basis for all prototype work is the **RO-Crate** produced by
`snakemake-report-plugin-metadata4ing` — the trimmed crate in `tests/test_data/`, not a live
workflow, and not the earlier approach of uploading straight from snakemake's private metadata.

Once the prototype uploads the test RO-Crate correctly, add a small **snakemake test workflow**
that (1) runs, (2) exports its own RO-Crate via the plugin, and (3) is uploaded to openBIS by
`rocrate2openbis` — a full run → crate → datastore **integration test**. It is deliberately out of
scope until the prototype is proven on the fixture.

---

## 12. Settled decisions

The earlier open questions are now decided:

1. **Timestamps → Europe/Berlin.** The crate's naive `startTime` / `endTime` are interpreted as
   Berlin local time, DST-correct offset attached via `zoneinfo` (June runs → `+02:00`), and
   written to `EXPERIMENTAL_STEP.start_date` / `end_date`. **Format confirmed live (Phase 2):**
   openBIS/pybis only keep the offset for `"%Y-%m-%d %H:%M:%S %z"` (e.g. `2026-06-30 18:59:12 +0200`)
   — any other form (ISO offset with a colon, or sub-second precision) makes pybis silently drop the
   timezone. `util/timestamps.to_openbis` emits exactly that; microseconds are dropped (openBIS
   `TIMESTAMP` has none) — the model keeps the verbatim string, but nothing reads it back to compare
   (see point 5).
2. **Snakefile linking → parent of the script ENTRYs** (§6).
3. **Missing files → warn and stop.** The user decides whether to fail or continue without the
   missing file's upload (`--on-missing-file ask|fail|skip`, default `ask`; §8).
4. **Crate metadata/provenance files → never uploaded.** `ro-crate-metadata.json`,
   `provenance.jsonld`, `provenance.ttl` (aggregate and per-run) are read for parsing only (§7).
5. **No more negative-duration warning.** HANDOVER §4.2's inverted-timestamp finding is real (~1–2 ms,
   confirmed across all 24 real steps in the full aggregate source, 2026-09-28) but is **always
   smaller than openBIS's whole-second TIMESTAMP resolution** — every real step's localized
   `start_date`/`end_date` land in the same second, so the "bug" never actually renders as
   `end_date < start_date` in openBIS; it renders as equal. The tool used to detect and flag this
   (`NEGATIVE_DURATION` warning + a "!!" note) through Phase 3; both are removed — `start_date` /
   `end_date` are now written exactly as reported, equal or not, with no special-casing. The
   underlying plugin timing issue is still worth reporting upstream (§13.5 Phase 4); this only
   changes what the tool itself surfaces.

The Phase 2 live run against `playground` confirmed the whole write path (see §5a for the
instance-specific facts it surfaced). The questions that shaped Phases 0–2 are all decided; one
question **re-opened** on inspecting the as-built executor:

### 12.5 Open — content-change detection on re-run

**The re-run check is by identifier only; a file whose content changed under an unchanged code is
silently skipped (§8a).** Fine while a crate is uploaded once; wrong as soon as a workflow is fixed
and re-executed, which is the normal case for the people who will use this.

Not a blocker for the prototype, but it **must be decided before other groups use the tool**, since
the failure is silent and leaves the datastore confidently holding stale bytes. The three options
are in §8a; option 1 (warn on drift) is the recommended first step and is a small, self-contained
change to `executor.py` + the `Backend` protocol. Until it is decided, treat *"re-uploading a
regenerated crate updates nothing"* as known behaviour and re-run into a fresh project.

---

## 13. Phase 3 (revised) — flat, single-collection model

**Feedback from presenting the prototype (2026-09-23): the hierarchical/aggregate crate (12
subfolders, one zip per run) is *not* the shape the group's crates usually have.** The normal case
is a single, flat RO-Crate — exactly the "single-run" code path Phase 1 already added as a second
code path (§4, `crate/reader.py`'s `subcrate_ids` branch with zero hits), not the 12-run aggregate
the design and the fixture were built around. This section supersedes the aggregate-era parts of
§4–§9 and **replaces** the old Phase 3 ("adopt the final datamodel"), which becomes **Phase 4**;
the old optional Phase 4 (units, parameter objects) becomes **Phase 5**.

**Decisions locked in for this phase** (confirmed with the tool's owner, 2026-09-23):

1. **Drop aggregate/nested-crate support entirely.** The tool targets single-run crates only. No
   more nested-zip detection, no `is_aggregate`, no per-run collection split.
2. **Everything lands in one collection.** Not `WORKFLOW` + one collection per run — a single
   collection holding every `ENTRY` and `EXPERIMENTAL_STEP` the crate produces.
3. **The collection code is a new required CLI flag**, e.g. `--collection CODE`. No default — the
   user names it explicitly, the same way `--space`/`--project` already work.

### 13.1 What goes away

- **`crate/reader.py`**: the whole aggregate branch — `_zip_contains_crate`, `_extract_subcrates`,
  `_run_key_for`, the `subcrate_ids` detection in `open_crate`, `RawCrate.is_aggregate`. A crate is
  always exactly one run; `open_crate` parses the root `ro-crate-metadata.json` directly.
- **`plan/naming.py`**: `WORKFLOW_COLLECTION`, `SHARED_KEY`, and `collection_code(run_key)` as a
  function of the *run* — there is no longer a set of runs to derive a collection per.
- **`plan/planner.py`**: the cross-run SHA-256 hoisting in `_dedup_files` (`shared` / `owner_run`
  / `WORKFLOW_COLLECTION` placement) and the multi-collection layout in `_assemble` — collapses to
  one `CollectionSpec`. The in-crate content dedup that makes `mesh.msh` a single ENTRY that is
  both `create_mesh`'s child and `run_simulation`'s parent is **not** cross-run hoisting and is
  **kept** — it falls out of files already being addressed by one `file.id` per crate.
- **`cli.py`**: `--upload-subcrate-zips` (nothing to opt into once there are no subcrate zips).
- **Run-key-in-object-code namespacing** (§8: *"the run key must be in the code, or run `2_1`'s
  `mesh.msh` collides with run `1_1`'s"*). Object codes are still unique **per space, not per
  collection** (unchanged fact), so this constraint doesn't disappear — it moves. See §13.2.
- **`plan/spec.py` / `plan/render.py`**: `UploadPlan.is_aggregate`, `n_runs` — always `False` / `1`,
  so drop them; the `--dry-run` text/JSON output shows one collection, not a `WORKFLOW` + N runs
  layout.
- **Test fixtures**: the 12-run aggregate `tests/test_data/fenics_rocrate.zip` and the
  `aggregate_plan` fixture in `conftest.py`. **Already actioned** (this session, ahead of the code
  change) — see §13.4.

### 13.2 What replaces it — naming keyed by collection, not run

The reason run keys lived inside object codes was namespacing: codes are unique per space, and two
runs' identically-named files would otherwise collide. **The same hazard exists across
invocations**: run the tool twice against two different crates into two different collections in
the same space, and both might contain a `Snakefile` or `mesh.msh`. The fix is the same shape as
before, with the collection code standing in for the run key:

**One convention for every object** (§13.6): `<KIND>_<collection>_<sanitized RO-Crate @id>`.

- `file_code(collection, crate_id)` → `FILE_<collection>_<sanitized @id>`. A `File`'s `@id` is its
  crate-relative path, so `inputs/mesh_4/input.yaml` → `FILE_TEST_WF_INPUTS_MESH_4_INPUT_YAML`.
- `step_code(collection, crate_id)` → `STEP_<collection>_<sanitized @id>`. A `CreateAction`'s `@id`
  is the plugin's per-job identifier, so `#processing_step_13` → `STEP_TEST_WF_PROCESSING_STEP_13`.
- Both delegate to one `object_code(kind_prefix, collection, crate_id)`, so the convention cannot
  drift apart again.
- the collection code itself is the sanitised `--collection` value (same `naming.sanitize`), not a
  `RUN_`-prefixed derivative of anything in the crate.

**Why the `@id`.** JSON-LD guarantees it is unique within a crate, so two distinct entities can
never mint the same code, and the same entity always mints the same one — exactly the property
get-or-create/resume needs (§8). Using it for both kinds means there is a single rule to remember
rather than a per-kind special case.

`plan/planner.build_plan` gains a required `collection: str` parameter (alongside the existing
`space`, `project`, `crate_name`) and threads it through in place of every `run.key` lookup it does
today.

### 13.3 Expected shape of the simplification

Worth flagging even though the code isn't touched yet: because a crate is now always one run in one
collection, several structures that existed to hold *multiple* runs apart are likely to collapse
during implementation — e.g. `crate/model.Crate` holding `runs: list[Run]` may fold into a single
`Crate` with the run's fields (files/steps/tools/main_entity) directly on it, since "the crate" and
"the one run it contains" are now the same thing. This is an implementation-time call for whoever
builds Phase 3, not pre-decided here — the plan only commits to the *external* shape (one
collection, one required CLI flag, codes keyed by collection).

### 13.4 Test-data step — done

- `tests/test_data/build_fixture.py` rewritten to extract **one** per-run subcrate (default run key
  `1_1`) out of the real aggregate source and trim it — same stubbing of `mesh.msh` /
  `solution_field_data.zip` as before, just no longer nested inside an outer aggregate zip.
- `tests/test_data/fenics_rocrate.zip` regenerated as that single flat crate (`ro-crate-metadata.json`
  at the zip root, not inside a subfolder) — parsed by `crate/reader.py`'s single code path.
- The old 12-run aggregate fixture is dropped; nothing in the repo depends on it.

### 13.5 Phasing (supersedes §11) — Phase 3 done, live-confirmed

| Phase | Content | Needs credentials? |
|---|---|---|
| 0–2 | *(unchanged, done — see top of file)* | — |
| **3** | **done.** flat, single-collection model: `crate/reader.py` drops aggregate detection; `plan/naming.py` / `plan/planner.py` key codes off `--collection` instead of run key; `cli.py` gains required `--collection`, drops `--upload-subcrate-zips`; `plan/spec.py` / `render.py` drop `is_aggregate`/`n_runs`/`shared_run_count`. Reviewed by the Sonnet Lead reviewer (2026-09-25); no code findings, doc-staleness findings corrected in this same pass. **Live-write-confirmed against `playground` (2026-09-28)** — clean under the Fenics fixture. Timestamp "bug" warning removed (2026-09-28, verified across the full real dataset — never actually renders in openBIS, see §12 point 5). File and step codes corrected and then unified onto one convention — `<KIND>_<collection>_<sanitized RO-Crate @id>` — after `example/snakemake_wf` surfaced collisions (2026-09-29, §13.6). 78 tests pass, `README.md` updated to match. | done |
| **4** | *(was Phase 3)* finalise the datamodel once the real object types are decided — adopt them in `mapping.py`; file the upstream bug reports | — |
| **5** | *(was Phase 4, optional)* `provenance.jsonld` via rdflib → units; aggregate config/metric `PropertyValue`s → parameter objects — **note**: "aggregate" here was always about the *benchmark sweep's* config/metric properties, not the crate-nesting this section removes; revisit whether it still applies once Phase 3 lands | — |
| **6** | **tool-agnosticism, starting with Nextflow (§17)** — make §1's premise true or scope it down honestly. Measured 2026-09-29/10-06: a Nextflow crate produces a plan but a *wrong* one, silently (0 of 59 steps linked). Two of its steps (a cycle check in `check_integrity`, wider timestamp parsing) close holes in guarantees this document already makes and are needed by the current Snakemake reporter too (§14.2), so they are worth doing regardless. §15 evaluates expressing the parsing as SPARQL instead. **Not blocked** — unlike 4 and 5, actionable now; touches only `crate/` + `plan/` | no |

### 13.6 Correction — one convention for both kinds, keyed off the RO-Crate `@id`

Found by building `example/snakemake_wf/` (a parameter-sweep workflow — the same rule invoked once
per config in **one** report) and running the full chain against it after Phase 3 shipped. Two
collisions, then a consistency pass:

- **Files.** §13.2's `file_code(collection, basename)` used only the leaf filename. A sweep
  workflow commonly reuses a generic filename per config directory (`inputs/mesh_4/input.yaml`,
  `inputs/mesh_5/input.yaml`, …) — `check_integrity` correctly refused to silently merge them, but
  that meant *no* sweep-shaped crate could be uploaded at all. Fixed: sanitize the file's `@id`
  (its full crate-relative path), not the basename. `crate/model.FileEntity.basename` (now unused)
  removed.
- **Steps.** Same problem one level up: `step_code(collection, rule_name)` keyed off the
  *stripped* rule name (`GenerateMesh`), so five invocations of the same rule collided too.
  **`job_id` was considered and rejected first** — HANDOVER.md §4.4 documents job ids as
  scheduling-order artifacts ("run backwards"), which sounded unsafe to bake into a code the
  resume/get-or-create guarantee (§8) depends on. Checked empirically instead (2026-09-29):
  regenerated the same report twice, independently (clearing the plugin's intermediate output
  between runs), from the same completed `.snakemake` execution state, and compared every
  `CreateAction` `@id` and job-numbered name — identical both times. So the per-job identifier *is*
  stable for this purpose (regenerating a report from unchanged execution state), even though job id
  is unsafe for *ordering* (§4 — that finding is unaffected).
  **Not yet verified**: whether job ids stay stable when a workflow is *partially* re-executed
  (e.g. only one config's branch re-run after a bugfix) rather than fully regenerated from a stable
  completed state — narrower and more speculative than the case checked above, left open.
- **Then unified.** The first two fixes landed with *different* keys per kind — files on the `@id`,
  steps on `CreateAction.name` (`GenerateMesh_13`). Both worked, but the convention read as two
  special cases. Since a `File`'s `@id` already *is* its path, switching steps to their `@id` too
  makes one rule cover everything: `<KIND>_<collection>_<sanitized @id>`, minted through a single
  shared `naming.object_code`. Step codes therefore became
  `STEP_TEST_WF_PROCESSING_STEP_13` rather than `STEP_TEST_WF_GENERATEMESH_13`.
  **Tradeoff, accepted deliberately:** the code no longer names the rule, so
  `STEP_TEST_WF_PROCESSING_STEP_13` is opaque on its own. The readable, per-invocation name lives in
  the object's **`$name`** property (`GenerateMesh_13`) — which is the openBIS display title, so the
  UI still distinguishes the five `GenerateMesh` invocations. Codes stay identifiers; names stay
  human-facing.
- **`encodingFormat`** was checked at the same time (a user question, not a bug) — already flows
  correctly: `crate/parser.py` → `FileEntity.encoding_format` → `mapping.entry_properties` →
  `$document`, confirmed against `example/snakemake_wf`'s crate. Nothing changed. Noted for Phase 4:
  worth asking for a real structured property on the eventual object type instead of embedding it
  in the `$document` text blob (in the spirit of HANDOVER.md §6's list of drafting concerns).

**Phase 3 process, per `CLAUDE.md`:**

(a) Implement on its own branch.
(b) Before declaring it done, **spawn a "Lead reviewer" subagent using Sonnet** to run a
    comprehensive review per `reviewers.md` (`git diff origin/main...HEAD`, categorise changes,
    parallel Haiku specialists, synthesised review) — testing and documentation specialists are
    in scope given the fixture/test/README churn.
(c) Apply the review's corrections.
(d) **`pytest` must pass** before the commit.
(e) Commit only after (b)–(d).

---

## 14. The Snakemake reporter plugin moved and was rewritten (2026-10-08)

`snakemake-report-plugin-metadata4ing` (izus-fokus) is superseded by
**[`snakemake/snakemake-report-plugin-rocrate`](https://github.com/snakemake/snakemake-report-plugin-rocrate)**,
version **0.1.0**. §1 premised that the plugin was "still under active development" and that the
design must absorb its changes without a rewrite — this is the first real test of that claim, and
it mostly holds.

### 14.1 What changed in the crate

The reporter emits the same profile (**`provenance-run-crate-0.5`**) and now **validates its own
output** before writing. But the reference shape changed again — a **third** distinct shape across
only two producers:

| | metadata4ing **v1.2.6** | metadata4ing **2.0.4** | rocrate **0.1.0** |
|---|---|---|---|
| `CreateAction.object`/`result` → | `FormalParameter` → `workExample` | `FormalParameter` → `name` only | **a `File` entity directly** |
| `FormalParameter` role | per-action reference | per-action reference | workflow parameter *declarations* (`name` is a slot like `"experiment"`, **not a path**) |
| timestamps | naive `…ffffff` | naive | **ISO-8601 with offset** |

The new shape is **structurally better for us**: one less indirection, file `@id`s are
crate-relative, and `0` files are reported missing. Note the old `name`-fallback would now resolve
to a *slot name* — the exact silent-breakage risk flagged when the 1.2.6 → 2.0.4 difference was
found. It does not bite only because the plugin stopped routing actions through `FormalParameter`
at all.

### 14.2 Measured: does it still work?

Both plugins run over `example/snakemake_wf`, same workflow, same data:

| | metadata4ing 2.0.4 | rocrate 0.1.0 |
|---|---|---|
| objects / steps | 53 / 17 | 54 / 17 |
| edges | 76 | 86 |
| files reported `MISSING` | 0 | 0 |
| provenance chain | links | **links** |
| `start_date` in openBIS format | **17 / 17** | **0 / 17** |
| run-wrapper step | `benchmark` — no links | `workflow run` — 9 parents, 1 child |

Confirmed independently against the plugin's own example crate (`workflow-run.zip`): 0 missing,
full chain, same two defects.

**Verdict: it works, with two adaptations needed** — neither new, both already on the Phase 6 list.
One is now done:

1. **Timestamps — ✅ fixed 2026-10-08 (§17.10).** The old parser accepted only the naive form, so
   the ISO-8601 string passed through raw and openBIS would have rejected it: **0 of 17** steps got
   a valid `start_date`. Now **17 of 17** do. The nuance that made this a real fix and not a format
   tweak: these values **already carry a timezone** (`+00:00`), so the instant must be *converted*
   into Berlin, **not** reinterpreted as if the wall-clock reading were already local — §12 point
   1's naive-means-Berlin assumption does not apply to them, and applying it anyway would have been
   silently two hours wrong.
2. **The run wrapper (decision needed).** `workflow run` declares the run's overall inputs and
   outputs, so unlike `benchmark` it escapes `is_synthetic = not inputs and not outputs` and
   uploads with links duplicating the real steps (86 edges vs 76). The same question arises for
   Nextflow's top-level action, so it should be decided once for both.

### 14.3 CLI changes

`--reporter metadata4ing` → `--reporter rocrate`; every `--report-metadata4ing-*` flag → the
`--report-rocrate-*` prefix. Two behaviours will stop a run that the old plugin allowed, both
documented in `example/snakemake_wf/readme.md`:

- **`--report-rocrate-main-tool` is required** when a rule's environment declares several tools.
- **`--report-rocrate-filename` must be a bare name**, not a path.

### 14.4 Fixture strategy — every fixture is generated from `example/` *(done)*

**Decided and implemented (2026-10-08): test data comes from the example workflows in this
repository, never from a downloaded or machine-local crate.** When a plugin changes, fixtures are
re-cut by running a script. `tests/test_data/build_fixtures.py` does that — it runs the example
workflow, runs the reporter, and copies the crate into `tests/test_data/`. No trimming step: the
workflow's outputs are dummy files, so the whole crate is ~31 kB.

The suite's primary fixture is now `snakemake_wf_rocrate.zip`, generated from
`example/snakemake_wf/`. Two fixtures were dropped:

- **`fenics_rocrate.zip`** — the old `build_fixture.py` cut it from a 120 MB crate that exists only
  on the original machine, so nobody else could regenerate it. It was the only coverage of the
  oldest reference shape (`FormalParameter` → `workExample`, §14.1); **§16 makes that a non-issue**
  by putting the superseded reporter out of scope entirely. Recoverable from git history.
- **`snakemake_rocrate_plugin_upstream.zip`** — the plugin repository's own example, downloaded.
  It served its purpose once (§14.2 confirmed the same two defects independently of our workflow)
  and is not worth keeping a downloaded blob for.

Switching the primary fixture surfaced the §14.2 timestamp defect *inside the suite*, which is
where it belongs: `tests/test_planner.py::test_step_timestamps_reach_openbis_format` was an
`xfail(strict=True)` referencing §14.2. **It is now fixed (§17.10), and the strict xfail earned its
keep** — it turned into an unexpected *pass* the moment the parser was widened, which is what
prompted flipping it to an ordinary assertion instead of leaving a stale marker behind. The Berlin-localisation contract itself is unaffected — it is covered
at unit level in `tests/test_util.py`, so dropping the old crate lost an integration path, not a
guarantee.

### 14.5 Relation to the Nextflow work

The Nextflow investigation on branch `nextflow-crate-compat` reaches the same conclusion from the
other direction and designs the fix: a **producer/dialect seam** (`crate/dialects/`) selected by
*observed shape* rather than tool name or profile version. This plugin move is strong evidence for
that design — **three shapes from two producers, all declaring the same profile where they declare
one at all**, so neither the tool name nor `conformsTo` can be trusted as a discriminator. The new
`rocrate` plugin's direct-`File` shape is the *same shape family* as Nextflow's, so one dialect
should cover both, and the timestamp and run-wrapper fixes are shared rather than per-producer.

**That branch should land first** — this plugin needs its shared fixes, not a parallel set.

---

## 15. Evaluated: SPARQL-based parsing (2026-10-08)

Proposed by the supervisor: parse via a **SPARQL query** rather than hand-written `@graph`
traversal, so crates from different producers are read the same way. Evaluated empirically against
**all five shapes** now in hand.

**Verdict: it works, and it is the right direction for the reference-resolution problem — but it
replaces only part of §17.4's dialect seam, and it is not free.** §3's "deliberately not using
rdflib" needs revisiting, not just overruling.

### 15.1 The evidence

One query (`SELECT ?action ?role ?file`, four `UNION` branches — `workExample`, name-join,
direct-`File`, and the Nextflow `publish` bridge) was run over every available crate:

| Shape | Crate | actions linked | edges |
|---|---|---|---|
| A — metadata4ing v1.2.6 (`workExample`) | `fenics_rocrate.zip` | 2 | 8 |
| B — metadata4ing 2.0.4 (`name` only) | `example/snakemake_wf` | 16 | 72 |
| C — rocrate 0.1.0 (direct `File`) | `snakemake_rocrate_plugin.zip` | 17 | 82 |
| C — same, upstream's own example | `…_upstream.zip` | 4 | 15 |
| D — Nextflow `nf-prov` (+`publish`) | `example/nextflow_wf` | 17 | 139 |

**Cross-checked against the current parser, and the results are identical** where both produce
output: 17/17, 16/16 and 2/2 actions with byte-identical input/output sets. The Nextflow row
reproduces the hand-written §17.3 prototype **exactly** (17 steps, 139 edges). So SPARQL is not
merely plausible here — it is *verified equivalent* on the shapes we have, including the one the
current parser cannot do.

### 15.2 What it costs

- **A new dependency, `rdflib`** — reversing a §3 decision. It is already present in
  `snakemake-env` (pulled in by the reporter plugin's own `rocrate` dependency), so it is not exotic
  in this ecosystem.
- **The `@context` must be vendored into the repo — non-negotiable.** The crates reference it by
  remote URL, rdflib fetches it on **every** parse (~2 s, no caching), and with the network blocked
  parsing **fails outright**. That breaks `CLAUDE.md`'s "fully offline suite" rule and would make
  the uploader need internet just to *read* a self-contained archive. Vendoring the two context
  files (164 kB + 1.2 kB) fixes it: verified offline parse, and cost drops to **0.04 s parse +
  0.07 s query** for the largest crate (vs 0.008 s for the current parser — ~10× slower, absolutely
  irrelevant).
- **Two sharp edges found the hard way**, both silent:
  - the base IRI **must** use a plain `http(s)` scheme. `base="arcp://crate/"` — the natural choice
    for crate-internal IRIs — yields **19 triples instead of 649**, with no error.
  - relative `@id`s otherwise resolve against the **current working directory**, so the RDF subject
    IRIs depend on where the tool was invoked. A fixed base must be pinned explicitly.
- **It is several queries, not one.** A link query returns nothing for the synthetic `benchmark`
  step (it has no links by definition), yet that step is still uploaded as an object. So: one query
  for actions-and-their-metadata, one for links, one for files — which is arguably clearer than one
  query doing everything.

### 15.3 What SPARQL does *not* solve

This is the part that matters for §17.4's design. SPARQL subsumes the dialect's
`resolve_reference` — cleanly, and better than four hand-written branches. It does **not** touch:

| Still needed | Why SPARQL cannot help |
|---|---|
| `file://` → archive path (§17.3) | a filesystem question, not a graph one. **Resolved on the producer side** as of nf-prov 1.8.0 (§17.3): inputs routed through file params are copied into the crate with relative `@id`s, so no `file://` reaches the uploader. Longest-suffix resolution is now only *potentially* needed for `#task/<hash>` → `work/` intermediates |
| **which actions are plumbing** | my query needed `FILTER NOT EXISTS { ?action sdo:name "publish" }` — a *name-based, tool-specific* heuristic, exactly what the dialect seam existed to contain |
| timestamp format conversion | lexical, outside the query |
| the run-wrapper decision (§17.7) | a policy choice |

On plumbing detection there is better news: `publish` actions **are** structurally identifiable —
1→1 with an identical file name on both sides, matching **42/42** with **0 false positives** among
the 17 real actions. So the name heuristic can be replaced by a structural rule, keeping the query
tool-agnostic. That is inference from one crate and should be confirmed against another `nf-prov`
crate before being relied on.

### 15.4 Consequent change to the §17.4 plan

The dialect seam does not disappear — it **shrinks and changes shape**:

| §17.4 proposed | With SPARQL |
|---|---|
| `resolve_reference()` per dialect | **one shared SPARQL query** with `UNION` branches; no per-producer code |
| `prepare()` building alias tables | folded into the query (the `publish` bridge is a `UNION` branch) |
| `matches()` shape detection | **largely unnecessary** — a query matching all shapes needs no discriminator. Keep only if a producer needs genuinely different *semantics*, not merely a different *structure* |
| `classify()` COMPUTATION/PLUMBING/RUN_WRAPPER | **still needed**, as a structural predicate (see §15.3) |

Net effect: fewer moving parts than §17.4, and a third workflow tool whose shape is already covered
by a `UNION` branch needs **no code at all** — the original goal. The remaining producer-specific
logic is one `classify()` predicate plus the shared path-resolution and timestamp fixes.

**Not yet decided:** whether to adopt this. It is a real architectural change (new dependency,
vendored context, `crate/parser.py` rewritten around queries) landing on top of two unmerged
branches. Recommended sequencing: land `nextflow-crate-compat` first (its shared fixes are needed
either way and are independent of how parsing is expressed), then do this as its own phase with the
§15.1 equivalence checks as the regression net — they already pin the expected output for all five
shapes.

### 15.5 Note — the example workflows are test data

`example/snakemake_wf/` and `example/nextflow_wf/` are not only documentation; their crates are
used as fixtures under `tests/test_data/` (§14.4). That is deliberate and worth preserving: the
fixtures are then **regenerable from sources in this repository** whenever a plugin changes, which
is exactly how the §14 plugin move was diagnosed in an afternoon. Keep the example workflows runnable
and keep the derived fixtures regenerable — see `tests/test_data/README.md` for which is which and
how to re-cut them.

---

## 16. Scope decision: only `snakemake-report-plugin-rocrate` (2026-10-08)

**Decided: the tool targets the current reporter only.** Crates from the superseded
`snakemake-report-plugin-metadata4ing` (either version) are **out of scope** and will not be
supported. Wider adoption waits until the reporter ships with Snakemake itself; until then there is
no reason to carry compatibility code for shapes nobody will produce again.

### 16.1 What this removes

- **`crate/parser.py`'s `FormalParameter` indirection.** Measured on the current crate: **all 82
  `object`/`result` references point at `File` entities directly**, and *no* `FormalParameter` is
  referenced by any action. The `workExample` → `name` resolution existed solely for the old shapes,
  so `_param_path` is gone; the reference `@id` *is* the crate-relative path and is used as-is.
  This also removes the fragility flagged in §14.1 — resolution no longer leans on `name`
  coincidentally equalling the path, which would have broken silently.
- **The inverted-timestamp test** (`test_parse_detects_inverted_pair`). See §16.2 — the bug it
  pinned no longer exists.
- **The `fenics_rocrate.zip` coverage concern** recorded in §14.4. Losing the only `workExample`
  fixture was listed there as a cost; under this decision it is **not a cost at all**, and the
  note is withdrawn.

### 16.2 Two upstream findings, measured on the new crate

| HANDOVER finding | Still true? |
|---|---|
| §4.2 per-step `endTime` precedes `startTime` by ~1–2 ms | **No — fixed.** 0 of 17 steps inverted |
| §4.4 snakemake job ids run *backwards* vs execution order | **Yes.** `GenerateMesh_4` → `RunSimulation_3` → `PostProcessing_2` → `Convergence_plot_1` |

Consequences:

- **One Phase 4 item is already done for us.** §13.5 lists "file the upstream bug reports (inverted
  per-step timestamps…)" — that half is moot; the new reporter emits correct intervals. The
  remaining asks (checksums, the resolved shell command) stand.
- **§12 point 5 is now historical.** The decision not to warn about inverted durations was correct
  and is retained as a record of *why* no such warning exists, but the condition that motivated it
  is gone.
- **Dependency-based step ordering stays load-bearing**, since job ids still count down. §4's rule
  is unaffected and remains the only safe ordering.

### 16.3 What is deliberately *not* removed

- **`is_synthetic` / wrapper ordering.** The current reporter emits no step with neither inputs nor
  outputs, so this is inert — but the rule is *structural*, not producer-specific, and §17.7 leaves
  the run-wrapper policy open. Deleting it would pre-empt that decision.
- **`util/timestamps` naive parsing.** Still the live path (the new reporter's ISO-8601 is what
  Phase 6 must add, not replace), and its unit test pins current behaviour.
- **§§1–13 as written.** They record *why* the design is shaped as it is, including decisions driven
  by the old plugin. Superseded sections are marked, not deleted — the reasoning is the valuable
  part, and §14.1's three-shape table is precisely the evidence that producer detection must be
  structural rather than version-based.

---

## 17. Phase 6 — tool-agnosticism, starting with Nextflow

§1 premises that targeting the *crate* rather than the workflow tool makes any crate-emitting
workflow uploadable. That was only ever exercised against `snakemake-report-plugin-metadata4ing`
output. This phase makes the premise true — or scopes it down honestly.

**Not blocked.** Unlike Phase 4 (waiting on the final datamodel decision) and Phase 5 (optional),
everything here is actionable now and touches only `crate/` + `plan/`.

### 17.1 What was measured (2026-09-29)

A Nextflow crate for the same Fenics example — obtained externally, trimmed 130 kB → 36 kB with
`ro-crate-metadata.json` kept byte-identical — was run through `--dry-run`. *(That crate and its
one-off trimming script are **retired**: §14.4's rule is that fixtures come from `example/`, and
§17.3's own measurement superseded this one against a workflow we control. The numbers below stand
as the first measurement.)*

**It exits 0 and produces a plan, but the plan is wrong.** Every defect is silent, so an
exit-code check is not a sufficient test:

| # | Defect | Evidence |
|---|---|---|
| 1 | **3 declared files reported `MISSING` though present in the zip** — their datasets would silently not upload | `create_mesh.py`, `run_simulation.py`, `parameters_1_1.json` all resolve in the archive |
| 2 | **Object codes up to 148 chars**, embedding the CI machine's absolute path | `FILE_NEXTFLOW_TEST_FILE_HOME_RUNNER_WORK_LINEAR_ELASTIC_…_RUN_SIMULATION_PY`. openBIS sample codes are length-limited (typically 60), so these would likely be **rejected at write time** — the offline fake backend does not model that limit |
| 3 | **Self-cycles**: three `publish` steps carry the same file as both parent *and* child | e.g. `…PUBLISH_…_MESH_MSH` has `FILE_…_MESH_MSH` in both. **`check_integrity()` does not catch this** — it tests dangling refs and duplicate codes, not cycles |
| 4 | **`start_date`/`end_date` not in openBIS TIMESTAMP format** | the run step gets `2026-08-18T13:58:21.659940212Z` verbatim; the other five get `''` |
| 5 | **Tool plumbing uploaded as science**: three `publish` pseudo-steps become `EXPERIMENTAL_STEP`s | `publish` × 3 in the plan |

### 17.2 The structural reading — smaller than it first looked

An earlier draft of this section called the difference fundamental ("does not use
`FormalParameter`"). **That was the wrong emphasis.** Nextflow's model is semantically the *same* as
Snakemake's — `CreateAction.object` = inputs, `result` = outputs. What differs is one hop of
indirection, plus an aliasing concept:

| | Snakemake / metadata4ing | Nextflow |
|---|---|---|
| step → file | via a `FormalParameter` (`workExample`, else its `name`) | **directly** at the referent's `@id` |
| file identity | one `File` per path | a file can appear **twice**: as a `#task/<hash>/<name>` `CreativeWork` (the work-dir copy) *and* as a `File` (the published copy) |
| what `publish` does | n/a | bridges the two: `object` = the `#task/…` copy, `result` = the published `File` |

Measured on the fixture, every `object`/`result` reference resolves to exactly one of:

- a **`File` entity directly** (either `file:///…` for workflow sources, or crate-relative for
  published outputs),
- a **`#task/<hash>/<name>` `CreativeWork`** — carrying the *same* `name` and `encodingFormat` as
  its published `File` twin, i.e. the same logical file at an earlier lifecycle stage,
- or (once) a `PropertyValue` for a non-file parameter.

That explains defects 3 and 5 exactly. `create_mesh`'s output is the `#task/…` copy while
`run_simulation`'s input is the same `#task/…` copy — so **the real provenance chain is already
expressible**; our parser just collapses both onto the published file via a `name` fallback, which
is also what makes `publish` look like a self-cycle.

So this is a scoped parser change, not a redesign.

> **Partially superseded by §17.3.** The reading above is right that `#task/X/f` is an alias of a
> published `File`, and that the `name` fallback is the bug. But this section originally concluded
> that `publish` actions were therefore "a no-op worth dropping" — **that was wrong**, and §17.3
> disproves it by measurement: the `publish` action is the *only* thing that says *which* published
> file a `#task/X/f` alias refers to (its `name` is just a leaf, and several files share it). They
> must be consumed as an alias table, not discarded. §17.3 also shows the self-cycle in §17.1
> depended on `publishDir` pointing at the crate root; with `publishDir` to a subdirectory the
> cycles vanish but no links form at all.

### 17.3 Second measurement — our own Nextflow workflow (2026-10-06)

The findings above came from one externally-produced crate, which left open whether they were
artifacts of that particular CI run. So `example/nextflow_wf/` was built: a 1:1 Nextflow port of
`example/snakemake_wf/Snakefile` (same scripts, inputs, and 42 published files), run locally with
Nextflow 26.04.6 + `nf-prov@1.7.0`, and both crates uploaded in `--dry-run`.

**The defects reproduce, and the picture is worse than §17.1 suggested:**

| | Snakemake | Nextflow |
|---|---|---|
| objects | 53 (36 ENTRY, 17 STEP) | 113 (54 ENTRY, **59** STEP — 42 of them `publish`) |
| datasets | 36 | 45 |
| files wrongly reported `MISSING` | 0 | **9** (all present on disk) |
| steps with any provenance link | all real ones | **0 of 59** |
| total edges in the plan | many | **4** (only the `main.nf` → script spine) |

So on a crate we produced ourselves, from a workflow we control, **the provenance graph is empty**.
That is the tool's whole purpose, so Nextflow crates are not usable until Phase 6 lands.

**A lead tested and rejected.** `nf-prov` emits *"Could not identify process definition … resulting
RO-Crate may be invalid (hint: define each process in a separate module script)"*. Splitting all
four processes into `modules/*.nf` silences the warning but leaves the result **identical** (still
0/59 linked, same 9 missing). Worth recording so nobody re-spends the time.

#### Both §17.3 questions are now answered — by measurement, not by asking

1. **The absolute `file:///…` ids are not a CI artifact.** Run locally, they contain the
   *developer's own* path (`file:///home/araderma/Documents/…`). This is systematic `nf-prov`
   behaviour for inputs staged from **outside the work directory** — so defects 1 and 2 will not
   dissolve upstream, and the shared path-resolution work in §17.4 is **required**, not optional.
2. **`publish` actions are load-bearing, not bookkeeping.** §17.2 guessed they were plumbing worth
   dropping. **That was wrong.** A task's `result` points at a `#task/<hash>/<leaf>` `CreativeWork`
   carrying *only* the leaf name — and five distinct files here are called `mesh.msh`. The **only**
   thing mapping a task output to its published path is the matching `publish` action
   (`object: #task/<hash>/mesh.msh` → `result: results/mesh_3/mesh.msh`). Measured: that bridge
   covers **all 42 task outputs with none unresolved**. Discarding `publish` actions would make
   outputs unresolvable in principle.

   Consequence for the design: resolving a Nextflow output is a **two-hop** traversal
   (`task.result` → `#task/X/f` → the `publish` action whose `object` is `#task/X/f` → its
   `result`), structurally unlike Snakemake's single `FormalParameter` hop. The `publish` actions
   should be **consumed as an alias table and then not uploaded as steps**, which would also remove
   42 of the 59 spurious `EXPERIMENTAL_STEP`s.

   > **Superseded by §17.8.** The alias *mapping* is still how a task output is resolved, but
   > dropping the `publish` steps is withdrawn: an intermediate that is never published exists only
   > in `work/`, so the step is mirrored in openBIS instead. The 42 steps stay — as genuine
   > work→published edges rather than self-cycles.

   Still worth confirming with the producers: whether this two-hop shape is guaranteed by the
   `wrroc` profile or incidental to `nf-prov` 1.7.0.

**Also observed (not an uploader concern, but a footgun):** `nf-prov` **overwrites
`nextflow.config`** in place with the resolved configuration — comments stripped, generated keys
added. That is why the reference crate's config looks machine-generated. Documented in
`example/nextflow_wf/readme.md`; it clobbers the committed file on every run.

#### Can the absolute paths be configured away? No for ≤ 1.7.0; yes via file params as of nf-prov 1.8.0

> **Update (2026-10-16): resolved for inputs, on the producer side.** The "No" below held for the
> nf-prov versions in use at the time (≤ 1.7.0). **nf-prov 1.8.0** (released 2026-10-12, needs
> Nextflow ≥ 26.10.0) adds the missing mechanism: a Nextflow `param` whose value is a single local
> **file** is recognised, the file is **copied into the crate**, and it is given a *relative* `@id`
> of `<paramName>/<basename>` (`WrrocRenderer` param loop → `copyParamFile` →
> `getParamFileId`). Declaring the param `format: file-path` in a `nextflow_schema.json` next to
> `main.nf` makes the classification reliable. So routing every input through a file param keeps the
> absolute launch path out of the crate entirely — verified on `example/nextflow_wf`: the 9 inputs
> come out as `meshing_script/meshing.py`, `mesh1_input/input.yaml`, … and the uploader links
> **17/17** real steps with **0** files `MISSING` (was 0/59 and 9). **Verified end-to-end against
> live openBIS on 2026-10-16** — `--dry-run` and a real upload both succeeded, full provenance chain
> intact, with no Nextflow-specific uploader code. The `PathNormalizer` analysis
> below still explains *why* ≤ 1.7.0 behaved as it did, and still applies to any input that does
> **not** go through a file param. Trade-off: the file is copied, so its bytes now exist twice (once
> at source, once under `<param>/`) — relevant to §17.9. The longest-suffix resolver below is
> therefore **not needed for inputs** anymore; keep it in reserve only for `#task/<hash>` → `work/`
> intermediates a workflow does not publish.

Checked the `nf-prov` docs, its issue tracker, and the source. **There is no option** (in ≤ 1.7.0),
and the behaviour is not even `nf-prov`'s — it is Nextflow core's `nextflow.util.PathNormalizer`,
which `WrrocRenderer` uses via `@Delegate`. Its rule, in order:

1. path under `workDir` → prefix replaced with `work` → **relative**
2. path under `projectDir` **and** the pipeline has a resolvable git repository → a **source-control
   URL**
3. path starts with `/` → prepend `file://` → **absolute URI** ← our inputs land here
4. otherwise → unchanged

Published *outputs* take a different path entirely: `nf-prov` relativizes them itself against the
crate directory (`crateDir.relativize(target)`), which is why `results/mesh_3/mesh.msh` comes out
relative while `scripts/meshing.py` comes out absolute. Two separate code paths, only one of which
is crate-aware.

The documented `prov.formats.wrroc` options are `agent.*`, `organization.*`, `license`,
`publisher`, `file`, `overwrite` — **none concern paths**.

**Tested and rejected:** setting `outputDir = "$launchDir"` (on the theory that paths under
`outputDir` get relativized). No effect — 9 ids still absolute. `PathNormalizer` never consults
`outputDir`.

**The one real lever, and it is only partial.** Branch 2 above is what the run-time warning
*"Could not determine pipeline repository URL … launch the pipeline with canonical URL (e.g.
`nextflow run nextflow-io/hello`)"* refers to. Launching via a canonical repo URL makes
`projectDir` paths resolve to repository source URLs instead of local `file://` ones. That would
shorten the ids, drop the machine-specific prefix, and make them stable across machines — but they
are **still not crate-relative**, so the uploader still cannot resolve them to bytes in the archive.
It arguably makes defect 1 *more honest* (the file genuinely is not in the crate; it is referenced
remotely) without making it go away.

**Consequence: path resolution cannot be delegated upstream.** The uploader must resolve a
non-crate-relative `@id` itself — handling `file://` and potentially `https://` repo URLs — by
falling back to locating the declared `name` within the crate. Related open upstream issue:
[nf-prov#41](https://github.com/nextflow-io/nf-prov/issues/41), "WRROC has invalid hasParts for some
nf-core pipelines", whose symptom (entities referenced but absent from the payload) is our defect 1.

#### How to cut the absolute paths down — longest-suffix match, prototyped and verified

Since the producer's root cannot be configured away (above) and **is not recorded anywhere in the
crate** — it appears only inside the absolute `@id`s themselves — do not try to reconstruct it.
Match each id against **what the archive actually contains**, longest path suffix first:

```
file:///home/araderma/…/nextflow_wf/inputs/mesh_1/input.yaml
  try  home/araderma/…/inputs/mesh_1/input.yaml   not in archive
  …
  try  inputs/mesh_1/input.yaml                   ✓ in archive  → use this
```

No knowledge of the producer's filesystem is needed, and it self-validates: if nothing matches, the
file genuinely is not in the crate, so `MISSING_FILE` is then *honest*.

**The suffix must be a path, not the basename.** An earlier draft said "fall back to
locating the declared `name`" — too weak: `name` is only the leaf, and **45 of the 54 File entities
in the example crate have a basename shared with at least one other file** (five `input.yaml`, five
`mesh.msh`, …). Basename matching would mis-resolve most of them.

**Prototyped against `example/nextflow_wf`'s crate** (2026-10-06), combining this with the
`publish`-as-alias-table reading:

| | today | with the design |
|---|---|---|
| File `@id`s resolved to archive paths | 45 / 54 | **54 / 54** |
| steps uploaded | 59 (42 of them `publish`) | **17** |
| edges in the plan | 4 | **139** |
| steps with links | 0 / 59 | **17 / 17** |

and the chain links end to end, e.g. for `mesh_1`:

```
inputs/mesh_1/input.yaml + scripts/meshing.py
  → GenerateMesh  → mesh_1/output_mesh.yaml, mesh_1/mesh.msh
  → RunSimulation → mesh_1/output_sim.yaml, mesh_1/sim.xdmf
  → PostProcessing→ mesh_1/output_post.yaml
  → ConvergencePlot (all five) → convergence_plot.png
```

`mesh.msh` is `GenerateMesh`'s output *and* `RunSimulation`'s input — the one ENTRY, two roles
property that §7 exists to preserve, now holding for a Nextflow crate too.

*Caveat to handle in implementation:* longest-suffix matching is ambiguous in principle if two
archive paths share a suffix. In practice published outputs are already crate-relative and never
need resolving — only the workflow-external inputs (`scripts/`, `inputs/`) do. Resolve
deterministically (longest match; raise on a genuine tie) rather than silently picking one.

### 17.4 The shape of the fix — a producer/dialect seam

Designed for a **third workflow tool** arriving later, which is the real constraint. Two
measurements drive the structure:

**(a) The blast radius is one module.** `crate/model.py` (`Crate` / `FileEntity` / `Step`) is
already producer-neutral and needs **no change** — so neither do `plan/`, `mapping.py`,
`executor.py` or `backend/`. That is the §2 plan/execute split paying off. Even the Snakefile→script
spine (§6) already works unmodified on `main.nf`; it is the 4 edges the Nextflow crate produces
today.

**(b) Most of the work is generic, not Nextflow-specific.** Three fixes must live in *shared* code,
or tool #3 pays for them again:

| Shared fix | Why it is not dialect-specific | Status |
|---|---|---|
| **Longest path-suffix `@id` → archive path** (§17.3) | a crate-relative id is just the degenerate case (exact match). Verified 54/54 | open — needs the dialect seam |
| **Widened timestamp *input* parsing** | ISO-8601 is the likely shape for any future tool; also closes §12 point 1's input side | ✅ done (§17.10) |
| **Cycle check in `check_integrity()`** | §2 advertises link integrity as *assertable*; cycles are a hole in it regardless of producer | ✅ done (§17.10) |

The two ✅ rows were done **first and on their own** (§17.10), before any dialect work: both are
improvements to shared code that stand without Nextflow, so landing them separately keeps the
dialect commit about dialects.

The "upload only files in `hasPart` ∪ involved in a real `CreateAction`" rule is likewise generic.

#### What is left is two variation points

Everything producer-specific reduces to: *which actions are computation steps*, and *how a
reference resolves to a file*. So mirror the `backend/` Protocol pattern the repo already uses:

```python
# crate/dialects/base.py
class CrateDialect(Protocol):
    name: str
    def matches(self, graph) -> bool: ...                  # structural detection, see below
    def prepare(self, graph) -> None: ...                  # build alias tables (Nextflow: publish)
    def classify(self, action) -> ActionKind: ...           # COMPUTATION | PLUMBING | RUN_WRAPPER
    def resolve_reference(self, ref_id) -> str | None: ...  # -> a File @id
```

`crate/parser.py` becomes a generic driver holding no producer knowledge:

```python
for action in create_actions:
    if dialect.classify(action) is not ActionKind.COMPUTATION:
        continue
    inputs  = [dialect.resolve_reference(r) for r in refs(action["object"])]
    outputs = [dialect.resolve_reference(r) for r in refs(action["result"])]
```

Tool names stay inside `crate/dialects/*.py`, so the existing genericity test on the parser source
keeps holding.

#### Detect by shape, not by tool name or profile version

The obvious detector — the `conformsTo` profile version — **is not safe**, and we have the
counter-example in hand. Both Snakemake crates declare `provenance/0.5`, yet:

| | Fenics fixture (plugin `v1.2.6`) | `example_wf` (plugin `2.0.4`) |
|---|---|---|
| `FormalParameter` → file | `workExample: {"@id": …}` | **`name` only** — `workExample` dropped |
| other fields | — | gained `conformsTo` (bioschemas), `input`, `valueRequired` |

So the *same producer at the same declared profile* changed shape between versions. Detect instead
on **what `object`/`result` actually point at** — `FormalParameter` entities, or `File`s directly —
which is precisely the thing the parser cares about. A third tool is then classified by its shape
and, if it reuses either known shape, **works with no new code**. Keep `encodingFormat:
application/nextflow` and the profile version as tie-breakers only.

Two consequences worth recording:

- Today's tolerance of both Snakemake shapes is **accidental** — `_param_path` happens to fall back
  from `workExample` to `name`. We are relying on `name` coincidentally being the crate-relative
  path, when schema.org defines it as a human-readable label. If a future version emits only the
  leaf (`input.yaml`), resolution breaks *silently and wrongly* — five files here share that leaf.
  **Upstream ask:** restore `workExample`, or guarantee `name` is the crate-relative path.
- **No crate records which plugin version produced it** (only the workflow's own software stack), so
  the shape cannot be looked up — another reason detection must be structural.

#### File-by-file

| File | Change |
|---|---|
| `crate/dialects/base.py` | **new** — `CrateDialect` Protocol + `ActionKind` |
| `crate/dialects/formal_parameter.py` | **new** — the Snakemake shape; tolerant of `workExample` *and* `name`, deliberately not accidentally |
| `crate/dialects/aliased.py` | **new** — the Nextflow shape: `#task/<hash>/<leaf>` → `work/<h[:2]>/<h[2:]>/<leaf>` resolution, and the `publish` alias table used to pair a work copy with its published twin (§17.8 — the `publish` actions are *mirrored as steps*, not dropped) |
| `crate/dialects/__init__.py` | **new** — registry + shape detection |
| `crate/parser.py` | **rewritten inner loop** as the generic driver; producer logic moves out |
| `crate/resolve.py` | **not built** — superseded. nf-prov 1.8.0 file params give inputs relative `@id`s (§17.3 update), so no longest-suffix resolution is needed for the in-scope crates; revisit only if `#task/<hash>` → `work/` intermediates must be resolved |
| `util/timestamps.py` | widen input parsing; apply §17.7's empty-timestamp decision |
| `plan/spec.py` | add the cycle check to `check_integrity()` |
| `crate/model.py`, `plan/*`, `mapping.py`, `executor.py`, `backend/` | **untouched** |


### 17.5 Testing

`tests/test_data/nextflow_wf_rocrate.zip` is **generated from `example/nextflow_wf/` by
`build_fixtures.py`**, the same way the Snakemake fixture is (§14.4) — so the finding stays
reproducible *and* re-cuttable when `nf-prov` changes. It reproduces the §17.3 measurement exactly
(113 objects, 59 steps, 9 files wrongly reported missing), which makes it the regression target for
this phase. **No test asserts on it yet, deliberately**: today they would pin in the broken
behaviour. Tests arrive with the code that fixes each item.

**The structure is the point, not the count.** Modularity is only proven if the
producer-independent assertions are **parametrised over every fixture** rather than written once per
crate. A shared set — expressed in producer-neutral terms, since the two crates name their rules
differently (`create_mesh` vs `GenerateMesh`) — should hold for all of them:

- the mesh file is **one** ENTRY that is one step's child *and* the next step's parent (the §7
  property, and the original bug from HANDOVER §5);
- **no file declared in the crate is reported `MISSING` while present in the archive**;
- every object's `collection` is the sanitised `--collection` value;
- the plan passes `check_integrity()`, now including the cycle check.

Adding tool #3 should then mean adding a fixture to that parametrisation and *nothing else* — if it
needs its own copies of these assertions, the seam is in the wrong place.

Dialect-specific behaviour gets its own unit tests: shape detection (including that both Snakemake
`FormalParameter` variants in §17.4 are recognised), the `publish` alias table, and longest-suffix
resolution with a deliberate tie to confirm it raises rather than guesses.

A plan-level property test — no object is its own parent *and* child — belongs with
`check_integrity()` in `tests/test_integrity.py`, not against a fixture.

### 17.6 Process, per `CLAUDE.md`

(a) Implement on its own branch (the measurement above is on `nextflow-crate-compat`).
(b) Before declaring it done, **spawn a "Lead reviewer" subagent using Sonnet** per `reviewers.md`.
(c) Apply the review's corrections.
(d) **`pytest` must pass** before the commit.
(e) Commit after (b)–(d), one commit per self-contained step above.

Until this phase lands, the honest scope in `README.md` and `CLAUDE.md` is **crates from
`snakemake-report-plugin-metadata4ing`**; §1's tool-agnosticism is a design *aim*, verified for one
producer only.

### 17.7 Decisions and open questions for Phase 6

**Decided — steps with no timestamps (2026-10-07).** 58 of the 59 Nextflow actions declare no
`startTime`/`endTime` at all (only the top-level run action does). `start_date` / `end_date` are
**not mandatory** on `EXPERIMENTAL_STEP`, so leave them **empty** — do not fabricate, inherit or
interpolate a value.

*Implemented 2026-10-08 (§17.10), still needs live confirmation:* "empty" now means **omit the
property**, not send `""`. The old `mapping.step_properties` wrote
`timestamps.localize_berlin(t) or (t or "")` — an empty string when unparseable, or worse the raw
unparsed string — and openBIS is likely to reject either for a `TIMESTAMP` field (the same class of
problem as the BOOLEAN properties in §5a, and equally invisible to the offline fake backend). It now
writes the property only when the value parses. Absent is the only honest representation of
"unknown", but **the claim that openBIS rejects `""` is still unverified** — it is an inference from
§5a, not an observation, so confirm on `playground` when Phase 6 uploads a Nextflow crate for real.

**Open — what to do with Nextflow's top-level run action.** `"Nextflow workflow run <uuid>"` has
both `object` (the params and workflow-external inputs) and `result` (the published outputs), so
unlike Snakemake's `benchmark` wrapper it is **not** caught by the existing
`is_synthetic = not inputs and not outputs` rule. Left as-is it uploads as an ordinary
`EXPERIMENTAL_STEP` and duplicates every link in the graph. Three options:

1. **Classify it `RUN_WRAPPER` and drop it** — cleanest graph, but discards the only action in the
   crate that carries real timestamps.
2. **Keep it, stripped of links** — a standalone run-timing anchor, exactly how §4 treats
   Snakemake's synthetic `benchmark` step. Consistent precedent, one extra object, no duplicate
   edges.
3. **Keep it with links** — status quo; rejected, it duplicates the whole graph.

Option 2 looks like the closest fit to existing behaviour, but **this is undecided** — do not pick
it during implementation without confirming. Note the two producers' wrappers differ in kind: the
Snakemake one is a *synthetic* wrapper with no declared I/O, whereas the Nextflow one genuinely
declares the run's overall inputs and outputs, so "treat them the same" is an argument to examine
rather than assume.

### 17.8 Decision reversed — `publish` is mirrored as a step, and `work/` is payload

**Decided (2026-10-08): keep every file the crate references, including task-directory
intermediates, and represent each `publish` action as a step in openBIS.** This **reverses**
§17.4's recommendation that `publish` actions be consumed as an alias table and dropped.

The motivation is not cosmetic: a workflow is not obliged to `publishDir` everything it produces,
and an intermediate that is never published exists **only** in `work/`. Treating `publish` as an
alias and `work/` as scratch silently discards exactly those files.

**It is implementable — the placeholders resolve to real bytes.** A task output is referenced as
`#task/<hash>/<leaf>`, and Nextflow stores it at `work/<hash[:2]>/<hash[2:]>/<leaf>`:

```
#task/a512f2c2ae0eca3f0ca792b5c88b4486/output_mesh.yaml
  -> work/a5/12f2c2ae0eca3f0ca792b5c88b4486/output_mesh.yaml   (77 bytes)
```

Verified **42/42** on `example/nextflow_wf`, and 42/42 again from inside the committed fixture — so
the mapping is a plain derivation, not a lookup needing the publish table. `work/` is therefore
**payload, not scratch**: `build_fixtures.py` includes it (fixture 37 kB → 121 kB, 256 entries) and
excludes only genuine engine state (`.nextflow/`, logs, `__pycache__`).

#### The duplication this creates, measured

In this example **every task output is also published**, and the two copies are **byte-identical in
all 42 cases** (`publishDir mode: 'copy'`). So mirroring `publish` means two ENTRYs per published
file, and uploading both datasets would **store every published byte twice**.

Worth separating what is actually in `work/` — 200 files, of which only 42 are declared task
outputs:

| In `work/` | Count | Is it new content? |
|---|---|---|
| declared task outputs (`#task/…`) | 42 | no — byte-identical to their published twin *in this example* |
| staged inputs (scripts, inputs, upstream outputs re-staged per task) | ~46 | no — copies of files already uploaded |
| engine machinery (`.command.sh`, `.exitcode`, …) | 112 | not referenced by the crate at all |

So in *this* workflow, uploading `work/` adds **no new content** — every file there is machinery or
a duplicate. The motivating case (an intermediate that exists only in `work/`) **cannot be
demonstrated by the current example**, because every process carries `publishDir`.

#### Two things to settle before implementing

1. **Dataset attachment policy.** Mirroring `publish` needs both ENTRYs to exist, so the step has a
   parent and a child — that part is unavoidable. Whether both get a **dataset** is a separate
   choice, and the planner already computes SHA-256, so it can tell:
   - *(a)* attach both — faithful, doubles stored bytes for every published file;
   - *(b)* attach the dataset to the **published** ENTRY only; the work ENTRY records its sha256 and
     a "same content as …" note in `$document`. Provenance is fully mirrored, bytes stored once,
     and a genuinely *unpublished* intermediate still gets its own dataset because it has no twin.
     **(b) looks right**, and costs nothing extra since the hash is already computed — but it is a
     policy call, not a technical one.
2. **The example should grow an unpublished intermediate.** Otherwise the feature's whole purpose is
   untested: drop `publishDir` from one process (or make it selective) so at least one task output
   lives only in `work/`. Without that, no fixture exercises the case and a regression would pass
   unnoticed.

**Consequence for §17.4's scope table.** "Consume `publish` actions as aliases, do not upload them
as steps" is withdrawn. The replacement: resolve `#task/<hash>/<leaf>` to its work-directory path,
upload it as an ENTRY, and emit the `publish` action as an `EXPERIMENTAL_STEP` whose parent is the
work copy and whose child is the published copy. The self-cycle in §17.1 defect 3 then disappears
on its own — the two sides become genuinely different objects — but **the cycle check is still worth
adding**, since §17.4 lists it as a hole in a guarantee §2 advertises regardless of producer.

### 17.9 Open — store the bytes once, reference them from both objects

**Wanted (requested 2026-10-08): avoid uploading the same bytes twice.** §17.8 mirrors each
`publish` action as a step between a work-dir ENTRY and a published ENTRY, and in the common case
those two are the same file. Nextflow itself does not duplicate them — `publishDir`'s **default
mode is `symlink`** (our `example/nextflow_wf/main.nf` opts into `mode: 'copy'`, which is why the
copies are separate inodes there). The aim is the openBIS analogue of that link.

#### What pybis structurally allows

Read off the installed `pybis` (3 kinds, and the relation cardinalities) — **not yet verified
against a live instance**, see the caveat below:

| Mechanism | Shape | Upload count |
|---|---|---|
| **(a) one dataset, link the objects** | bytes attached to the **published** ENTRY only; the work ENTRY is an object with no dataset, joined by the `publish` step's parent/child edge | **1** |
| **(b) `CONTAINER` datasets** | upload once as `PHYSICAL`; give each ENTRY a `CONTAINER` dataset that lists that physical dataset as a *component*. `DataSet.containers` is **plural and multi-valued**, so one physical dataset may sit in several containers | **1** |
| **(c) `LINK` dataset** | the work ENTRY gets a `LINK` dataset pointing at external content | **1**, but needs a `linked_dataset_fileservice_url` the instance probably does not run |
| **(d) two `PHYSICAL` datasets** | today's behaviour if both ENTRYs simply get datasets | **2** — what we are trying to avoid |

A dataset's `sample` is **singular**, so the one thing that is *not* possible is attaching a single
dataset directly to two objects. (b) is the closest analogue of a filesystem link: the bytes exist
once and two objects reference them.

#### Caveat — this must be checked live before being designed around

Every one of the above is read from the client library, not from a running instance. §5a is the
standing warning here: the offline fake backend could not model upper-cased codes, project-level
sample identifiers, `$name` as the step title, BOOLEAN properties rejecting `"false"`, or the
TIMESTAMP format — all of which only surfaced on the first real upload. Dataset-container
semantics are exactly the kind of thing that will behave differently than the API surface suggests.

**Recommended sequencing.** Implement **(a)** first — it needs no openBIS feature beyond what
Phase 2 already exercises, stores the bytes once, and keeps the provenance complete. Then try
**(b)** against `playground` as a separate, reversible step; if containers behave, the work ENTRY
gains a browsable dataset without a second upload. Do not block Phase 6 on (b).

Two details to settle alongside it:

- **When are two files "the same"?** The planner already computes SHA-256 for every file, so the
  published/work pair can be compared by content rather than assumed identical from the `publish`
  action alone. That matters because `publishDir mode: 'copy'` guarantees identical bytes but a
  workflow could in principle publish something transformed.
- **Which ENTRY owns the bytes?** The *published* one is the better default: it is the path a user
  recognises, and it survives if the work directory is cleaned.

> **Reminder requested.** The owner asked to be reminded of this when Phase 6 reaches dataset
> attachment. It is also recorded in the session memory so it survives across sessions.

### 17.10 Done — the two shared fixes (2026-10-08)

Landed before any dialect work, because neither needs Nextflow to be worth having: both are
corrections to shared code that the Snakemake path benefits from today. 86 tests pass, 0 xfail.

**1. Cycle check in `UploadPlan.check_integrity()`** (`plan/spec.py`). §2 advertises link integrity
as an *assertable property*, and cycles were the remaining hole in it. Two private helpers:

- `_edges()` folds both link directions into one parent→child adjacency. Links are authored on one
  side only (§7), so an object's `parents` are edges *into* it and its `children` edges *out of* it.
- `_find_cycle()` is an **iterative** DFS with three-state colouring (unvisited/active/done) that
  returns the offending path, so the error names the loop. Iterative deliberately: a plan can hold
  thousands of objects and a deep provenance chain would risk the recursion limit.

The distinction that matters is *active path* vs. merely *seen*. A diamond (`A→B`, `A→C`, `B→D`,
`C→D`) visits `D` twice and is **not** a cycle; a test pins that, because the naive "have I seen
this node" version would reject every legitimate fan-in — and fan-in is the normal shape here (one
file consumed by several steps). Six tests in `tests/test_integrity.py`: self-loop, the §17.1
defect-3 shape (an object listed as both parent *and* child of one step), a 3-node cycle, a cycle
spanning both link directions, the diamond negative case, and that the message names the loop.

**2. Widened timestamp input parsing** (`util/timestamps.py`, `mapping.py`). `parse_naive` /
`localize_berlin` became `parse` / `to_openbis`, built on `datetime.fromisoformat`, which on the
supported Python covers every shape measured: `T` or space separator, `Z` or `±HH:MM`, and
fractional seconds of any length (the Nextflow reporter emits nine digits). The semantic rule:

- **naive** → *assumed* Berlin (unchanged, §12 point 1),
- **aware** → *converted* to Berlin, **preserving the instant**.

Reinterpreting an aware value's wall-clock reading as local would shift it by the offset — two hours
wrong for the `+00:00` the Snakemake reporter emits, and wrong *silently*, since the result is a
perfectly well-formed timestamp. `test_aware_timestamp_is_converted_not_reinterpreted` pins the
instant (`2026-09-28T10:56:31.406+00:00` → `2026-09-28 12:56:31 +0200`) and a companion pins the
winter case, so a `CET`/`CEST` mix-up cannot pass.

Unparseable or absent now yields `None`, and `mapping.step_properties` **omits** the property rather
than writing `""` (§17.7).

**Measured before/after**, on both committed fixtures:

| Fixture | steps | valid `start_date` | omitted | blank `""` |
|---|---|---|---|---|
| `snakemake_wf_rocrate.zip` | 17 | **17** (was 0) | 0 | 0 |
| `nextflow_wf_rocrate.zip` | 59 | 1 | 58 | **0** (was 58) |

Snakemake going 0→17 is the §14.2 defect closed. Nextflow's 58 timestamp-less steps now omit the
property instead of blanking it; its single valid one is the top-level run action, which is exactly
the object §17.7 is still undecided about.

The `strict` xfail `test_planner.py::test_step_timestamps_reach_openbis_format` turned into an
unexpected pass — the marker working as intended — and was flipped to an ordinary assertion.
