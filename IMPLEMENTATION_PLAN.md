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
   currently work around (the shell command, checksums). We build against what exists today and
   fold in additions later.
2. **The openBIS datamodel is temporary.** `ENTRY` / `TASK` are stand-ins; `IO_ENTITY` / `RULE`
   are drafted and will replace them.

So: **everything volatile is isolated behind exactly one swappable module.** Each of the two
expected changes should be an edit to *one file*, not a refactor.

| Seam | Absorbs | File |
|---|---|---|
| **Command providers** | the plugin starting to emit the shell command | `crate/command.py` |
| **Mapping** | `ENTRY`/`TASK` → `IO_ENTITY`/`RULE` | `mapping/interim.py`, `mapping/future.py` |
| **Backend** | pybis vs. dry-run vs. tests | `backend/*.py` |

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
    snakefile.py                   # rule-block and shell: extraction
    command.py                     # ← SEAM 1
  mapping/
    base.py                        # Mapping Protocol + FileContext / StepContext
    interim.py                     # ← SEAM 2 — ENTRY / TASK      (today)
    future.py                      # ← SEAM 2 — IO_ENTITY / RULE  (drafted)
  plan/
    spec.py                        # ObjectSpec / CollectionSpec / DatasetSpec / UploadPlan
    planner.py                     # Crate + Mapping → UploadPlan   (pure; no network)
    naming.py                      # openBIS code sanitisation
    render.py                      # plan → text / JSON  (the --dry-run output)
  backend/
    base.py                        # ← SEAM 3 — Backend Protocol
    pybis_backend.py               # the only module that imports pybis
    fake_backend.py                # in-memory, for tests
  executor.py                      # UploadPlan + Backend → writes; get-or-create; resume
  util/
    hashing.py                     # streaming SHA-256
    preview.py                     # yaml/json preview, size-capped
