# Implementation proposal — `rocrate2openbis`

A python module that uploads the contents of an RO-Crate into the BAM openBIS datastore.

Read [`HANDOVER.md`](HANDOVER.md) first — it establishes the facts this design is built on. This
document is a **proposal, not code**; nothing here has been implemented yet.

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
  prototype (HANDOVER §5) becomes *impossible to ship*, rather than merely fixed.

---

## 3. Layout

```
pyproject.toml                     # NEW — console_script `rocrate2openbis`. No packaging exists today.
src/rocrate2openbis/
  cli.py                           # argparse + getpass. No business logic.
  crate/
    reader.py                      # zip|dir → tempdir; generic nested-crate detection
    model.py                       # frozen dataclasses: Crate, Run, FileEntity, Step, Tool, Parameter
    parser.py                      # @graph → model; dependency-based step ordering
  mapping.py                       # ← the one module that names ENTRY / EXPERIMENTAL_STEP + properties
  plan/
    spec.py                        # ObjectSpec / CollectionSpec / DatasetSpec / UploadPlan
    planner.py                     # Crate + Mapping → UploadPlan   (pure; no network)
    naming.py                      # openBIS code sanitisation
    render.py                      # plan → text / JSON  (the --dry-run output)
  backend/
    base.py                        # ← Backend Protocol
    pybis_backend.py               # the only module that imports pybis
    fake_backend.py                # in-memory, for tests
  executor.py                      # UploadPlan + Backend → writes; get-or-create; resume
  util/
    hashing.py                     # streaming SHA-256 — the dedup key
    preview.py                     # yaml/json preview, size-capped
tests/                             # offline, against the real crate fixture
```

**Dependencies: `pybis` + `PyYAML`. Nothing else.**

Deliberately **not** using the `rocrate` python library or `rdflib`. The crate metadata is a flat
JSON-LD `@graph`; a small `@id → node` dereference helper is ~40 lines and does exactly what we
need. ro-crate-py's object model assumes a single unzipped crate directory and would fight the
nested-zip layout. `rdflib` only becomes justified if we later want units out of
`provenance.ttl` (Phase 4).

There is **no Snakefile parser and no command-extraction code**: the shell command is not stored
(see §6), so the Snakefile is treated as an ordinary payload file.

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
matching the string `"benchmark"`. It becomes an `EXPERIMENTAL_STEP` that is the parent of the
run's other steps, because it carries the only trustworthy elapsed time in the entire crate.

### Timestamps are kept verbatim

`Step.start_time` / `end_time` are **`str`**, byte-identical to the crate, never parsed into a
`datetime` in the model. They feed the step object's `start_date` / `end_date` (§5). There is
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

Property set confirmed against `trying/test_bammasterdata.ipynb`
(`name, show_in_project_overview, finished_flag, start_date, end_date, …, notes, …`).

| Property | Value |
|---|---|
| `name` | the rule name (`create_mesh`) |
| `start_date` | the `CreateAction`'s `startTime`, verbatim from the crate |
| `end_date` | the `CreateAction`'s `endTime`, verbatim |
| `finished_flag` | `true` |
| `notes` *(optional)* | software/tool list + the RO-Crate action id + the negative-duration note |

Notes on this choice:

- `start_date` / `end_date` are **TIMESTAMP** in standard ELN-LIMS, so they carry the crate's
  `2026-06-30 18:59:12`. **First implementation step: confirm the exact accepted timestamp format
  and assumed timezone against `playground`** (the crate strings are naive — no timezone).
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
  automatically. The aggregate `ro-crate-metadata.json` goes there too, as a provenance artifact.
