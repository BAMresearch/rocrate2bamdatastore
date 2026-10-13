"""Load a crate's ``ro-crate-metadata.json`` as an :class:`rdflib.Graph` — offline, deterministic.

The crate is parsed by **querying** it (IMPLEMENTATION_PLAN.md §15) rather than by walking the
``@graph`` by hand, which is what lets one query set cover several workflow engines. This module is
the only place that turns the JSON-LD document into RDF; the queries live in ``queries/`` and the
driver is :mod:`~rocrate2openbis.crate.parser`.

Three properties are load-bearing, and each was expensive to discover (``spikes/sparql/README.md``):

1. **The ``@context`` documents are vendored** (``contexts/``). Crates reference them by remote URL;
   rdflib would fetch them on *every* parse (~2 s, uncached) and, with the network unavailable, the
   parse **fails outright**. Vendoring keeps the test suite offline and means reading a
   self-contained archive never needs the internet. Each referenced URL is substituted with its
   vendored document *before* parsing, so no fetch is ever attempted; an unrecognised URL raises
   rather than silently falling back to the network or to an under-expanded graph.
2. **The base IRI must use a plain ``http(s)`` scheme.** ``arcp://crate/`` — the natural choice for
   crate-internal IRIs — yields 19 triples instead of 649, **with no error raised**.
3. **The base must be pinned explicitly.** Otherwise relative ``@id``s resolve against the current
   working directory, so the subject IRIs would depend on where the tool was invoked.
"""

import importlib.resources
import json
import logging
import pathlib
import typing

import rdflib

from rocrate2openbis.crate.errors import CrateError

logger = logging.getLogger(__name__)

CRATE_BASE: typing.Final[str] = "http://crate.local/"
"""Base every relative ``@id`` resolves against. Opaque, fixed, ``http`` by necessity (2)."""

SCHEMA: typing.Final[rdflib.Namespace] = rdflib.Namespace("http://schema.org/")
"""schema.org as the RO-Crate contexts map it — ``http``, not ``https``. The queries assume this."""

_CONTEXT_RESOURCES: typing.Final[dict[str, str]] = {
    "https://w3id.org/ro/crate/1.1/context": "ro-crate-1.1.jsonld",
    "https://w3id.org/ro/terms/workflow-run/context": "ro-terms-workflow-run.jsonld",
}
"""Remote ``@context`` URL → the vendored document in ``contexts/`` that stands in for it."""

_CONTEXT_PACKAGE: typing.Final[str] = "rocrate2openbis.crate.contexts"


def _normalise_context_url(url: str) -> str:
    """Normalise a ``@context`` URL for lookup: ``http``/``https`` and trailing ``/`` are equal."""
    stripped = url.rstrip("/")
    if stripped.startswith("http://"):
        stripped = "https://" + stripped[len("http://") :]
    return stripped


_CONTEXTS_BY_URL: typing.Final[dict[str, str]] = {
    _normalise_context_url(url): resource for url, resource in _CONTEXT_RESOURCES.items()
}


def _load_vendored_context(url: str) -> dict[str, typing.Any]:
    """Return the vendored ``@context`` mapping standing in for ``url``.

    Args:
        url: The ``@context`` URL as the crate declares it.

    Returns:
        The document's ``@context`` object (a term → IRI mapping).

    Raises:
        CrateError: If no vendored context is known for ``url``.
    """
    resource = _CONTEXTS_BY_URL.get(_normalise_context_url(url))
    if resource is None:
        known = ", ".join(sorted(_CONTEXTS_BY_URL))
        raise CrateError(
            f"crate references an unknown @context {url!r}; no vendored copy is available "
            f"(known: {known}). Vendor it into {_CONTEXT_PACKAGE} rather than fetching it at "
            f"parse time — the parse must work offline."
        )
    text = (
        importlib.resources.files(_CONTEXT_PACKAGE).joinpath(resource).read_text(encoding="utf-8")
    )
    document = json.loads(text)
    context = document.get("@context")
    if not isinstance(context, dict):
        raise CrateError(f"vendored context {resource} has no @context object")
    return context


def inline_contexts(document: dict[str, typing.Any]) -> dict[str, typing.Any]:
    """Return ``document`` with every remote ``@context`` reference replaced by its vendored copy.

    Inline (dict) context entries are kept as they are: a producer may define its own terms, and
    those need no network access. Later entries win, matching JSON-LD's own precedence.

    Args:
        document: The parsed ``ro-crate-metadata.json``.

    Returns:
        A shallow copy whose ``@context`` is a single, fully local mapping.

    Raises:
        CrateError: If a referenced ``@context`` URL has no vendored copy.
    """
    declared = document.get("@context")
    entries = [declared] if isinstance(declared, (str, dict)) else declared
    if not isinstance(entries, list):
        raise CrateError("crate metadata has no usable @context")

    merged: dict[str, typing.Any] = {}
    for entry in entries:
        if isinstance(entry, str):
            merged.update(_load_vendored_context(entry))
        elif isinstance(entry, dict):
            merged.update(entry)
        else:
            raise CrateError(f"unsupported @context entry of type {type(entry).__name__}")

    return {**document, "@context": merged}


def load_rdf(metadata_path: pathlib.Path) -> rdflib.Graph:
    """Parse an ``ro-crate-metadata.json`` into an RDF graph, without touching the network.

    Args:
        metadata_path: Path to the crate's ``ro-crate-metadata.json``.

    Returns:
        The crate as an :class:`rdflib.Graph`, with relative ``@id``s resolved against
        :data:`CRATE_BASE`.

    Raises:
        CrateError: If the file is unreadable, is not JSON, references an unknown ``@context``, or
            cannot be parsed as JSON-LD.
    """
    try:
        document = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CrateError(f"could not read {metadata_path}: {exc}") from exc
    if not isinstance(document, dict):
        raise CrateError(f"{metadata_path} is not a JSON object")

    graph = rdflib.Graph()
    try:
        graph.parse(data=json.dumps(inline_contexts(document)), format="json-ld", base=CRATE_BASE)
    except CrateError:
        raise
    except Exception as exc:  # rdflib raises a wide range of parser errors
        raise CrateError(f"could not parse {metadata_path} as JSON-LD: {exc}") from exc

    logger.debug("parsed %s into %d triples", metadata_path, len(graph))
    return graph
