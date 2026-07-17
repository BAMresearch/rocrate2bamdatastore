"""Write an :class:`~rocrate2openbis.plan.spec.UploadPlan` to openBIS through a `Backend`.

The executor is the *only* stateful, order-sensitive part of the write side; every guarantee it
provides comes straight from IMPLEMENTATION_PLAN.md §8:

- **Get-or-create by deterministic code** → re-running the same command is a no-op, and a crash
  mid-upload resumes (runs already written are found and skipped).
- **Create the object first, attach its dataset second** → a failed upload (the likeliest failure)
  leaves the provenance graph intact; the rerun retries only the dataset.
- **Links are set in a second pass**, after every object exists, so no link can dangle; and only the
  side the plan authored is written (never both), so pybis issues no conflicting updates.
- **`continue_on_error`** (default on) → one corrupt collection does not kill the rest; the run
  still exits non-zero.
- **The session is refreshed between collections** so a long upload does not expire mid-way.
"""

import dataclasses
import logging
import typing

from rocrate2openbis import mapping
from rocrate2openbis.backend.base import Backend
from rocrate2openbis.plan import spec

logger = logging.getLogger(__name__)


def _describe(exc: BaseException) -> str:
    """Render an exception with its type, so a bare ``KeyError('...')`` is not mistaken for a value.

    pybis surfaces several failures as exceptions whose ``str`` is only the offending identifier
    (e.g. a missing collection); the type name is what makes the message diagnosable.
    """
    return f"{type(exc).__name__}: {exc}"


@dataclasses.dataclass
class ExecutionResult:
    """A tally of what the executor did, plus any per-collection failures."""

    created_objects: int = 0
    skipped_objects: int = 0
    created_collections: int = 0
    attached_datasets: int = 0
    skipped_datasets: int = 0
    linked_objects: int = 0
    failures: list[tuple[str, str]] = dataclasses.field(default_factory=list)

    @property
    def ok(self) -> bool:
        """Whether every collection was written without error."""
        return not self.failures


def execute(
    plan: spec.UploadPlan, backend: Backend, *, continue_on_error: bool = True
) -> ExecutionResult:
    """Write ``plan`` to openBIS through ``backend`` and return what happened.

    The plan is assumed already integrity-checked (the planner does this). ``preflight`` should have
    been run by the caller before this point.

    Args:
        plan: The upload plan to realise.
        backend: The openBIS backend (or a stand-in) to write through.
        continue_on_error: If ``True`` (default), a failing collection is recorded and the rest
            proceed; if ``False``, the first failure propagates.

    Returns:
        An :class:`ExecutionResult`; ``result.ok`` is ``False`` if any collection failed.
    """
    result = ExecutionResult()
    backend.get_or_create_project(plan.space, plan.project)

    for index, collection in enumerate(plan.collections):
        if index > 0:
            backend.refresh_session()  # a long multi-collection upload can outlive a session (§8)
        try:
            _write_collection(plan, collection, backend, result)
        except Exception as exc:  # noqa: BLE001 — collect and continue, or re-raise below
            if not continue_on_error:
                raise
            logger.error("collection %s failed: %s", collection.code, _describe(exc))
            logger.debug("traceback for collection %s", collection.code, exc_info=True)
            result.failures.append((collection.code, _describe(exc)))

    # The linking pass sweeps every object in the plan and is the longest unbroken network
    # sequence, so refresh once more before it so it cannot expire mid-way (§8).
    backend.refresh_session()
    _link_objects(plan, backend, result, continue_on_error=continue_on_error)
    return result


def _write_collection(
    plan: spec.UploadPlan,
    collection: spec.CollectionSpec,
    backend: Backend,
    result: ExecutionResult,
) -> None:
    """Create one collection and every object (with its dataset) in it."""
    if backend.get_or_create_collection(
        plan.space, plan.project, collection.code, collection.collection_type
    ):
        result.created_collections += 1

    for obj in collection.objects:
        _write_object(plan, collection, obj, backend, result)


def _write_object(
    plan: spec.UploadPlan,
    collection: spec.CollectionSpec,
    obj: spec.ObjectSpec,
    backend: Backend,
    result: ExecutionResult,
) -> None:
    """Get-or-create one object, then attach its dataset if it does not already have one."""
    if backend.object_exists(plan.space, plan.project, obj.code):
        result.skipped_objects += 1
    else:
        backend.create_object(
            plan.space, plan.project, collection.code, obj.code, obj.object_type, obj.properties
        )
        result.created_objects += 1

    if obj.dataset is None:
        return
    if backend.object_has_dataset(plan.space, plan.project, obj.code, obj.dataset.kind):
        result.skipped_datasets += 1
    else:
        # Object exists before this point, so a failed upload leaves the graph intact (§8).
        backend.attach_dataset(
            plan.space, plan.project, obj.code, obj.dataset.kind, obj.dataset.source
        )
        result.attached_datasets += 1


def _link_objects(
    plan: spec.UploadPlan, backend: Backend, result: ExecutionResult, *, continue_on_error: bool
) -> None:
    """Second pass: apply parent/child links now that every object exists.

    Each edge was authored on exactly one side by the planner, so applying every object's stored
    ``parents`` and ``children`` writes each edge once. Endpoints are existence-checked so a partial
    failure earlier cannot produce a dangling write.
    """
    for obj in plan.all_objects():
        if not (obj.parents or obj.children):
            continue
        if not backend.object_exists(plan.space, plan.project, obj.code):
            continue  # its collection failed; nothing to link from
        try:
            parents = [p for p in obj.parents if backend.object_exists(plan.space, plan.project, p)]
            children = [
                c for c in obj.children if backend.object_exists(plan.space, plan.project, c)
            ]
            if parents:
                backend.set_parents(plan.space, plan.project, obj.code, parents)
            if children:
                backend.set_children(plan.space, plan.project, obj.code, children)
            if parents or children:
                result.linked_objects += 1
        except Exception as exc:  # noqa: BLE001 — link failures should not abort the whole upload
            if not continue_on_error:
                raise
            logger.error("linking %s failed: %s", obj.code, _describe(exc))
            logger.debug("traceback for linking %s", obj.code, exc_info=True)
            result.failures.append((obj.code, f"link: {_describe(exc)}"))
