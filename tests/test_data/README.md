# Test crates

Three RO-Crates, each pinning a **different producer shape**. They are not redundant: the shape of
`CreateAction.object` / `result` differs between them, which is exactly what the dialect seam in
`IMPLEMENTATION_PLAN.md` §14.4 has to detect.

| Fixture | Producer | Reference shape | Why it is kept |
|---|---|---|---|
| `fenics_rocrate.zip` | `snakemake-report-plugin-metadata4ing` **v1.2.6** | `FormalParameter` → **`workExample`** | the **legacy** shape. Crates in this form already exist; retiring it would drop the only coverage of `workExample` |
| `snakemake_rocrate_plugin.zip` | `snakemake-report-plugin-rocrate` **0.1.0** | `CreateAction` → **`File` directly** | the **current** shape, and the one to track going forward |
| `snakemake_rocrate_plugin_upstream.zip` | same plugin, **upstream's own example** | `File` directly | an *independent* crate, not generated from our workflow — guards against our example being unrepresentative |

A fourth shape — Nextflow + `nf-prov` — is covered by `fenics_nextflow_rocrate.zip` on the
`nextflow-crate-compat` branch (§14.3).

## Regenerating

`snakemake_rocrate_plugin.zip` is **generated from `example/snakemake_wf/`**, which is entirely in
this repository, so it can be rebuilt by anyone and re-cut whenever the plugin updates — which is
the point. Follow that example's `readme.md` steps 1–2, then:

    cp example/snakemake_wf/wf_rocrate.zip tests/test_data/snakemake_rocrate_plugin.zip

No trimming step is needed: the workflow's outputs are dummy files, so the whole crate is ~31 kB.

`fenics_rocrate.zip` is different — it is cut from a 120 MB crate that lives only on the original
machine (`fenics-aggregate-rocrate/`, gitignored) via `build_fixture.py`, so it is **not**
reproducible by others. That is a reason to treat it as a frozen legacy artifact rather than
something to refresh.

`snakemake_rocrate_plugin_upstream.zip` is downloaded from the plugin repository, not generated.