- **Linked** as the **parent of the script `ENTRY`s** (the files with
  `encodingFormat: text/x-python` / `@type` including `SoftwareSourceCode`), which are themselves
  already parents of the rule steps that call them:

  ```
  Snakefile ──▶ create_mesh.py ──▶ [create_mesh] ──▶ mesh.msh ──▶ [run_simulation] ──▶ results
            └─▶ run_simulation.py ──────────────────────────────────▶┘
  ```

  A tidy definitional spine rooted at the single shared Snakefile. Snakefile→script links sit
  inside `WORKFLOW`; script→step links cross into the run collections.

- **Alternatives** (not chosen):
  - *Snakefile → parent of each run's synthetic `benchmark` step* — makes the Snakefile the
    per-run root, but is 12 links instead of 2.
  - *Snakefile / `#snakemake` as a `SOFTWARE` object* — **deferred**: needs a software object
    type to exist, and this round deliberately reduces datamodel commitments.

---

## 7. The data model in openBIS

```
/SPACE/PROJECT/
  WORKFLOW      the Snakefile + aggregate ro-crate-metadata.json,
                + every file byte-identical across runs (the scripts)
  RUN_1_1       that run's own files + its EXPERIMENTAL_STEPs
  RUN_1_05
  …             one collection per crate subfolder (12)
```

### Each file becomes exactly one ENTRY, linked to every rule that uses it

The dedup key is the file's **SHA-256** (§6). Consequences:

- **`mesh.msh`** is `create_mesh`'s output *and* `run_simulation`'s input → **one** ENTRY, child of
  the first step and parent of the second. **The chain links.** *This is the prototype's bug,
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

Per-run crate artifacts (`ro-crate-metadata.json`, `provenance.jsonld`, `provenance.ttl`) are off
by default; `--include-crate-artifacts` adds them as ENTRYs in their run's collection.

---

## 8. Idempotency and recovery

Every object gets a **deterministic code** — `FILE_1_1_MESH_MSH`, `STEP_1_1_CREATE_MESH`,
collection `RUN_1_1` — and every write is get-or-create by that code.

- **Re-running the same command is a no-op.** Crash at run 7 of 12 → rerun the identical command →
  runs 1–6 are found and skipped, run 7 resumes. That is the entire recovery story, and it is why
  deterministic codes matter more than anything else here.
- **Lookup is an exact identifier fetch**, not a `where={'$name': …}` property search. Even with
  the prototype's path bug fixed, that fuzzy indexed search stays unreliable immediately after a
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

---

## 9. `--dry-run`

`--dry-run` is a *backend*, not an `if` scattered through the code. The CLI short-circuits before
constructing `Openbis` and before `getpass`.

```
$ rocrate2openbis --space 7.7_ARADERMA --project MY_PROJECT --dry-run fenics_rocrate.zip

Crate:   fenics_rocrate.zip → aggregate, 12 runs (provenance-run-crate-0.5)
Target:  /7.7_ARADERMA/MY_PROJECT          [project: CREATE]

COLLECTION /7.7_ARADERMA/MY_PROJECT/WORKFLOW                    [CREATE]
  ENTRY  FILE_WF_SNAKEFILE          Snakefile              2.1 kB  +RAW_DATA   (shared by 12 runs)
           children → FILE_WF_CREATE_MESH_PY, FILE_WF_RUN_SIMULATION_PY
  ENTRY  FILE_WF_CREATE_MESH_PY     create_mesh.py         3.4 kB  +RAW_DATA   (shared by 12 runs)
  ENTRY  FILE_WF_RUN_SIMULATION_PY  run_simulation.py     11.6 kB  +RAW_DATA   (shared by 12 runs)
  ENTRY  FILE_WF_ROCRATE_METADATA   ro-crate-metadata.json  59 kB  +RAW_DATA   (aggregate provenance)
  (12 subcrate zips NOT uploaded; use --upload-subcrate-zips)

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
           children → STEP_1_1_CREATE_MESH, STEP_1_1_RUN_SIMULATION
           start_date 2026-06-30 18:59:12   end_date 2026-06-30 18:59:14   ← the only true interval
  … (11 more runs)

SUMMARY   13 collections · 88 objects (52 ENTRY, 36 EXPERIMENTAL_STEP) · 52 datasets · ~1.4 GB
WARNINGS  24  negative step duration (upstream: snakemake-report-plugin-metadata4ing 2.0.1)
           0  dangling links
```

