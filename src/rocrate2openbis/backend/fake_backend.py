"""In-memory :class:`~rocrate2openbis.backend.base.Backend` for the offline test suite.

It records everything the executor does — objects, collections, datasets, links, session refreshes —
so tests can assert on the resulting graph and on idempotency (a second run creates nothing). It
imports no ``pybis`` and touches no network.
"""

import dataclasses
import pathlib
import typing


@dataclasses.dataclass
class FakeObject:
    """One object recorded in the fake store."""

    code: str
    type_code: str
    collection: str
    properties: dict[str, str]
    parents: tuple[str, ...] = ()
    children: tuple[str, ...] = ()
    dataset_types: set[str] = dataclasses.field(default_factory=set)


class FakeBackend:
    """A minimal, fully in-memory openBIS stand-in.

    Args:
        object_types: Object type code → the property codes assigned to it. Defaults to a datamodel
            in which ``ENTRY`` and ``EXPERIMENTAL_STEP`` exist with the properties the mapping uses,
            so :func:`~rocrate2openbis.mapping.preflight` passes. Pass a trimmed dict to simulate a
            datamodel mismatch.
    """

    def __init__(self, object_types: dict[str, set[str]] | None = None) -> None:
        self.object_types: dict[str, set[str]] = (
            object_types if object_types is not None else _DEFAULT_TYPES()
        )
        self.projects: set[str] = set()
        self.collections: set[str] = set()
        self.objects: dict[tuple[str, str], FakeObject] = {}
        self.attached_files: list[tuple[str, str, pathlib.Path]] = []
        self.session_refreshes: int = 0

    # --- introspection ----------------------------------------------------------------------
    def object_type_exists(self, type_code: str) -> bool:
        return type_code in self.object_types

    def assigned_property_codes(self, type_code: str) -> set[str]:
        return set(self.object_types.get(type_code, set()))

    # --- structure --------------------------------------------------------------------------
    def get_or_create_project(self, space: str, project: str) -> bool:
        key = f"/{space}/{project}"
        if key in self.projects:
            return False
        self.projects.add(key)
        return True

    def get_or_create_collection(
        self, space: str, project: str, collection_code: str, collection_type: str
    ) -> bool:
        key = f"/{space}/{project}/{collection_code}"
        if key in self.collections:
            return False
        self.collections.add(key)
        return True

    # --- objects ----------------------------------------------------------------------------
    # Keyed by ``(space, code)``: codes are unique per space (§8), so the project is accepted to
    # match the Protocol (and the project-level pybis backend) but is not needed to disambiguate.
    def object_exists(self, space: str, project: str, code: str) -> bool:
        return (space, code) in self.objects

    def create_object(
        self,
        space: str,
        project: str,
        collection_code: str,
        code: str,
        type_code: str,
        properties: dict[str, str],
    ) -> None:
        if (space, code) in self.objects:
            raise ValueError(f"object already exists: /{space}/{code}")
        self.objects[(space, code)] = FakeObject(
            code=code,
            type_code=type_code,
            collection=collection_code,
            properties=dict(properties),
        )

    def set_parents(
        self, space: str, project: str, code: str, parent_codes: typing.Sequence[str]
    ) -> None:
        self.objects[(space, code)].parents = tuple(parent_codes)

    def set_children(
        self, space: str, project: str, code: str, child_codes: typing.Sequence[str]
    ) -> None:
        self.objects[(space, code)].children = tuple(child_codes)

    # --- datasets ---------------------------------------------------------------------------
    def object_has_dataset(self, space: str, project: str, code: str, dataset_type: str) -> bool:
        obj = self.objects.get((space, code))
        return obj is not None and dataset_type in obj.dataset_types

    def attach_dataset(
        self, space: str, project: str, code: str, dataset_type: str, source: pathlib.Path
    ) -> None:
        self.objects[(space, code)].dataset_types.add(dataset_type)
        self.attached_files.append((code, dataset_type, source))

    # --- session ----------------------------------------------------------------------------
    def refresh_session(self) -> None:
        self.session_refreshes += 1

    # --- test helpers -----------------------------------------------------------------------
    def object(self, space: str, code: str) -> FakeObject:
        """Fetch a recorded object (raises ``KeyError`` if absent)."""
        return self.objects[(space, code)]


def _DEFAULT_TYPES() -> dict[str, set[str]]:
    """The datamodel the prototype targets, so preflight passes by default."""
    return {
        "ENTRY": {"NAME", "DOCUMENT", "SHOW_IN_PROJECT_OVERVIEW"},
        "EXPERIMENTAL_STEP": {"NAME", "START_DATE", "END_DATE", "FINISHED_FLAG", "NOTES"},
    }
