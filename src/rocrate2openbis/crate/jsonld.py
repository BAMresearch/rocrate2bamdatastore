"""Tiny JSON-LD ``@graph`` helpers shared by the reader and parser.

The crate metadata is a flat JSON-LD ``@graph`` of ``{"@id": …}`` nodes. Rather than pull in a full
RO-Crate / RDF library (IMPLEMENTATION_PLAN.md §3), a handful of dereference helpers do exactly what
we need.
"""

import typing

Node = dict[str, typing.Any]


def index_by_id(graph: list[Node]) -> dict[str, Node]:
    """Return an ``@id`` → node map for a graph."""
    return {node["@id"]: node for node in graph if isinstance(node.get("@id"), str)}


def as_type_tuple(value: typing.Any) -> tuple[str, ...]:
    """Normalise a JSON-LD ``@type`` (a string or a list) to a tuple of strings."""
    if isinstance(value, str):
        return (value,)
    if isinstance(value, list):
        return tuple(v for v in value if isinstance(v, str))
    return ()


def ref_id(value: typing.Any) -> str | None:
    """Extract the ``@id`` from a single reference object (``{"@id": …}``), if present."""
    if isinstance(value, dict):
        ref = value.get("@id")
        return ref if isinstance(ref, str) else None
    return None


def ref_ids(value: typing.Any) -> list[str]:
    """Extract ``@id``s from a reference or list of references."""
    if isinstance(value, dict):
        value = [value]
    if not isinstance(value, list):
        return []
    return [rid for item in value if (rid := ref_id(item)) is not None]
