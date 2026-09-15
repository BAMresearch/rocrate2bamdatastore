# Implementation proposal — `rocrate2openbis`

A python module that uploads the contents of an RO-Crate into the BAM openBIS datastore.

Read [`HANDOVER.md`](HANDOVER.md) first — it establishes the facts this design is built on.

**Implementation status (see §11).** This document is the authoritative design. **Phases 0–2 are
built and committed** (branch `phase2-write-side`): the read side (`crate/`, `plan/`, `mapping.py`,
`util/`, `--dry-run`) and the write side (`backend/`, `executor.py`, `mapping.preflight`, the upload
CLI). The full offline `pytest` suite passes, and the write path is **verified end-to-end against
`playground`** — collections, ENTRYs + datasets, EXPERIMENTAL_STEPs, and the parent/child chain (see
§5a for the instance facts that live run surfaced). **Phase 3** (adopt the final datamodel once it
exists — a one-file change in `mapping.py`) and the upstream bug reports remain, as does one
re-opened design question: **the re-run check is by identifier only, so changed file content is
silently skipped** (§8a, §12.5).

```
rocrate2openbis --space 7.7_ARADERMA --project MY_PROJECT path/to/crate.zip
```

The user is prompted for openBIS username and password. Subfolders of the crate become
collections.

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

### Nested-crate detection — generic, no hardcoding

The test artifact happens to have 12 subfolders and files named `Fenics-*.zip`. **None of that may
appear in the code.** Detection is structural:

1. Parse the root `ro-crate-metadata.json`; take the root `Dataset`'s `hasPart`.
2. For each `hasPart` member that resolves to a `.zip` on disk, check whether its `namelist()`
   contains `ro-crate-metadata.json` at depth ≤ 1.
3. **≥ 1 hit → aggregate crate.** Extract each into a temp dir and recurse.
   **0 hits → single-run crate**, handled by exactly the same code path with one run.

`run_key` = the name of the **directory containing** the zip (`1_1`), not the zip's stem
(`Fenics-1_1`) — the directory name is the plugin-neutral wildcard value.

A test asserts the string `"Fenics"` does not occur in the parser source, so this stays honest.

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
`start_date` / `end_date` (§5). There is
deliberately **no `Step.duration` property** — you cannot accidentally compute a nonsense number
if the API does not offer one. The parser does attempt a parse, but only to emit the
negative-duration warning.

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
| `notes` *(optional)* | software/tool list + the RO-Crate action id + the negative-duration note |

Notes on this choice:

- `start_date` / `end_date` are **TIMESTAMP** in standard ELN-LIMS. The crate strings are naive
  (no timezone); we interpret them as **Europe/Berlin local time** and attach the DST-correct
  offset via `zoneinfo` (so the June runs get `+02:00`), formatted as `%Y-%m-%d %H:%M:%S %z` —
  the one form openBIS keeps the offset for (confirmed live; §12).
- The inverted-timestamp bug (HANDOVER §4.2) simply shows up as `end_date < start_date`. It is
  *surfaced*, never turned into a bogus computed duration.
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

Two things the crate forces us to handle well: files that repeat *identically* across runs (the
scripts and the Snakefile), and the Snakefile as the workflow definition.

### Avoiding duplicate uploads — dedup by content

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

- **Uploaded** as one `ENTRY` + `RAW_DATA` dataset — the dedup above places it in `WORKFLOW`
  automatically. (The crate's own `ro-crate-metadata.json` / `provenance.*` files are read for
  parsing but **not** uploaded — see §7.)
- **Linked** as the **parent of the script `ENTRY`s** (the files with
  `encodingFormat: text/x-python` / `@type` including `SoftwareSourceCode`), which are themselves
  already parents of the rule steps that call them:

  ```
  Snakefile ──▶ create_mesh.py ──▶ [create_mesh] ──▶ mesh.msh ──▶ [run_simulation] ──▶ results
            └─▶ run_simulation.py ──────────────────────────────────▶┘
  ```

  A tidy definitional spine rooted at the single shared Snakefile. Snakefile→script links sit
  inside `WORKFLOW`; script→step links cross into the run collections.