tests/                             # offline, against the real crate fixture
```

**Dependencies: `pybis` + `PyYAML`. Nothing else.**

Deliberately **not** using the `rocrate` python library or `rdflib`. The crate metadata is a flat
JSON-LD `@graph`; a small `@id → node` dereference helper is ~40 lines and does exactly what we
need. ro-crate-py's object model assumes a single unzipped crate directory and would fight the
nested-zip layout. `rdflib` only becomes justified if we later want units out of
`provenance.ttl` (Phase 4).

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
matching the string `"benchmark"`. It becomes a TASK that is the parent of the run's other TASKs,
because it carries the only trustworthy elapsed time in the entire crate.

### Timestamps are kept verbatim

`Step.start_time` / `end_time` are **`str`**, byte-identical to the crate, never parsed into a
`datetime` in the model. There is deliberately **no `Step.duration` property** — you cannot
accidentally compute a nonsense number if the API does not offer one. The parser does attempt a
parse, but only to emit the negative-duration warning.

---

## 5. Seam 1 — command providers

The crate contains no shell command (HANDOVER §4.1). We recover it from the `Snakefile` shipped
inside the crate — but structured so that when the plugin *does* start emitting it, adopting that
is a one-line change.

An **ordered chain; first hit wins:**

1. **`CreateActionCommandProvider`** — reads `command` / `shellcmd` / `description` off the
   `CreateAction`. **Yields nothing today.** It exists so the future plugin version needs no new
   code: the Snakefile parser silently demotes to a fallback the day the field appears.
2. **`SnakefileCommandProvider`** — parse the crate's own `Snakefile`.
3. **Fallback** — no command; the description degrades to a generated summary (rule, tools,
   inputs, outputs). Never raises, never empty.

### The Snakefile parser

- **Rule lookup: exact match first**, and only on a miss strip a trailing `_<digits>`.
  (`create_mesh_2` → `create_mesh`.) Stripping *unconditionally* would break a workflow with a
  rule genuinely named `mesh_2` — a real risk, and a one-dict-lookup fix.
- **`input:` / `output:` blocks** are parsed by wrapping the block in a fake call and handing it
  to the stdlib `ast`:

  ```python
  ast.parse(f"_f({block})", mode="eval")   # → ast.Call; .keywords and .args
  ```

  One code path then handles the keyword form (`script = "create_mesh.py"`), the positional form,
  and `expand(...)`. Non-literals are kept as their unparsed source and flagged.

- **Placeholder resolution.** `{input.script}` etc. are resolved by joining the Snakefile's
  declared literals against the crate's *actual* `FormalParameter` paths:

  ```
  create_mesh declares:  script     = "create_mesh.py"        → literal, matches a crate path ✓
                         parameters = workflow.configfiles[0] → not a literal, unbound
  crate says the inputs are: create_mesh.py, _EXTERNAL/parameters_1_1.json
  → 'parameters' is the only unbound keyword, '_EXTERNAL/parameters_1_1.json' the only unbound
    path → they bind by elimination.
  ```

  Result — a **fully-resolved, run-specific** command out of a crate that contains no command:

  ```
  python3 create_mesh.py --input_parameter_file _EXTERNAL/parameters_1_1.json --output_mesh_file mesh.msh
  ```

  When elimination is ambiguous, placeholders are **kept literally and recorded** as unresolved.
  Never guessed.

---

## 6. Seam 2 — the openBIS mapping

One `Mapping` protocol, two implementations, chosen with `--mapping {interim,future}`.

**Nothing outside `mapping/` may mention `ENTRY`, `TASK`, `$name` or `$document`.** That rule is
what makes the datamodel swap a config change.

`mapping.preflight(backend)` verifies the object types and their mandatory properties actually
exist on the instance — **before a single byte is uploaded**, so a datamodel mismatch fails in
two seconds rather than 1.4 GB in.

### `mapping/interim.py` — today

| | `ENTRY` (a file) | `TASK` (a rule) |
|---|---|---|
| `$name` | relative path in the crate | rule name (`create_mesh`) |
| `$document` | sha256 · size · encodingFormat · produced-by / consumed-by · **preview** (yaml/json) | — |
| `description` | — | **the shell command** |
| `last_check` | — | **start date** ⚠️ §6.1 |
| `check_interval` | — | **duration in seconds** ⚠️ §6.1 |
| `responsible_person` | — | `/BAM_GLOBAL/BAM_DATA/ARADERMA` (override with `--responsible-person`) |

### `mapping/future.py` — ready to switch on

`IO_ENTITY` (`NAME`, `IO_ENTITY.HASH` ← our computed sha256, `PREVIEW`) and `RULE` (`NAME`,
`RULE.COMMAND`, `RULE.HASH`, `DESCRIPTION`), per the drafts in `trying/test_bammasterdata.ipynb`.

A test asserts the **plan's graph structure is identical under both mappings** — same objects,
same codes, same parents/children, same collections, same datasets; *only* the type codes and
property dicts differ. That test is what proves the swap really is a config change.

### 6.1 ⚠️ Flagged decision — start/end time in `last_check` / `check_interval`

The request is that the computation's times live in these two properties rather than being
duplicated into the description. **The property types do not quite allow it**, so this is written
down rather than silently resolved:

- **`LAST_CHECK` is `DATE`** — day resolution. It cannot hold `18:59:12.208600`.
- **`CHECK_INTERVAL` is `INTEGER`** — it can hold a duration, not a second timestamp.

**Proposal:** `last_check` = the step's **start date**; `check_interval` = **duration in whole
seconds**. Two consequences to accept or reject:

1. **Time-of-day and the end time are not recoverable from the properties alone.** Proposal: keep
   one lossless machine-readable line in `description` next to the command. This is the *only*
   duplication in the design, and it exists purely because the property type is too coarse.
2. **`check_interval` will be `0` for every real step**, because per-step durations are currently
   negative (HANDOVER §4.2). Only the synthetic `benchmark` TASK gets a true duration. The
   upstream bug is thereby *surfaced*, not hidden.

**First implementation step is to test whether `LAST_CHECK` actually accepts a full timestamp.**
If it does, both times can be stored properly and consequence 1 disappears.

**Concrete ask for the masterdata owners:** give `RULE` real `START_TIME` / `END_TIME`
(`TIMESTAMP`) properties. `ExperimentalStep` in `bam_masterdata` already has `start_date` /
`end_date`, so the property types exist and only need assigning. This is a small change with a
large payoff — until it lands, the only trustworthy timestamp in the crate is stranded in free
text and cannot be queried.

---

## 7. The data model in openBIS

```
/SPACE/PROJECT/
  WORKFLOW      aggregate Snakefile + aggregate ro-crate-metadata.json,
                + every file byte-identical across runs (the scripts)
  RUN_1_1       that run's own files + its TASKs
  RUN_1_05
  …             one collection per crate subfolder (12)
