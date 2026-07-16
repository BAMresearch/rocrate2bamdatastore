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
NEGATIVE_DURATION: typing.Final[str] = "negative_duration"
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
    shared_run_count: int = 1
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
    is_aggregate: bool
    profile: str | None
    n_runs: int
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
        """Raise :class:`PlanError` on any duplicate object code or dangling parent/child link.

        Raises:
            PlanError: If any code appears twice, or any parent/child references a code that no
                object in the plan defines.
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
