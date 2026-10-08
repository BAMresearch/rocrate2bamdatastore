# Handover — RO-Crate → openBIS

Findings from inspecting the Snakemake RO-Crate pipeline, written up so the next person does not
have to re-derive them. Everything here was verified against the real artifact
`fenics-aggregate-rocrate/fenics_rocrate.zip` (2026-07-14); each claim says where it came from so
it can be re-checked.

> ⚠️ **Historical document — read `IMPLEMENTATION_PLAN.md` §16 first.** These findings come from
> `snakemake-report-plugin-metadata4ing`, which has since been **superseded** by
> `snakemake-report-plugin-rocrate` and is now **out of scope**. Most of §§1–3 and §5–§7 still
> hold (the motivation, the openBIS target, the earlier uploader's bug), but §4's crate-specific
> findings were re-measured against the current reporter in §16.2 — notably the **inverted
> per-step timestamps (§4.2) are fixed upstream**, while **backwards job ids (§4.4) still hold**.
> Nothing here describes the crate the tool reads today; §14.1 does.

The companion document [`IMPLEMENTATION_PLAN.md`](IMPLEMENTATION_PLAN.md) turns these findings
into a design.

---

## 1. Why we are doing this

The current uploader, `test_workflow/upload_all.py` (branch `testing`), reads **snakemake's private metadata**
(`.snakemake/metadata/*.json`). That ties us to snakemake, and to a format with a crippling gap:
**it records a rule's inputs but not its outputs.** The script works around this with a
hand-maintained dictionary:

```python
output_files = {"Convergence_plot": ["tests/convergence_plot.png"],
                "GenerateMesh": ["tests/{name}/output_mesh.yaml", "tests/{name}/mesh.msh"],
                ...}
```

…plus a `find_output_file()` helper that scrapes the shell command string to guess which file a
wildcard expanded to. Every new workflow needs a new dictionary entry.

**RO-Crate declares outputs explicitly.** Consuming the crate instead of snakemake's metadata
removes the dictionary, removes the scraping, and makes the uploader workflow-tool-agnostic.

---

## 2. How the RO-Crate is generated

There are **two separate generators**, and they are decoupled. This surprised us, so it is worth
stating plainly.

| | Per-run crate | Aggregate crate |
|---|---|---|
| Built by | external pip plugin **`snakemake-report-plugin-metadata4ing`** (izus-fokus) | in-repo **`benchmarks/common/create_rocrate.py`**, using `rocrate` (ro-crate-py) |
| Version | `v1.2.6` on `main`; bumped to **`v2.0.1`** on the feature branch | — |
| Trigger | `snakemake --reporter metadata4ing …` | a separate CI step, after all configs finish |
| Lives on | invoked from `.github/workflows/run-benchmark.yml` and `examples/…/run_benchmark.py` | **only** on branch `origin/87-provenance-run-crate-with-example-benchmarks` |

*(Paths above are inside `NFDI4IngModelValidationPlatform`, the group's repo — reference only.)*

The plugin is installed straight from git:

```yaml
# environment_benchmarks.yml
- pip:
    - "git+https://github.com/izus-fokus/snakemake-report-plugin-metadata4ing@v1.2.6#egg=snakemake-report-plugin-metadata4ing"
```

and invoked purely through CLI flags — **there is no crate-writing code in the group's repo** for
the per-run crate:

```python
# examples/linear-elastic-plate-with-hole/fenics/run_benchmark.py
reporter_args = [
    "--reporter", "metadata4ing",
    "--report-metadata4ing-filename",    f"Fenics-{data.get('configuration')}",
    "--report-metadata4ing-name",        "NFDI4Ing Provenance",
    "--report-metadata4ing-description", "Benchmark for linear-elastic plate with a hole",
    "--report-metadata4ing-license",     "https://opensource.org/licenses/MIT",
    "--report-metadata4ing-profile",     "provenance-run-crate-0.5",
]
```

That last flag is what produces the `ro/wfrun/{process,workflow,provenance}/0.5` profiles.

The only in-repo hook feeding the per-run crate is `benchmarks/common/parameter_extractor.py`,
which subclasses the plugin's `ParameterExtractorInterface` to lift values out of
`parameters_*.json` / `solution_*.json`.

**Consequence for us:** the crate is produced by a *generic, workflow-agnostic* Snakemake plugin.
If we target the crate, any Snakemake workflow that turns on this reporter becomes uploadable
with no per-workflow code. That is the whole point of the exercise.

**The plugin is still under active development.** Fields we currently have to work around (see
§4) are likely to appear later. The design must fold them in without a rewrite.

---

## 3. What the crate actually contains

### Top level — an *aggregate* crate

`fenics_rocrate.zip` unpacks to:

```
ro-crate-metadata.json      59 kB, 143 entities
Snakefile
1_003125/Fenics-1_003125.zip
1_00625/Fenics-1_00625.zip
1_0125/  …
…                            12 subfolders: <element_degree>_<element_size>
2_1/Fenics-2_1.zip
```

Each subfolder holds **one zip which is itself a complete RO-Crate**. The aggregate graph adds:

- 12 `CreateAction`s named `"Simulation run 1_1"` etc., whose `object` is `[<the zip>, <config
  PropertyValue>]` and whose `result` is the metric `PropertyValue`s;
- `FormalParameter` / `PropertyValue` entities carrying units (`unit:M`, `unit:PA`, `unit:N`,
  `unit:UNITLESS`) — hand-authored in a `benchmark.json`, *not* derived from the run outputs;
- one `SoftwareApplication` "Fenics".

### Per-run crate — the real payload

All 12 are structurally identical: **35 entities, 10 files.**

```
create_mesh.py                    text/x-python
run_simulation.py                 text/x-python
Snakefile                         (File, SoftwareSourceCode, ComputationalWorkflow) — the mainEntity
_EXTERNAL/parameters_1_1.json     application/json    ← the run's input parameters
mesh.msh                          model/mesh          ← intermediate
solution_field_data.zip           application/zip     ← result (VTU/PVTU field data)
solution_metrics.json             application/json    ← result (scalar metrics)
provenance.jsonld                 application/ld+json
provenance.ttl                    text/turtle
ro-crate-metadata.json
```

Entity map of `ro-crate-metadata.json`:

| Entity | Carries |
|---|---|
| root `Dataset` `./` | `name`, `description`, `license`, `datePublished`, `mainEntity`→Snakefile, `hasPart`→9 files, `mentions`→the 3 actions |
| `File` × 8 | `name`, `encodingFormat` |
| `#tool_0` … `#tool_6` `SoftwareApplication` | `name` + `softwareVersion` — python 3.12, pint 0.25.3, python-gmsh 4.15.2, fenics-dolfinx 0.9.*, mpich 4.3.2, petsc4py 3.24.4, sympy 1.14.0 |
| `#snakemake` `SoftwareApplication` | — |
| `#processing_step_2` `CreateAction` | `name` `"create_mesh_2"`, `startTime`, `endTime`, `instrument`→3 tools, `object`→2 inputs, `result`→1 output |
| `#processing_step_1` `CreateAction` | `name` `"run_simulation_1"`, …, `object`→3 inputs, `result`→2 outputs |
| `#processing_step_benchmark` `CreateAction` | `name` `"benchmark"`, `startTime`, `endTime`, `instrument`→`#snakemake`. **No `object`, no `result`** — the plugin's synthetic wrapper around the whole run |
| `FormalParameter` × 8 | `additionalType: "input"` \| `"output"`, `name` = the file path, `workExample` → the `File` |

**The `FormalParameter.additionalType` field is the payoff.** It is how inputs and outputs are
distinguished — exactly what snakemake's own metadata could not tell us.

---

## 4. Findings that constrain the design

These are the five things that will bite anyone who assumes the crate is complete.

### 4.1 There is **no shell command** anywhere in the crate

An exhaustive key scan over all 12 per-run crates *and* the aggregate crate returns the complete
set of properties used:

```
@id, @type, about, additionalType, conformsTo, datePublished, description, encodingFormat,
endTime, hasPart, identifier, instrument, license, mainEntity, mentions, name, object,
programmingLanguage, result, softwareVersion, startTime, url, version, workExample
```

No `command`, no `code`, no `shellcmd`, no per-step `description`. The only `description` in the
whole graph is the root `Dataset`'s, and it is the same constant string for all 12 runs
("Benchmark for linear-elastic plate with a hole", from `metadata4ing.config`).

**Where the commands actually live:** the `Snakefile` is shipped *inside* the crate as a payload
file (it is the `mainEntity`). The `shell:` blocks are plain text in it, never lifted into any
JSON-LD entity.

Recovering them works. Verified on all 12 crates: `CreateAction.name` `"create_mesh_2"` → strip
the trailing job id → rule `create_mesh` → its `shell:` block →

```
python3 {input.script} --input_parameter_file {input.parameters} --output_mesh_file {output.mesh}
```

The `{…}` placeholders stay unresolved unless the rule's `input:`/`output:` blocks are parsed too
(see the plan — they can in fact be fully resolved).

> **Ask for the plugin:** emit the resolved `shellcmd` on each `CreateAction`. Snakemake already
> knows it — the old `.snakemake/metadata` format recorded it verbatim.

### 4.2 Per-step start/end times are **inverted**

For **every** real step in **every** one of the 12 crates, `endTime` is 1–2 ms *before*
`startTime`. Durations come out negative.

```
#processing_step_benchmark   start 18:59:12.208600   end 18:59:14.105943   ✓  +1.897 s
#processing_step_2           start 18:59:12.208600   end 18:59:12.206930   ✗  −1.7 ms
#processing_step_1           start 18:59:14.108001   end 18:59:14.105943   ✗  −2.1 ms
```

Look at the pattern: `benchmark.start == step_2.start` and `benchmark.end == step_1.end`, and
each real step's two timestamps sit within ~2 ms of each other. The per-step timestamps have
effectively collapsed to instants — the first step's to the run's start, the last step's to the
run's end. **Only the synthetic `benchmark` action spans real elapsed time.**

So per-step durations are currently *unusable*. Store the values verbatim, never compute a naive
duration.

**Consequence for the tool (confirmed 2026-09-28, IMPLEMENTATION_PLAN.md §12 point 5):** since the
inversion is always ~1–2 ms — smaller than openBIS's whole-second TIMESTAMP resolution — the
localized `start_date`/`end_date` always land in the same second across all 24 real steps in the
full aggregate. It never renders as `end_date < start_date` in openBIS, only as equal, so the tool
does not flag it; `start_date`/`end_date` are written exactly as reported.

> **Ask for the plugin:** fix the per-step `startTime`/`endTime` wiring.

### 4.3 No checksums, no author, no file sizes

Exhaustive scan for `sha*` / `checksum` / `hash` / `contentSize` / `author` / `creator` keys
across both crate levels: **zero occurrences.**

This matters because the drafted `IO_ENTITY` object type has a **mandatory** `IO_ENTITY.HASH`
property. The old snakemake path got hashes for free (`input_checksums`); the RO-Crate does not
provide them. **We must compute SHA-256 ourselves from the file bytes.**

No `author`/`creator` either, so `responsible_person` has no source in the data and must be
defaulted or supplied on the command line.

> **Ask for the plugin:** add `sha256` (RO-Crate supports it on `File` entities) and `author`.

### 4.4 Snakemake job IDs run **backwards**

`create_mesh` is `#processing_step_2` and runs *first*; `run_simulation` is `#processing_step_1`
and runs *second*. The number is snakemake's job id, which counts down from the `all` rule.

Combined with §4.2, this means **neither the job id nor the timestamps can be used to order the
steps.** Order must be derived from the data dependencies (step B follows step A iff B consumes
one of A's outputs), which the `FormalParameter`s give us.

### 4.5 Units and the step DAG are in the *sibling* files, not the crate metadata

`ro-crate-metadata.json` has no units and no explicit step ordering. Both live in
`provenance.jsonld` / `provenance.ttl` (metadata4ing vocabulary):

```turtle
local:processing_step_2 a schema:Action ;
    rdfs:label "create_mesh_2" ;
    obo:BFO_0000063 local:processing_step_1 ;      # "precedes"
    schema:isPartOf local:processing_step_benchmark ;
    m4i:realizesMethod local:method_create_mesh_2 .
```

We do not need them for v1 (dependency-based ordering is enough), but that is where to look when
units are wanted.

---

## 5. The prototype's fatal bug

`test_workflow/upload_all.py` (branch `testing`) writes the object name as the **full relative path**:

```python
sample_props = {"$name": input_file, ...}          # e.g. "tests/mesh_5/output_sim.yaml"
```

but searches for an existing object by **basename**:

```python
search_result = o.get_samples(..., where={'$name': os.path.basename(input_file)})
```

The lookup therefore **never matches.** Every rule creates its *own* fresh ENTRY for every file
it touches. A file that is rule A's output and rule B's input becomes **two unrelated objects**,
and the provenance chain silently breaks. The author's own comment at the top of `__main__` says
exactly this:

```python
# Alle ZUSAMMEN FUNKTIONIERT AUS IRGENDEINEM GRUND NICHT RICHTIG GUT - insbesondere VERLINKUNG!!
```

Two smaller ones in the same file: `o.get_collections(...)[0]` raises `IndexError` when the
collection does not exist yet (should be `try/except ValueError`), and there is a stray blocking
`input('check')` in the output loop.

The replacement must make this class of bug **structurally impossible**, not merely fixed — see
the plan's "planner + `check_integrity()`" section.

---

## 6. The openBIS target

- **Instances:** `https://playground.datastore.bam.de/` (test), `https://main.datastore.bam.de/`
  (prod). `Openbis(url, use_cache=False)`, then `o.login(user, getpass.getpass(), save_token=True)`.
- **Naming:** space `7.7_ARADERMA`; identifiers `/{SPACE}/{PROJECT}` and
  `/{SPACE}/{PROJECT}/{COLLECTION}`; person `/BAM_GLOBAL/BAM_DATA/ARADERMA`.
- **Collection types:** `UNKNOWN`, `COLLECTION`, `DEFAULT_EXPERIMENT`, `MEASUREMENTS_COLLECTION`
  — we use `COLLECTION`.
- **Dataset types:** `RAW_DATA` for everything, `ELN_PREVIEW` for images.

### The datamodel is temporary

The proper object types **do not exist yet**. Until they do we reuse two existing types as
stand-ins, filling mandatory-but-meaningless properties with defaults.

| Stand-in | Properties | Notes |
|---|---|---|
| **`ENTRY`** (→ inputs & outputs) | `$name` (VARCHAR, mandatory), `$document` (rich text), `$show_in_project_overview` | |
| **`TASK`** (→ rules) | `$name` (mandatory), `description` (VARCHAR), `responsible_person` (SAMPLE, **mandatory**), `co_responsible_person`, `last_check` (DATE, **mandatory**), `check_interval` (INTEGER, **mandatory**), `state_check` (BOOLEAN), `$xmlcomments` (XML) | |

Defaults for the mandatory-but-useless ones: `responsible_person = /BAM_GLOBAL/BAM_DATA/ARADERMA`,
`last_check = 2026-04-30`, `check_interval = 30`.

**Prototype decision.** The `TASK` stand-in above (with its faked mandatory properties) is *not*
what the prototype uses. Rule/computation objects map to the existing **`EXPERIMENTAL_STEP`**
type instead, which has native `start_date` / `end_date` fields — so the `CreateAction`
start/end times are stored properly and no property has to be faked. The **shell command is
deliberately not stored** (the `Snakefile` is shipped in the crate and carries it), which removes
the whole Snakefile-parsing subsystem. The `IO_ENTITY` / `RULE` datamodel below is **deferred
until after the prototype**. See `IMPLEMENTATION_PLAN.md` §5–§6.

### The intended replacement is already drafted

`trying/test_bammasterdata.ipynb` (branch `testing`) defines the target types via `bam_masterdata`:

| Type | Properties |
|---|---|
| **`IO_ENTITY`** (prefix `IO`) | `NAME` (mandatory), `IO_ENTITY.HASH` (VARCHAR, **mandatory**), `PREVIEW` (XML — "file preview for yaml/json files") |
| **`RULE`** (prefix `RUL`) | `NAME`, `RULE.COMMAND` (MULTILINE_VARCHAR), `RULE.REPO` (HYPERLINK), `RULE.HASH`, `DESCRIPTION` |
| `PARAMETER` (prefix `PAR`) | marked *"DON'T ??"* in the notebook |

Four problems with the drafts, worth raising with the masterdata owners **before** they are
created:

1. **Neither `TASK` nor `RULE` has a start/end time property.** This is the big one — see the
   plan's flagged decision. `ExperimentalStep` in `bam_masterdata` *already* has
   `start_date` / `end_date`, so the property types exist and merely need assigning to `RULE`.
2. **`IO_ENTITY.HASH` is mandatory but the crate has no checksums** (§4.3) — we compute them, so
   this is satisfiable, but a file declared in the crate yet missing from the zip would be
   unrepresentable. A missing-file policy is needed.
3. **`PREVIEW` is `DataType.XML`.** Raw JSON/YAML will not pass XML validation. Either change it
   to `MULTILINE_VARCHAR` (recommended) or the previews must be CDATA-wrapped.
4. **`RULE` has nowhere to put the software stack.** Seven `SoftwareApplication` entities with
   versions per step would have to be flattened into `DESCRIPTION`.

---

## 7. Reference

| What | Where |
|---|---|
| Test artifact | `fenics-aggregate-rocrate/fenics_rocrate.zip` |
| Prototype being replaced | `test_workflow/upload_all.py`, `example_md2ds.ipynb` (branch `testing`) |
| Drafted future object types | `trying/test_bammasterdata.ipynb` (branch `testing`) |
| Provenance-query examples | `example_tracability.ipynb` (branch `onboarding`) |
| The plugin | https://github.com/izus-fokus/snakemake-report-plugin-metadata4ing |
| Profile the crate conforms to | https://w3id.org/ro/wfrun/provenance/0.5 |
| Group repo (reference only, do not modify) | `NFDI4IngModelValidationPlatform` |
