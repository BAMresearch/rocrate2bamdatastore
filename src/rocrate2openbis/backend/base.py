"""The ``Backend`` Protocol — the one seam the executor writes through.

Every method is expressed in openBIS domain terms (space / project / collection / object / dataset),
never in pybis terms, so the executor is backend-agnostic and the whole suite runs against
:class:`~rocrate2openbis.backend.fake_backend.FakeBackend`. Object codes are unique per *space*
(IMPLEMENTATION_PLAN.md §8), so an object is addressed by ``(space, code)``.

The structural methods (``get_or_create_*``) are **get-or-create**: calling them twice is a no-op
the second time. That, plus deterministic codes, is what makes a re-run resume rather than duplicate.
"""

import pathlib
import typing


@typing.runtime_checkable
class Backend(typing.Protocol):
    """What the executor needs of an openBIS instance (or a stand-in)."""

    # --- introspection, for preflight -------------------------------------------------------
    def object_type_exists(self, type_code: str) -> bool:
        """Whether an object (sample) type with this code exists on the instance."""
        ...

    def assigned_property_codes(self, type_code: str) -> set[str]:
        """The property codes assigned to an object type (normalised upper-case, no leading ``$``)."""
        ...

    # --- structure (get-or-create) ----------------------------------------------------------
    def get_or_create_project(self, space: str, project: str) -> bool:
        """Ensure ``/space/project`` exists. Returns ``True`` iff it was created now."""
        ...

    def get_or_create_collection(
        self, space: str, project: str, collection_code: str, collection_type: str
    ) -> bool:
        """Ensure ``/space/project/collection`` exists. Returns ``True`` iff created now."""
        ...

    # --- objects ----------------------------------------------------------------------------
    # An object is addressed by ``(space, project, code)``: this openBIS instance creates
    # project-level samples, so the identifier is ``/space/project/code``. Codes are still unique
    # per space (§8); the project is part of the identifier the instance actually stores.
    def object_exists(self, space: str, project: str, code: str) -> bool:
        """Whether an object with this code already exists (exact identifier fetch)."""
        ...

    def create_object(
        self,
        space: str,
        project: str,
        collection_code: str,
        code: str,
        type_code: str,
        properties: dict[str, str],
    ) -> None:
        """Create one object of ``type_code`` with ``code`` and ``properties`` in the collection."""
        ...

    def set_parents(
        self, space: str, project: str, code: str, parent_codes: typing.Sequence[str]
    ) -> None:
        """Set an object's parents to exactly ``parent_codes`` (identified by code)."""
        ...

    def set_children(
        self, space: str, project: str, code: str, child_codes: typing.Sequence[str]
    ) -> None:
        """Set an object's children to exactly ``child_codes``."""
        ...

    # --- datasets ---------------------------------------------------------------------------
    def object_has_dataset(self, space: str, project: str, code: str, dataset_type: str) -> bool:
        """Whether the object already carries a dataset of ``dataset_type`` (resume idempotency)."""
        ...

    def attach_dataset(
        self, space: str, project: str, code: str, dataset_type: str, source: pathlib.Path
    ) -> None:
        """Attach the file at ``source`` to the object as a dataset of ``dataset_type``."""
        ...

    # --- session ----------------------------------------------------------------------------
    def refresh_session(self) -> None:
        """Renew the login so a long multi-run upload does not expire mid-way (§8)."""
        ...
