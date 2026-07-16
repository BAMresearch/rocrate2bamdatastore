"""Turn a crate ``@graph`` into the frozen :mod:`~rocrate2openbis.crate.model`.

This module is pure: it reads only the parsed JSON-LD, no disk or network. Two crate quirks are
handled here (HANDOVER.md §4):

- **Step ordering is derived from data dependencies**, never from the job id (which counts
  *backwards*) or the timestamps (which are inverted). Step *B* follows step *A* iff *B* consumes
  one of *A*'s outputs; ties break on descending job id.
- **The synthetic wrapper step** is detected structurally (no inputs and no outputs), never by
  matching the string ``"benchmark"``.
"""

import logging
import re
import typing

from rocrate2openbis.crate import jsonld, model, reader

logger = logging.getLogger(__name__)

# RO-Crate / metadata4ing-plugin machinery files: read for parsing, never treated as payload.
# These are fixed standard names, not artifact-specific — unlike run folders, which stay generic.
CRATE_MACHINERY_FILES: typing.Final[frozenset[str]] = frozenset(
    {"ro-crate-metadata.json", "provenance.jsonld", "provenance.ttl"}
)

_JOB_ID_RE: typing.Final[re.Pattern[str]] = re.compile(r"^(?P<rule>.+)_(?P<job>\d+)$")


def parse(raw: reader.RawCrate) -> model.Crate:
    """Build the :class:`~rocrate2openbis.crate.model.Crate` from an extracted raw crate."""
    runs = tuple(_parse_run(raw_run) for raw_run in raw.runs)
    return model.Crate(is_aggregate=raw.is_aggregate, profile=raw.profile, runs=runs)


def _parse_run(raw_run: reader.RawRun) -> model.Run:
    """Build one :class:`~rocrate2openbis.crate.model.Run` from a raw per-run crate."""
    by_id = jsonld.index_by_id(raw_run.graph)
    root = reader.root_dataset(raw_run.graph)
    main_entity = jsonld.ref_id(root.get("mainEntity"))

    files = tuple(
        model.FileEntity(
            id=entity["@id"],
            name=entity.get("name", entity["@id"]),
            encoding_format=entity.get("encodingFormat"),
            types=jsonld.as_type_tuple(entity.get("@type")),
        )
        for entity in raw_run.graph
        if "File" in jsonld.as_type_tuple(entity.get("@type"))
        and entity["@id"].rsplit("/", 1)[-1] not in CRATE_MACHINERY_FILES
    )

    steps = tuple(_parse_step(e, by_id) for e in raw_run.graph if _is_create_action(e))
    ordered = _order_steps(steps)
    return model.Run(
        key=raw_run.key, root=raw_run.root, files=files, steps=ordered, main_entity=main_entity
    )


def _is_create_action(entity: jsonld.Node) -> bool:
    """Whether a graph entity is a ``CreateAction`` (a step)."""
    return "CreateAction" in jsonld.as_type_tuple(entity.get("@type"))


def _parse_step(entity: jsonld.Node, by_id: dict[str, jsonld.Node]) -> model.Step:
    """Build one :class:`~rocrate2openbis.crate.model.Step` from a ``CreateAction`` entity."""
    raw_name = entity.get("name", entity["@id"])
    match = _JOB_ID_RE.match(raw_name)
    if match:
        rule_name, job_id = match.group("rule"), int(match.group("job"))
    else:
        rule_name, job_id = raw_name, None

    inputs = tuple(_param_path(fp, by_id) for fp in jsonld.ref_ids(entity.get("object")))
    outputs = tuple(_param_path(fp, by_id) for fp in jsonld.ref_ids(entity.get("result")))
    tools = tuple(
        _parse_tool(tid, by_id)
        for tid in jsonld.ref_ids(entity.get("instrument"))
        if _is_tool(tid, by_id)
    )

    return model.Step(
        id=entity["@id"],
        name=rule_name,
        raw_name=raw_name,
        job_id=job_id,
        start_time=entity.get("startTime"),
        end_time=entity.get("endTime"),
        inputs=inputs,
        outputs=outputs,
        tools=tools,
    )


def _is_tool(entity_id: str, by_id: dict[str, jsonld.Node]) -> bool:
    """Whether an instrument reference is a versioned ``SoftwareApplication`` (a real tool).

    The version check structurally excludes the synthetic ``#snakemake`` wrapper, which carries no
    ``softwareVersion``, without matching on its id.
    """
    entity = by_id.get(entity_id, {})
    if "SoftwareApplication" not in jsonld.as_type_tuple(entity.get("@type")):
        return False
    return entity.get("softwareVersion") is not None


def _parse_tool(entity_id: str, by_id: dict[str, jsonld.Node]) -> model.Tool:
    """Build a :class:`~rocrate2openbis.crate.model.Tool` from a ``SoftwareApplication`` entity."""
    entity = by_id.get(entity_id, {})
    return model.Tool(
        id=entity_id, name=entity.get("name", entity_id), version=entity.get("softwareVersion")
    )


def _param_path(formal_parameter_id: str, by_id: dict[str, jsonld.Node]) -> str:
    """Resolve a ``FormalParameter`` reference to the crate-relative path of its file."""
    param = by_id.get(formal_parameter_id, {})
    work_example = jsonld.ref_id(param.get("workExample"))
    return work_example or param.get("name", formal_parameter_id)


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
