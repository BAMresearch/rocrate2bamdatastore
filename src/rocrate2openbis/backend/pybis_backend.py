"""The one module that imports ``pybis`` — a :class:`~rocrate2openbis.backend.base.Backend` over openBIS.

The offline test suite never imports this module (it uses
:class:`~rocrate2openbis.backend.fake_backend.FakeBackend`), which is what keeps the suite free of a
server and of ``pybis`` (IMPLEMENTATION_PLAN.md §10). This is therefore the module to **verify
against the live instance** in the Phase 2 smoke run — object identifiers, the dataset-attach call,
and the property-assignment introspection are the parts most likely to need a small adjustment for a
given openBIS version.
"""

import logging
import pathlib
import typing

from pybis import Openbis

from rocrate2openbis import mapping
from rocrate2openbis.backend import base

logger = logging.getLogger(__name__)


def _ident(space: str, project: str, code: str) -> str:
    """The project-level sample identifier openBIS assigns on this instance (``/space/project/code``).

    Samples created under a collection inherit that collection's project, so the instance stores
    them with a project-level identifier — not ``/space/code``. Addressing them any other way yields
    "no such sample found".
    """
    return f"/{space}/{project}/{code}"


class PybisBackend(base.Backend):
    """A :class:`~rocrate2openbis.backend.base.Backend` backed by a live openBIS via ``pybis``.

    Subclasses the Protocol explicitly (the fake backend relies on structural typing) so a missing
    or mis-typed method is caught at class-definition time rather than at first live call.

    Args:
        url: The openBIS instance URL (e.g. ``https://playground.datastore.bam.de/``).
        verify_certificates: Whether to verify the TLS certificate (default ``True``).
    """

    def __init__(self, url: str, *, verify_certificates: bool = True) -> None:
        self.url = url
        self._openbis = Openbis(url, verify_certificates=verify_certificates, use_cache=False)
        self._username: str | None = None
        self._password: str | None = None

    # --- session ----------------------------------------------------------------------------
    def login(self, username: str, password: str) -> None:
        """Log in and keep the credentials so the session can be refreshed mid-upload."""
        self._openbis.login(username, password, save_token=True)
        self._username, self._password = username, password

    def logout(self) -> None:
        """Log out, ignoring errors (best-effort cleanup)."""
        try:
            self._openbis.logout()
        except Exception as exc:  # noqa: BLE001 — logout failures are not actionable
            logger.warning("logout failed: %s", exc)

    def refresh_session(self) -> None:
        if self._openbis.is_session_active():
            return
        if self._username is None or self._password is None:
            logger.warning("session expired and no stored credentials to renew it")
            return
        logger.info("openBIS session expired; re-logging in")
        self._openbis.login(self._username, self._password, save_token=True)

    # --- introspection ----------------------------------------------------------------------
    def object_type_exists(self, type_code: str) -> bool:
        try:
            self._openbis.get_object_type(type_code)
        except ValueError:
            return False
        return True

    def assigned_property_codes(self, type_code: str) -> set[str]:
        try:
            assignments = self._openbis.get_object_type(type_code).get_property_assignments()
            frame = assignments.df
        except Exception as exc:  # noqa: BLE001 — introspection format varies across versions
            # On failure we return nothing, which surfaces to the user as a preflight "property not
            # assigned" error — a lead worth checking against the live instance if it looks wrong.
            logger.warning("could not read property assignments for %s: %s", type_code, exc)
            return set()
        for column in ("code", "propertyType", "permId", "label"):
            if column in frame.columns:
                return {str(value) for value in frame[column].tolist()}
        return set()

    # --- structure --------------------------------------------------------------------------
    def get_or_create_project(self, space: str, project: str) -> bool:
        identifier = f"/{space}/{project}"
        try:
            self._openbis.get_project(identifier)
            return False
        except ValueError:
            self._openbis.new_project(space=space, code=project).save()
            return True

    def get_or_create_collection(
        self, space: str, project: str, collection_code: str, collection_type: str
    ) -> bool:
        identifier = f"/{space}/{project}/{collection_code}"
        try:
            self._openbis.get_experiment(identifier)
            return False
        except ValueError:
            self._openbis.new_experiment(
                type=collection_type, code=collection_code, project=f"/{space}/{project}"
            ).save()
            return True

    # --- objects ----------------------------------------------------------------------------
    def object_exists(self, space: str, project: str, code: str) -> bool:
        try:
            self._openbis.get_sample(_ident(space, project, code))
        except ValueError:
            return False
        return True

    def create_object(
        self,
        space: str,
        project: str,
        collection_code: str,
        code: str,
        type_code: str,
        properties: dict[str, str],
    ) -> None:
        self._openbis.new_sample(
            type=type_code,
            space=space,
            experiment=f"/{space}/{project}/{collection_code}",
            code=code,
            props=mapping.to_backend_properties(properties),
        ).save()

    def set_parents(
        self, space: str, project: str, code: str, parent_codes: typing.Sequence[str]
    ) -> None:
        sample = self._openbis.get_sample(_ident(space, project, code))
        sample.parents = [_ident(space, project, parent) for parent in parent_codes]
        sample.save()

    def set_children(
        self, space: str, project: str, code: str, child_codes: typing.Sequence[str]
    ) -> None:
        sample = self._openbis.get_sample(_ident(space, project, code))
        sample.children = [_ident(space, project, child) for child in child_codes]
        sample.save()

    # --- datasets ---------------------------------------------------------------------------
    def object_has_dataset(self, space: str, project: str, code: str, dataset_type: str) -> bool:
        sample = self._openbis.get_sample(_ident(space, project, code), withDataSetIds=True)
        datasets = sample.get_datasets(type=dataset_type)
        return len(datasets) > 0

    def attach_dataset(
        self, space: str, project: str, code: str, dataset_type: str, source: pathlib.Path
    ) -> None:
        self._openbis.new_dataset(
            type=dataset_type, sample=_ident(space, project, code), files=[str(source)]
        ).save()
