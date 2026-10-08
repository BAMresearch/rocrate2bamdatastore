# Spike: SPARQL-based crate parsing

Evidence for `IMPLEMENTATION_PLAN.md` §15. **Not production code and not on the import path** —
kept so the §15.1 equivalence result can be re-checked rather than taken on trust.

`links.rq` is the single query that extracted step→file links from **all five** producer shapes
(metadata4ing v1.2.6 / 2.0.4, rocrate 0.1.0 ×2, Nextflow nf-prov), producing results identical to
the current hand-written parser where both work, and reproducing the §14.3 Nextflow prototype
exactly (17 steps, 139 edges).

## Reproducing

Needs `rdflib` (present in `snakemake-env`, not in `openbis`) and the two RO-Crate `@context`
files vendored locally — **parsing fails offline without them**, see §15.2:

```bash
mkdir -p ctx && cd ctx
curl -sL -H "Accept: application/ld+json" https://w3id.org/ro/crate/1.1/context     -o ro_crate_1.1_context.jsonld
curl -sL -H "Accept: application/ld+json" https://w3id.org/ro/terms/workflow-run/context -o ro_terms_workflow-run_context.jsonld
```

Then load a crate with the remote `@context` URLs replaced by those file contents, and
`graph.query(links.rq)`.

## Two traps that cost time

- The base IRI **must** be `http(s)`. `base="arcp://crate/"` — the obvious choice for crate-internal
  IRIs — silently yields **19 triples instead of 649**, no error raised.
- Without an explicit base, relative `@id`s resolve against the **current working directory**, so
  subject IRIs depend on where the tool ran. Pin the base.