```

### Each file becomes exactly one ENTRY, linked to every rule that uses it

The dedup key is the file's **SHA-256**. Consequences:

- **`mesh.msh`** is `create_mesh`'s output *and* `run_simulation`'s input → **one** ENTRY, child of
  the first TASK and parent of the second. **The chain links.** *This is the prototype's bug,
  eliminated by construction.*
- **`_EXTERNAL/parameters_1_1.json`** feeds *both* steps → one ENTRY, parent of both TASKs.
- **`create_mesh.py`, `run_simulation.py`, `Snakefile`** are byte-identical across all 12 runs →
  **one** ENTRY each, hoisted into `WORKFLOW`, linked cross-collection to all 24 TASKs. No
  duplicated objects, no duplicated uploads.
- **`mesh.msh`, `solution_metrics.json`, the parameter files** genuinely differ per run (different
  element size) → they stay in their own run's collection, as they should.

Links are authored **on the TASK only** (`parents` = inputs, `children` = outputs). Never write
both sides — pybis then issues redundant, conflicting relationship updates.

### Datasets

The file itself is attached to its ENTRY as a `RAW_DATA` dataset (`ELN_PREVIEW` only for images,
and only on request — `ELN_PREVIEW` makes an image the object's *thumbnail*, which is wrong for a
result plot).

**The 12 subcrate zips are not uploaded by default.** They are in the aggregate's `hasPart`, so a
naive reading says upload them — but every byte inside them is already being uploaded as per-run
datasets. Uploading them too would *exactly double* storage. `--upload-subcrate-zips` to opt in.

---

## 8. Idempotency and recovery

Every object gets a **deterministic code** — `IO_1_1_MESH_MSH`, `RUL_1_1_CREATE_MESH`, collection
`RUN_1_1` — and every write is get-or-create by that code.

- **Re-running the same command is a no-op.** Crash at run 7 of 12 → rerun the identical command →
  runs 1–6 are found and skipped, run 7 resumes. That is the entire recovery story, and it is why
  deterministic codes matter more than anything else here.
- **Lookup is an exact identifier fetch**, not a `where={'$name': …}` property search. Even with
  the prototype's path bug fixed, that fuzzy indexed search stays unreliable immediately after a
  write.
- **Codes are prefixed** (`RUN_1_1`, not `1_1`): cheap insurance against a leading-digit
  restriction on collection codes, and it namespaces runs away from `WORKFLOW`.
- **Object codes are unique per *space*, not per collection** — so the run key *must* be in the
  code, or run `2_1`'s `mesh.msh` collides with run `1_1`'s.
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
Mapping: interim (ENTRY / TASK)

COLLECTION /7.7_ARADERMA/MY_PROJECT/WORKFLOW                    [CREATE]
  ENTRY  IO_WF_SNAKEFILE           Snakefile              2.1 kB  +RAW_DATA   (shared by 12 runs)
  ENTRY  IO_WF_CREATE_MESH_PY      create_mesh.py         3.4 kB  +RAW_DATA   (shared by 12 runs)
  ENTRY  IO_WF_RUN_SIMULATION_PY   run_simulation.py     11.6 kB  +RAW_DATA   (shared by 12 runs)
  (12 subcrate zips NOT uploaded; use --upload-subcrate-zips)

COLLECTION /7.7_ARADERMA/MY_PROJECT/RUN_1_1                     [CREATE]
  ENTRY  IO_1_1_PARAMETERS_1_1_JSON  _EXTERNAL/parameters_1_1.json   +RAW_DATA  [preview]
  ENTRY  IO_1_1_MESH_MSH             mesh.msh                        +RAW_DATA
  ENTRY  IO_1_1_SOLUTION_METRICS     solution_metrics.json           +RAW_DATA  [preview]
  ENTRY  IO_1_1_SOLUTION_FIELD_DATA  solution_field_data.zip         +RAW_DATA
  TASK   RUL_1_1_CREATE_MESH         create_mesh                          [job 2]
           parents  ← create_mesh.py (WORKFLOW), _EXTERNAL/parameters_1_1.json
           children → mesh.msh
           command    python3 create_mesh.py --input_parameter_file _EXTERNAL/parameters_1_1.json …
           last_check 2026-06-30    check_interval 0
           !! endTime precedes startTime by 1.67 ms — upstream bug; stored verbatim
  TASK   RUL_1_1_RUN_SIMULATION      run_simulation                       [job 1]
           parents  ← run_simulation.py (WORKFLOW), mesh.msh (REUSED), parameters_1_1.json (REUSED)
           children → solution_field_data.zip, solution_metrics.json
  TASK   RUL_1_1_BENCHMARK           benchmark                    [synthetic wrapper]
           children → RUL_1_1_CREATE_MESH, RUL_1_1_RUN_SIMULATION
           last_check 2026-06-30    check_interval 2      ← the only trustworthy interval
  … (11 more runs)

SUMMARY   13 collections · 89 objects (53 ENTRY, 36 TASK) · 89 datasets · 1.4 GB
WARNINGS  24  negative step duration (upstream: snakemake-report-plugin-metadata4ing 2.0.1)
           0  unresolved command placeholders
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
| the plan is identical under `--mapping interim` and `--mapping future` except type codes and props | proves the datamodel swap is a config change |
| the parser source contains no `"Fenics"` / hardcoded folder names | genericity, mechanically enforced |
| a rule literally named `mesh_2` is not shadowed by job-id stripping | the exact-match-first rule |
| timestamps round-trip byte-identically; `Step` has no `duration` attribute | silent nonsense durations |
| running the plan twice against the fake backend creates 0 objects the second time | idempotency |

`test_workflow/Snakefile` is a **free second fixture** with a completely different shape
(positional outputs, `expand()`, `{output}` list expansion), so the Snakefile parser cannot be
overfit to the fenics crate.

---

## 11. Phasing

| Phase | Content | Needs credentials? |
|---|---|---|
| **0** | packaging: `pyproject.toml`, `src/` layout, entry point, `--help` | no |
| **1** | **the read side**: reader, parser, snakefile/command, hashing, preview, interim mapping, planner, `--dry-run` (+`--json`), full offline test suite | **no** |
| **2** | **the write side**: pybis backend, executor, get-or-create, dataset attach, preflight, resume. First live upload to `playground` under a throwaway project. Retire `test_workflow/upload_all.py` | yes |
| **3** | `mapping/future.py` when the real object types land; the masterdata request for `START_TIME`/`END_TIME`; the upstream bug reports to the plugin | — |
| **4** | *optional*: `provenance.jsonld` via rdflib → units, and as a cross-check on the step ordering; aggregate config/metric `PropertyValue`s → parameter objects | — |

**Phase 1 carries most of the difficulty and needs no openBIS access at all.** It is reviewable
end-to-end — you can see the exact objects, links and datasets the tool *would* create — before a
single byte is written to the datastore. Ship and review it before starting Phase 2.

---

## 12. Open questions

1. **Does `LAST_CHECK` accept a full timestamp, or only a date?** Decides whether §6.1's
   consequence 1 exists at all. Answerable in five minutes against `playground`.
2. **Is the `last_check` / `check_interval` repurposing acceptable**, given `check_interval` will
   read `0` for every real step until the plugin's timestamp bug is fixed?
3. **Should `RULE` get `START_TIME` / `END_TIME` properties** before it is created in openBIS?
   (Strong recommendation: yes.)
4. **`PREVIEW` as `DataType.XML`** will reject raw JSON/YAML. Change to `MULTILINE_VARCHAR`?
5. **Missing-file policy**: a file declared in the crate but absent from the zip cannot satisfy
   the mandatory `IO_ENTITY.HASH`. Warn and upload with a placeholder, skip, or fail?
