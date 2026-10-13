"""Turn a crate's RDF graph into the frozen :mod:`~rocrate2openbis.crate.model`, by querying it.

The crate is read by running SPARQL over its RDF form (built by :mod:`~rocrate2openbis.crate.rdf`)
rather than by walking the JSON-LD ``@graph`` by hand (IMPLEMENTATION_PLAN.md §15). One shared link
query (``queries/links.rq``) resolves step→file references across every producer's crate shape via
``UNION`` branches, so a workflow engine whose shape is already covered needs no new code (§15.4).
File, step-metadata and tool extraction are plain single-subject lookups on the same graph; step
*classification* and *ordering* stay in Python, which is where §15.3 shows they belong.

This module is pure: it reads only the parsed metadata (``raw.rdf`` and ``raw.graph``), no disk or
network.

**Step ordering is derived from data dependencies**, never from the job id or the timestamps.
Step *B* follows step *A* iff *B* consumes one of *A*'s outputs; ties break on descending job id.
That stays the rule regardless of producer: it needs nothing from the crate but the links.

A step with neither inputs nor outputs is treated as a **wrapper** and ordered last. The current
reporter emits no such step — what to do with its run-level action instead is open
(IMPLEMENTATION_PLAN.md §14.2) — so this is inert today, kept because the rule is structural
rather than producer-specific.
"""

import functools
import importlib.resources
import logging
import re
import typing

import rdflib

from rocrate2openbis.crate import jsonld, model, rdf, reader

logger = logging.getLogger(__name__)

_QUERY_PACKAGE: typing.Final[str] = "rocrate2openbis.crate.queries"

# RO-Crate machinery files: read for parsing, never treated as payload. Fixed standard names, not
# producer-specific. `provenance.*` is emitted by some reporters, not others; harmless either way.
CRATE_MACHINERY_FILES: typing.Final[frozenset[str]] = frozenset(
    {"ro-crate-metadata.json", "provenance.jsonld", "provenance.ttl"}
)

_JOB_ID_RE: typing.Final[re.Pattern[str]] = re.compile(r"^(?P<rule>.+)_(?P<job>\d+)$")

# schema.org as the vendored contexts map it (`http`, not `https`). Shared with the SPARQL queries.
_SDO: typing.Final[rdflib.Namespace] = rdf.SCHEMA


@functools.lru_cache(maxsize=None)
def _query(name: str) -> str:
    """Return the text of the SPARQL query ``name`` from the ``queries`` package (cached)."""
    return importlib.resources.files(_QUERY_PACKAGE).joinpath(name).read_text(encoding="utf-8")


def _id_of(iri: rdflib.term.Node) -> str:
    """Strip :data:`~rocrate2openbis.crate.rdf.CRATE_BASE` off a crate-internal IRI.

    A crate-relative ``@id`` resolves to ``http://crate.local/<@id>``; this recovers the original
    ``@id`` (a crate-relative path for files, a fragment like ``#action_4`` for actions). An IRI
    outside the crate base (an external URL) is returned unchanged.
    """
    text = str(iri)
    base = rdf.CRATE_BASE
    return text[len(base) :] if text.startswith(base) else text


def parse(raw: reader.RawCrate) -> model.Crate:
    """Build the :class:`~rocrate2openbis.crate.model.Crate` from an extracted raw crate."""
    graph = raw.rdf
    links = _extract_links(graph)
    files = _extract_files(graph)
    steps = tuple(_build_step(graph, action, links) for action in _create_actions(graph))
    ordered = _order_steps(steps)

    # The root Dataset's `mainEntity` is a descriptor on the crate itself, not a producer-specific
    # step link, so it is read from the JSON `@graph` where `reader.root_dataset` already finds it.
    root = reader.root_dataset(raw.graph)
    main_entity = jsonld.ref_id(root.get("mainEntity"))

    return model.Crate(
        profile=raw.profile, root=raw.root, files=files, steps=ordered, main_entity=main_entity
    )


def _create_actions(graph: rdflib.Graph) -> list[rdflib.term.Node]:
    """Return every ``CreateAction`` subject, sorted by IRI for a deterministic step order."""
    return sorted(graph.subjects(rdflib.RDF.type, _SDO.CreateAction), key=str)


def _extract_links(graph: rdflib.Graph) -> dict[str, tuple[tuple[str, ...], tuple[str, ...]]]:
    """Resolve step→file links for every action via the shared ``links.rq`` query (§15).

    Returns:
        A map ``action @id`` → ``(inputs, outputs)``, each a sorted tuple of crate-relative paths.
        SPARQL results are unordered, so the paths are sorted for determinism; nothing downstream
        depends on their sequence (links are compared as sets).
    """
    inputs: dict[str, set[str]] = {}
    outputs: dict[str, set[str]] = {}
    for row in graph.query(_query("links.rq")):
        action = _id_of(row.action)
        side = inputs if str(row.role) == "in" else outputs
        side.setdefault(action, set()).add(_id_of(row.file))

    actions = set(inputs) | set(outputs)
    return {
        action: (
            tuple(sorted(inputs.get(action, ()))),
            tuple(sorted(outputs.get(action, ()))),
        )
        for action in actions
    }


