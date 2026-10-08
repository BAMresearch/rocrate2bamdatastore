"""The serialisable ``UploadPlan`` — a full description of *what would be created*, no network.

The plan is the contract between the pure planner and the executor. Its most important method is
:meth:`UploadPlan.check_integrity`, which makes the bug that killed the earlier uploader
(HANDOVER.md §5) *unshippable*: it raises if any parent/child reference dangles or any object code
is duplicated, so a broken provenance graph is caught before a single byte is written.
"""

import collections
import dataclasses
import pathlib
import typing

# Warning kinds.
MISSING_FILE: typing.Final[str] = "missing_file"

# Object kinds (semantic category, independent of the openBIS type name in ``object_type``).
FILE_KIND: typing.Final[str] = "file"
STEP_KIND: typing.Final[str] = "step"


class PlanError(Exception):
    """The plan is internally inconsistent (duplicate code or dangling link)."""


@dataclasses.dataclass(frozen=True)
class PlanWarning:
    """A non-fatal issue surfaced to the user (inverted timestamps, missing files)."""

    kind: str
    message: str
    object_code: str | None = None
    """The object the warning is about, if any (lets the renderer annotate it in place)."""


@dataclasses.dataclass(frozen=True)
class DatasetSpec:
    """A file to attach to its object as a dataset."""

    kind: str
    """The openBIS dataset type (``RAW_DATA``)."""
    source: pathlib.Path
    """Absolute path to the bytes on disk. Valid only while the crate's temp dir is open."""
    relpath: str
    """The crate-relative path, for display."""
    size: int
    sha256: str


@dataclasses.dataclass
class ObjectSpec:
    """One openBIS object (an ENTRY or an EXPERIMENTAL_STEP) the plan would create."""

    code: str
    object_type: str
    collection: str
    name: str
    kind: str
    properties: dict[str, str] = dataclasses.field(default_factory=dict)
    parents: tuple[str, ...] = ()
    children: tuple[str, ...] = ()
    dataset: DatasetSpec | None = None
    job_id: int | None = None
    synthetic: bool = False
    has_preview: bool = False


@dataclasses.dataclass
class CollectionSpec:
    """One openBIS collection and the objects it contains."""

    code: str
    collection_type: str
    objects: list[ObjectSpec] = dataclasses.field(default_factory=list)


@dataclasses.dataclass
class UploadPlan:
    """The whole upload, ready to render or execute."""

    space: str
    project: str
    crate_name: str
    profile: str | None
    collections: list[CollectionSpec] = dataclasses.field(default_factory=list)
    warnings: list[PlanWarning] = dataclasses.field(default_factory=list)

    def all_objects(self) -> typing.Iterator[ObjectSpec]:
        """Yield every object across every collection."""
        for collection in self.collections:
            yield from collection.objects

    def datasets(self) -> typing.Iterator[DatasetSpec]:
        """Yield every dataset that would be attached."""
        for obj in self.all_objects():
            if obj.dataset is not None:
                yield obj.dataset

    def total_bytes(self) -> int:
        """Total size of all datasets, in bytes."""
        return sum(ds.size for ds in self.datasets())

    def warning_counts(self) -> dict[str, int]:
        """Count of warnings by kind."""
        return dict(collections.Counter(w.kind for w in self.warnings))

    def check_integrity(self) -> None:
        """Raise :class:`PlanError` on a duplicate code, a dangling link, or a provenance cycle.

        Raises:
            PlanError: If any code appears twice; any parent/child references a code no object in
                the plan defines; or the parent/child edges contain a cycle.
        """
        codes = [obj.code for obj in self.all_objects()]
        duplicates = sorted(code for code, count in collections.Counter(codes).items() if count > 1)
        if duplicates:
            raise PlanError(f"duplicate object codes: {', '.join(duplicates)}")

        known = set(codes)
        dangling: list[str] = []
        for obj in self.all_objects():
            for ref in (*obj.parents, *obj.children):
                if ref not in known:
                    dangling.append(f"{obj.code} → {ref}")
        if dangling:
            raise PlanError(f"dangling links: {', '.join(sorted(dangling))}")

        cycle = self._find_cycle()
        if cycle is not None:
            raise PlanError(f"provenance cycle: {' → '.join(cycle)}")

    def _edges(self) -> dict[str, set[str]]:
        """The parent → child adjacency the plan's links describe.

        Links are authored on one side only (§7), so both directions are read to build the graph:
        an object's ``parents`` are edges *into* it, its ``children`` edges *out of* it.
        """
        edges: dict[str, set[str]] = {code: set() for code in (o.code for o in self.all_objects())}
        for obj in self.all_objects():
            for parent in obj.parents:
                edges.setdefault(parent, set()).add(obj.code)
            for child in obj.children:
                edges[obj.code].add(child)
        return edges

    def _find_cycle(self) -> list[str] | None:
        """Return one cycle in the parent/child graph as a node path, or ``None`` if acyclic.

        Provenance is a DAG by definition — a file cannot be upstream of a step that produced it.
        A cycle means the links are wrong, and it is worth catching here for the same reason
        duplicate codes and dangling links are (§2): the plan is checked before anything is
        written, so a nonsensical graph cannot reach openBIS.

        Catches a self-loop (``A → A``) and the case that motivated this — an object listed as both
        parent *and* child of the same step, which is a two-node cycle (§17.1 defect 3).
        """
        edges = self._edges()
        UNVISITED, ACTIVE, DONE = 0, 1, 2
        state = dict.fromkeys(edges, UNVISITED)

        # Iterative DFS: a plan can hold thousands of objects, and recursion would risk the
        # interpreter's stack limit on a deep provenance chain.
        for root in edges:
            if state[root] != UNVISITED:
                continue
            path: list[str] = []
            stack: list[tuple[str, typing.Iterator[str]]] = [(root, iter(sorted(edges[root])))]
            state[root] = ACTIVE
            path.append(root)
            while stack:
                node, successors = stack[-1]
                advanced = False
                for nxt in successors:
                    if state[nxt] == ACTIVE:  # back-edge into the current path → cycle
                        return path[path.index(nxt) :] + [nxt]
                    if state[nxt] == UNVISITED:
                        state[nxt] = ACTIVE
                        path.append(nxt)
                        stack.append((nxt, iter(sorted(edges[nxt]))))
                        advanced = True
                        break
                if not advanced:
                    state[node] = DONE
                    path.pop()
                    stack.pop()
        return None
