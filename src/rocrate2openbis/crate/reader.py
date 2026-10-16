"""Turn a crate ``.zip`` or directory into an extracted crate directory on disk.

A crate is always **one run** (IMPLEMENTATION_PLAN.md §13) — the tool no longer detects or unpacks
the hierarchical aggregate crate (nested per-run subcrate zips) it briefly supported; production
crates are single-run.
"""

import contextlib
import dataclasses
import json
import logging
import pathlib
import tempfile
import typing
import zipfile

import rdflib

from rocrate2openbis.crate import jsonld, rdf
from rocrate2openbis.crate.errors import CrateError

logger = logging.getLogger(__name__)

CRATE_METADATA_FILENAME: typing.Final[str] = "ro-crate-metadata.json"

__all__ = ["CRATE_METADATA_FILENAME", "CrateError", "RawCrate", "open_crate", "root_dataset"]


@dataclasses.dataclass(frozen=True)
class RawCrate:
    """The extracted crate: its root directory, metadata (as JSON *and* RDF), and profile label."""

    root: pathlib.Path
    graph: list[dict[str, typing.Any]]
    """The raw ``@graph`` list. Still used for the root ``Dataset``, ``mainEntity`` and the profile."""
    profile: str | None
    rdf: rdflib.Graph
    """The same metadata as RDF — what :mod:`~rocrate2openbis.crate.parser` queries (§15)."""


def _load_graph(metadata_path: pathlib.Path) -> list[dict[str, typing.Any]]:
    """Parse an ``ro-crate-metadata.json`` and return its ``@graph`` list."""
    try:
        data = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CrateError(f"could not read {metadata_path}: {exc}") from exc
    graph = data.get("@graph")
    if not isinstance(graph, list):
        raise CrateError(f"{metadata_path} has no @graph array")
    return graph


def root_dataset(graph: list[jsonld.Node]) -> jsonld.Node:
    """Return the root ``Dataset`` entity of a crate graph.

    Raises:
        CrateError: If the graph has no identifiable root ``Dataset``.
    """
    by_id = jsonld.index_by_id(graph)
    descriptor = by_id.get(CRATE_METADATA_FILENAME)
    if isinstance(descriptor, dict):
        about = jsonld.ref_id(descriptor.get("about"))
        if about in by_id:
            return by_id[about]
    if "./" in by_id:
        return by_id["./"]
    for entity in graph:
        if "Dataset" in jsonld.as_type_tuple(entity.get("@type")):
            return entity
    raise CrateError("crate graph has no root Dataset")


def _find_crate_root(directory: pathlib.Path) -> pathlib.Path:
    """Return the shallowest directory under ``directory`` that holds an ``ro-crate-metadata.json``."""
    candidates = sorted(
        directory.rglob(CRATE_METADATA_FILENAME), key=lambda p: len(p.relative_to(directory).parts)
    )
    if not candidates:
        raise CrateError(f"no {CRATE_METADATA_FILENAME} found under {directory}")
    return candidates[0].parent


def _profile_label(root: dict[str, typing.Any]) -> str | None:
    """Derive a short profile label from a root Dataset's ``conformsTo`` (e.g. provenance 0.5)."""
    conforms = root.get("conformsTo")
    if isinstance(conforms, dict):
        conforms = [conforms]
    if not isinstance(conforms, list):
        return None
    for item in conforms:
        cid = item.get("@id") if isinstance(item, dict) else None
        if isinstance(cid, str) and "wfrun/provenance/" in cid:
            version = cid.rstrip("/").rsplit("/", 1)[-1]
            return f"provenance-run-crate-{version}"
    return None


@contextlib.contextmanager
def open_crate(source: pathlib.Path) -> typing.Iterator[RawCrate]:
    """Open a crate zip or directory and yield it as a :class:`RawCrate`.

    The yielded :class:`RawCrate` is valid only inside the ``with`` block; a temporary working
    directory backs it and is deleted on exit. Callers that need the files (hashing, upload) must
    do that work before the block closes.

    Args:
        source: Path to a crate ``.zip`` or an unpacked crate directory.

    Yields:
        The extracted crate as a :class:`RawCrate`.

    Raises:
        CrateError: If ``source`` is missing or is not a readable RO-Crate.
    """
    if not source.exists():
        raise CrateError(f"crate not found: {source}")

    with tempfile.TemporaryDirectory(prefix="rocrate2openbis-") as tmp:
        workdir = pathlib.Path(tmp)
        if source.is_dir():
            root_dir = source
        elif zipfile.is_zipfile(source):
            root_dir = workdir / "root"
            with zipfile.ZipFile(source) as zf:
                zf.extractall(root_dir)
            root_dir = _find_crate_root(root_dir)
        else:
            raise CrateError(f"crate is neither a directory nor a zip: {source}")

        metadata_path = root_dir / CRATE_METADATA_FILENAME
        graph = _load_graph(metadata_path)
        root = root_dataset(graph)
        profile = _profile_label(root)

        yield RawCrate(root=root_dir, graph=graph, profile=profile, rdf=rdf.load_rdf(metadata_path))