def _extract_files(graph: rdflib.Graph) -> tuple[model.FileEntity, ...]:
    """Build a :class:`~rocrate2openbis.crate.model.FileEntity` for every payload ``File``.

    RO-Crate maps ``File`` onto ``schema.org/MediaObject``, so payloads are the ``MediaObject``
    subjects; the standard crate-machinery files are excluded by name.
    """
    files: list[model.FileEntity] = []
    for subject in graph.subjects(rdflib.RDF.type, _SDO.MediaObject):
        file_id = _id_of(subject)
        if file_id.rsplit("/", 1)[-1] in CRATE_MACHINERY_FILES:
            continue
        name = graph.value(subject, _SDO.name)
        encoding = graph.value(subject, _SDO.encodingFormat)
        types = tuple(sorted(_local_name(t) for t in graph.objects(subject, rdflib.RDF.type)))
        files.append(
            model.FileEntity(
                id=file_id,
                name=str(name) if name is not None else file_id,
                encoding_format=str(encoding) if encoding is not None else None,
                types=types,
            )
        )
    return tuple(sorted(files, key=lambda f: f.id))


def _build_step(
    graph: rdflib.Graph,
    action: rdflib.term.Node,
    links: dict[str, tuple[tuple[str, ...], tuple[str, ...]]],
) -> model.Step:
    """Build one :class:`~rocrate2openbis.crate.model.Step` from a ``CreateAction`` subject."""
    action_id = _id_of(action)
    name = graph.value(action, _SDO.name)
    raw_name = str(name) if name is not None else action_id

    match = _JOB_ID_RE.match(raw_name)
    if match:
        rule_name, job_id = match.group("rule"), int(match.group("job"))
    else:
        rule_name, job_id = raw_name, None

    start_time = graph.value(action, _SDO.startTime)
    end_time = graph.value(action, _SDO.endTime)
    inputs, outputs = links.get(action_id, ((), ()))
    tools = _tools_of(graph, action)

    return model.Step(
        id=action_id,
        name=rule_name,
        raw_name=raw_name,
        job_id=job_id,
        start_time=str(start_time) if start_time is not None else None,
        end_time=str(end_time) if end_time is not None else None,
        inputs=inputs,
        outputs=outputs,
        tools=tools,
    )


def _tools_of(graph: rdflib.Graph, action: rdflib.term.Node) -> tuple[model.Tool, ...]:
    """Return a step's instrument tools — versioned ``SoftwareApplication``s, sorted by ``@id``.

    The version check structurally excludes the synthetic ``#snakemake`` wrapper (it carries no
    ``softwareVersion``) without matching on its id, and excludes the ``mainEntity`` workflow file
    that a run-level action names as its instrument (it is not a ``SoftwareApplication``).
    """
    tools: list[model.Tool] = []
    for instrument in graph.objects(action, _SDO.instrument):
        if (instrument, rdflib.RDF.type, _SDO.SoftwareApplication) not in graph:
            continue
        version = graph.value(instrument, _SDO.softwareVersion)
        if version is None:
            continue
        name = graph.value(instrument, _SDO.name)
        tools.append(
            model.Tool(
                id=_id_of(instrument),
                name=str(name) if name is not None else _id_of(instrument),
                version=str(version),
            )
        )
    return tuple(sorted(tools, key=lambda t: t.id))


def _local_name(iri: rdflib.term.Node) -> str:
    """Return a type IRI's local name (``http://schema.org/MediaObject`` → ``MediaObject``)."""
    text = str(iri)
    return re.split(r"[#/]", text)[-1] or text


def _order_steps(steps: tuple[model.Step, ...]) -> tuple[model.Step, ...]:
    """Order real steps by data dependency (ties: descending job id); append synthetic wrappers.

    Edge *A → B* exists iff ``set(A.outputs) ∩ set(B.inputs)`` is non-empty. A stable topological
    sort with a descending-job-id tie-break yields a deterministic order that never trusts the
    (backwards) job id or the (inverted) timestamps.
    """
    real = [s for s in steps if not s.is_synthetic]
    synthetic = [s for s in steps if s.is_synthetic]
    by_id = {s.id: s for s in real}

    successors: dict[str, set[str]] = {s.id: set() for s in real}
    indegree: dict[str, int] = {s.id: 0 for s in real}
    for producer in real:
        produced = set(producer.outputs)
        for consumer in real:
            if producer.id != consumer.id and produced & set(consumer.inputs):
                if consumer.id not in successors[producer.id]:
                    successors[producer.id].add(consumer.id)
                    indegree[consumer.id] += 1

    ready = [sid for sid, deg in indegree.items() if deg == 0]
    order: list[model.Step] = []
    while ready:
        ready.sort(
            key=lambda sid: by_id[sid].job_id if by_id[sid].job_id is not None else -1, reverse=True
        )
        chosen = ready.pop(0)
        order.append(by_id[chosen])
        for nxt in successors[chosen]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                ready.append(nxt)

    if len(order) != len(real):  # a dependency cycle — should not happen; degrade deterministically
        logger.warning("step dependency cycle detected; falling back to descending-job-id order")
        order = sorted(real, key=lambda s: s.job_id if s.job_id is not None else -1, reverse=True)

    return tuple(order + synthetic)