This parent-of-the-scripts topology is the **chosen** one. Considered and rejected: Snakefile as
parent of each run's synthetic `benchmark` step (12 links instead of 2); and modelling the
Snakefile / `#snakemake` as a `SOFTWARE` object (deferred — needs a software object type, which
this round deliberately avoids committing to).

---

## 7. The data model in openBIS

```
/SPACE/PROJECT/
  WORKFLOW      the Snakefile + every file byte-identical across runs (the scripts)
  RUN_1_1       that run's own files + its EXPERIMENTAL_STEPs
  RUN_1_05
  …             one collection per crate subfolder (12)
```

### Each file becomes exactly one ENTRY, linked to every rule that uses it

The dedup key is the file's **SHA-256** (§6). Consequences:

- **`mesh.msh`** is `create_mesh`'s output *and* `run_simulation`'s input → **one** ENTRY, child of
  the first step and parent of the second. **The chain links.** *This is the earlier script's bug,
  eliminated by construction.*
- **`_EXTERNAL/parameters_1_1.json`** feeds *both* steps → one ENTRY, parent of both.
- **`create_mesh.py`, `run_simulation.py`, `Snakefile`** are identical across all 12 runs → one
  ENTRY each in `WORKFLOW`, linked cross-collection to all steps. No duplicated uploads.
- **`mesh.msh`, `solution_metrics.json`, the parameter files** genuinely differ per run → they
  stay in their own run's collection.

Links are authored **on the step only** (`parents` = inputs, `children` = outputs). Never write
both sides — pybis then issues redundant, conflicting relationship updates.

### Datasets

The file itself is attached to its ENTRY as a `RAW_DATA` dataset (`ELN_PREVIEW` only for images,
and only on request — `ELN_PREVIEW` makes an image the object's *thumbnail*, which is wrong for a
result plot).

**The 12 subcrate zips are not uploaded by default.** They are in the aggregate's `hasPart`, so a
naive reading says upload them — but every byte inside them is already being uploaded as per-run
datasets. Uploading them too would *exactly double* storage. `--upload-subcrate-zips` to opt in.

The crate's metadata/provenance files (`ro-crate-metadata.json`, `provenance.jsonld`,
`provenance.ttl`, both aggregate and per-run) are **read for parsing but never uploaded** — they
are machine artifacts, not results.

---

## 8. Idempotency and recovery

Every object gets a **deterministic code** — `FILE_1_1_MESH_MSH`, `STEP_1_1_CREATE_MESH`,
collection `RUN_1_1` — and every write is get-or-create by that code.

- **Re-running the same command is a no-op.** Crash at run 7 of 12 → rerun the identical command →
  runs 1–6 are found and skipped, run 7 resumes. That is the entire recovery story, and it is why
  deterministic codes matter more than anything else here.
- **Lookup is an exact identifier fetch**, not a `where={'$name': …}` property search. Even with
  that earlier path bug fixed, that fuzzy indexed search stays unreliable immediately after a
  write.
- **Codes are prefixed** (`RUN_1_1`, not `1_1`): cheap insurance against a leading-digit
  restriction on collection codes, and it namespaces runs away from `WORKFLOW`.
- **Object codes are unique per *space*, not per collection** — so the run key *must* be in the
  code, or run `2_1`'s `mesh.msh` collides with run `1_1`'s. Shared files use a `WF` key
  (`FILE_WF_CREATE_MESH_PY`).
- **Create the object first, attach its dataset second.** A failed upload — the likeliest failure,
  `solution_field_data.zip` × 12 over the network — then leaves the graph intact, and the rerun
  retries only the upload.
- **Refresh the openBIS session between runs.** Twelve large uploads can outlive a session; without
  this you get a mysterious 401 somewhere around run 9.
- `--continue-on-error` (default **on**): one corrupt run must not kill the other eleven. Exit
  code 1 if any run failed.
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

**Neither consults the file's SHA-256.** The hash is computed (`plan/planner.py`) and used for
exactly two things: the planner-internal dedup/hoist decision (§6), and as a recorded value inside
the ENTRY's `$document` (`mapping.py`). It never enters the object code — `plan/naming.py` mints
`FILE_{key}_{basename}` — and it is never read back from openBIS and compared.