`--dry-run --json` emits the machine-readable `UploadPlan`. **The tests assert on that JSON.**

---

## 10. Testing

All offline, against the real `fenics_rocrate.zip`. `pybis` is imported only inside
`backend/pybis_backend.py`, so the suite runs with no server and no credentials.

The tests that earn their keep:

| Test | Guards against |
|---|---|
| `mesh.msh` yields **one** object, appearing as `create_mesh`'s child *and* `run_simulation`'s parent | **the exact bug that killed the prototype** |
| every parent/child key resolves in the registry | dangling links become unshippable |
| `create_mesh` (job **2**) sorts *before* `run_simulation` (job **1**) | the reversed-job-id trap |
| exactly 24 negative-duration warnings (12 runs × 2 real steps), none for the synthetic step | **fails loudly the day upstream fixes the bug — which is when we want to know** |
| `create_mesh.py`, `run_simulation.py`, `Snakefile` each yield exactly **one** ENTRY, in `WORKFLOW`, never a per-run duplicate | the SHA-256 dedup / hoist |
| the Snakefile ENTRY is a parent of both script ENTRYs | the linking topology |
| `start_date` / `end_date` equal the crate's `startTime` / `endTime` verbatim; `Step` has no `duration` attribute | timestamp handling and silent bogus durations |
| the parser source contains no `"Fenics"` / hardcoded folder names | genericity, mechanically enforced |
| running the plan twice against the fake backend creates 0 objects the second time | idempotency |

A single extracted subcrate directory is used as a **second fixture** to exercise the single-run
(non-aggregate) code path.

---

## 11. Phasing

| Phase | Content | Needs credentials? |
|---|---|---|
| **0** | packaging: `pyproject.toml`, `src/` layout, entry point, `--help` | no |
| **1** | **the read side**: reader, parser, hashing, preview, mapping (`ENTRY` + `EXPERIMENTAL_STEP`), planner, `--dry-run` (+`--json`), full offline test suite | **no** |
| **2** | **the write side**: pybis backend, executor, get-or-create, dataset attach, preflight, resume. First live upload to `playground` under a throwaway project. Retire `test_workflow/upload_all.py` | yes |
| **3** | **finalise the datamodel** once the real object types are decided — adopt them in the single `mapping.py`; file the upstream bug reports (inverted per-step timestamps; ask the plugin to add checksums and the resolved shell command to the crate) | — |
| **4** | *optional*: `provenance.jsonld` via rdflib → units, and as a cross-check on the step ordering; aggregate config/metric `PropertyValue`s → parameter objects | — |

**Phase 1 carries most of the difficulty and needs no openBIS access at all.** It is reviewable
end-to-end — you can see the exact objects, links and datasets the tool *would* create — before a
single byte is written to the datastore. Ship and review it before starting Phase 2.

---

## 12. Open questions

1. **Do `EXPERIMENTAL_STEP.start_date` / `end_date` accept the crate's naive timestamp string**
   (`2026-06-30 18:59:12.208600`), and what timezone is assumed? Answerable in five minutes
   against `playground`; decides whether any precision is lost.
2. **Snakefile linking topology** — parent-of-the-scripts (recommended), parent-of-each-run's-
   benchmark-step, or a `SOFTWARE` object (deferred)?
3. **Missing-file policy** — a file declared in the crate but absent from the zip cannot be
   hashed, so it cannot be deduped or attached. Warn and skip, or fail the run?
4. **Per-run crate artifacts** (`ro-crate-metadata.json`, `provenance.jsonld`, `provenance.ttl`) —
   upload them (off by default), or leave them out of scope for the prototype?
