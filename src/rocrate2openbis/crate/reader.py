"""Turn a crate ``.zip`` or directory into a set of per-run crate directories on disk.

Nested-crate detection is **structural and generic** (IMPLEMENTATION_PLAN.md §4): a crate is an
aggregate iff one or more of its root ``hasPart`` members is a ``.zip`` that itself contains an
``ro-crate-metadata.json``. No artifact-specific file or folder name is ever matched — detection
reads only the crate's structure. The single-run crate is handled by the very same code path, with
exactly one run.
"""

import contextlib
import dataclasses
import json
import logging
import pathlib
import tempfile
import typing
import zipfile

from rocrate2openbis.crate import jsonld

logger = logging.getLogger(__name__)

CRATE_METADATA_FILENAME: typing.Final[str] = "ro-crate-metadata.json"


class CrateError(Exception):
    """The input is not a readable RO-Crate (missing metadata, unreadable zip, …)."""


@dataclasses.dataclass(frozen=True)
class RawRun:
    """One per-run crate located on disk, with its metadata graph already parsed."""

    key: str
    root: pathlib.Path
    graph: list[dict[str, typing.Any]]


@dataclasses.dataclass(frozen=True)
class RawCrate:
    """The extracted crate: its runs and a short profile label for display."""

    is_aggregate: bool
    profile: str | None
    runs: list[RawRun]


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


def _zip_contains_crate(zip_path: pathlib.Path) -> bool:
    """Whether a zip holds an ``ro-crate-metadata.json`` at depth ≤ 1 (i.e. is itself a crate)."""
    try:
        with zipfile.ZipFile(zip_path) as zf:
            names = zf.namelist()
    except (OSError, zipfile.BadZipFile) as exc:
        logger.warning("could not read potential subcrate %s: %s", zip_path, exc)
        return False
    for name in names:
        if name == CRATE_METADATA_FILENAME:
            return True
        if name.endswith("/" + CRATE_METADATA_FILENAME) and name.count("/") == 1:
            return True
    return False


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


def _run_key_for(member_id: str) -> str:
    """Run key = the name of the directory containing the subcrate zip (``1_1``), not its stem."""
    pure = pathlib.PurePosixPath(member_id)
    parent = pure.parent.name
    return parent if parent else pure.stem


@contextlib.contextmanager
def open_crate(source: pathlib.Path) -> typing.Iterator[RawCrate]:
    """Open a crate zip or directory and yield its extracted per-run crates.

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

        graph = _load_graph(root_dir / CRATE_METADATA_FILENAME)
        root = root_dataset(graph)
        profile = _profile_label(root)

        subcrate_ids = [
            mid
            for mid in jsonld.ref_ids(root.get("hasPart"))
            if mid.endswith(".zip") and _zip_contains_crate(root_dir / mid)
        ]

        if subcrate_ids:
            runs = _extract_subcrates(root_dir, subcrate_ids, workdir)
            yield RawCrate(is_aggregate=True, profile=profile, runs=runs)
        else:
            run = RawRun(key=_single_run_key(source), root=root_dir, graph=graph)
            yield RawCrate(is_aggregate=False, profile=profile, runs=[run])


def _extract_subcrates(
    root_dir: pathlib.Path, subcrate_ids: list[str], workdir: pathlib.Path
) -> list[RawRun]:
    """Extract each nested subcrate zip into ``workdir/<run_key>`` and parse its graph."""
    runs: list[RawRun] = []
    for member_id in subcrate_ids:
        run_key = _run_key_for(member_id)
        dest = workdir / "runs" / run_key
        with zipfile.ZipFile(root_dir / member_id) as zf:
            zf.extractall(dest)
        run_root = _find_crate_root(dest)
        runs.append(
            RawRun(
                key=run_key, root=run_root, graph=_load_graph(run_root / CRATE_METADATA_FILENAME)
            )
        )
    return runs


def _single_run_key(source: pathlib.Path) -> str:
    """Run key for a non-aggregate crate: the directory name, or the zip stem."""
    return source.name if source.is_dir() else source.stem