**Consequence.** If a file's *content* changes while its path, run key and rule name stay the same,
the re-run **silently skips it**: openBIS keeps the old bytes and the old `$document` (carrying the
old sha256), and nothing warns. Fix a script, re-execute config `1_1`, upload the new crate — the
`mesh.msh` bytes differ but still map to `FILE_1_1_MESH_MSH`, so the object and its dataset are
found and skipped. The stored hash stays self-consistent with the stored dataset, so no later
contradiction is detectable either; the object is simply **stale with respect to the crate you
handed it**.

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

The block below is **schematic** — it sketches the layout and the load-bearing annotations against
the full 120 MB crate. The as-built output differs in cosmetic details (the real aggregate's profile
is `0.4`; the fixture's stubbed sizes are tiny; timestamps carry the `+02:00` offset). The exact,
current rendering is whatever `rocrate2openbis --dry-run tests/test_data/fenics_rocrate.zip` prints;
`--dry-run --json` is the machine-readable form the tests assert on.

```
$ rocrate2openbis --space 7.7_ARADERMA --project MY_PROJECT --dry-run fenics_rocrate.zip

Crate:   fenics_rocrate.zip → aggregate, 12 runs (provenance-run-crate-0.5)
Target:  /7.7_ARADERMA/MY_PROJECT          [project: CREATE]

COLLECTION /7.7_ARADERMA/MY_PROJECT/WORKFLOW                    [CREATE]
  ENTRY  FILE_WF_SNAKEFILE          Snakefile              2.1 kB  +RAW_DATA   (shared by 12 runs)
           children → FILE_WF_CREATE_MESH_PY, FILE_WF_RUN_SIMULATION_PY
  ENTRY  FILE_WF_CREATE_MESH_PY     create_mesh.py         3.4 kB  +RAW_DATA   (shared by 12 runs)
  ENTRY  FILE_WF_RUN_SIMULATION_PY  run_simulation.py     11.6 kB  +RAW_DATA   (shared by 12 runs)
  (12 subcrate zips + all ro-crate-metadata.json / provenance.* NOT uploaded)

COLLECTION /7.7_ARADERMA/MY_PROJECT/RUN_1_1                     [CREATE]
  ENTRY  FILE_1_1_PARAMETERS_1_1_JSON  _EXTERNAL/parameters_1_1.json   +RAW_DATA  [preview]
  ENTRY  FILE_1_1_MESH_MSH             mesh.msh                        +RAW_DATA
  ENTRY  FILE_1_1_SOLUTION_METRICS     solution_metrics.json           +RAW_DATA  [preview]
  ENTRY  FILE_1_1_SOLUTION_FIELD_DATA  solution_field_data.zip         +RAW_DATA
  EXPERIMENTAL_STEP  STEP_1_1_CREATE_MESH     create_mesh          [job 2]
           parents  ← create_mesh.py (WORKFLOW), parameters_1_1.json
           children → mesh.msh
           start_date 2026-06-30 18:59:12   end_date 2026-06-30 18:59:12   finished_flag true
           !! end_date precedes start_date by 1.67 ms — upstream bug; stored verbatim
  EXPERIMENTAL_STEP  STEP_1_1_RUN_SIMULATION  run_simulation       [job 1]
           parents  ← run_simulation.py (WORKFLOW), mesh.msh (REUSED), parameters_1_1.json (REUSED)
           children → solution_field_data.zip, solution_metrics.json
           start_date 2026-06-30 18:59:14   end_date 2026-06-30 18:59:14   finished_flag true
  EXPERIMENTAL_STEP  STEP_1_1_BENCHMARK       benchmark            [synthetic wrapper]
           (no parent/child links — the CreateAction declares no object/result)
           start_date 2026-06-30 18:59:12   end_date 2026-06-30 18:59:14   ← the only true interval
  … (11 more runs)

SUMMARY   13 collections · 87 objects (51 ENTRY, 36 EXPERIMENTAL_STEP) · 51 datasets · ~1.4 GB
WARNINGS  24  negative step duration (upstream: snakemake-report-plugin-metadata4ing 2.0.1)
           0  dangling links
```

`--dry-run --json` emits the machine-readable `UploadPlan`. **The tests assert on that JSON.**

---

## 10. Testing

Run with **`pytest`** from the repo root. All tests are offline, against the trimmed crate fixture
in `tests/test_data/` (fixture rules in `CLAUDE.md` → Testing). `pybis` is imported only inside
`backend/pybis_backend.py`, so the suite runs with no server and no credentials.

The tests that earn their keep:

| Test | Guards against |
|---|---|
| `mesh.msh` yields **one** object, appearing as `create_mesh`'s child *and* `run_simulation`'s parent | **the exact bug that killed the earlier script** |
| every parent/child key resolves in the registry | dangling links become unshippable |
| `create_mesh` (job **2**) sorts *before* `run_simulation` (job **1**) | the reversed-job-id trap |
| exactly 24 negative-duration warnings (12 runs × 2 real steps), none for the synthetic step | **fails loudly the day upstream fixes the bug — which is when we want to know** |
| `create_mesh.py`, `run_simulation.py`, `Snakefile` each yield exactly **one** ENTRY, in `WORKFLOW`, never a per-run duplicate | the SHA-256 dedup / hoist |
| the Snakefile ENTRY is a parent of both script ENTRYs | the linking topology |
| the model `Step` keeps `startTime` / `endTime` verbatim and has no `duration`; the mapping localizes them to Europe/Berlin (`+02:00` for the June runs) on `start_date` / `end_date` | timestamp handling, timezone, and silent bogus durations |
| the parser source contains no `"Fenics"` / hardcoded folder names | genericity, mechanically enforced |
| a same-basename, different-content pair within one run makes the planner raise (not silently overwrite) | file-code collisions become unshippable |
| a crate declaring a file absent from the zip emits a `MISSING_FILE` warning; the object is still created (no dataset, links intact) | the planner side of the missing-file policy |
| *[Phase 2]* running the plan twice against the fake backend creates 0 objects the second time | idempotency (needs the executor + fake backend) |
| *[Phase 2]* `--on-missing-file fail` aborts, `skip` continues without that dataset | the executor-side missing-file policy |
| *[open — §8a]* re-running with **changed file content** under the same code is detected, not silently skipped | the stale-object failure mode. **No test covers this today**, because the behaviour it would pin down is undecided (§12.5) |

Phase 1 implements every non-`[Phase 2]` row above (offline suite, currently 46 tests). The
single-run (non-aggregate) code path is exercised with a second fixture (see `CLAUDE.md` → Testing).

A live snakemake → RO-Crate → openBIS integration test is out of scope for this offline suite and
deferred until the prototype works on the fixture (§11).

---

## 11. Phasing

| Phase | Content | Needs credentials? |
|---|---|---|
| **0** | packaging: `pyproject.toml` (with black/isort/pytest config), `src/` layout, entry point, `--help`, the user-facing `README.md`, and the trimmed `tests/test_data/` fixture | no |
| **1** | **the read side**: reader, parser, hashing, preview, mapping (`ENTRY` + `EXPERIMENTAL_STEP`), planner, `--dry-run` (+`--json`), full offline test suite | **no** |
| **2** | **the write side**: pybis backend, executor, get-or-create, dataset attach, preflight, resume. First live upload to `playground` under a throwaway project | yes |
| **3** | **finalise the datamodel** once the real object types are decided — adopt them in the single `mapping.py`; file the upstream bug reports (inverted per-step timestamps; ask the plugin to add checksums and the resolved shell command to the crate) | — |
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
   timezone. `util/timestamps.localize_berlin` emits exactly that; microseconds are dropped (openBIS
   `TIMESTAMP` has none), but the model keeps the verbatim string so the negative-duration warning
   still fires.
2. **Snakefile linking → parent of the script ENTRYs** (§6).
3. **Missing files → warn and stop.** The user decides whether to fail or continue without the
   missing file's upload (`--on-missing-file ask|fail|skip`, default `ask`; §8).
4. **Crate metadata/provenance files → never uploaded.** `ro-crate-metadata.json`,
   `provenance.jsonld`, `provenance.ttl` (aggregate and per-run) are read for parsing only (§7).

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
