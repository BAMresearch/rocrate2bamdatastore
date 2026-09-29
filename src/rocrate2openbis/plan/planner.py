"""Turn a parsed :class:`~rocrate2openbis.crate.model.Crate` into an ``UploadPlan`` — pure, no network.

The planner is where the design-defining behaviour lives: every declared file becomes exactly one
``ENTRY`` keyed by its crate-relative path, and links are authored on one side only (§13.2 /
IMPLEMENTATION_PLAN.md §7). A step's ``parents`` are its input files and its ``children`` are its
outputs; the Snakefile owns the ``children`` links to its scripts. ``mesh.msh`` therefore becomes
one ENTRY that is ``create_mesh``'s child *and* ``run_simulation``'s parent — the chain that the
earlier uploader broke, linked by construction. Every object the crate produces lands in the single
collection named by the caller's ``collection`` argument (IMPLEMENTATION_PLAN.md §13).
"""

import collections
import dataclasses
import logging
import pathlib
import typing

from rocrate2openbis import mapping
from rocrate2openbis.crate import model
from rocrate2openbis.plan import naming, spec
from rocrate2openbis.util import hashing, preview

logger = logging.getLogger(__name__)

_PYTHON_ENCODING: typing.Final[str] = "text/x-python"


@dataclasses.dataclass(frozen=True)
class _FileRecord:
    """One declared file with its resolved on-disk facts."""

    file: model.FileEntity
    source: pathlib.Path
    present: bool
    sha256: str | None
    size: int | None


def build_plan(
    crate: model.Crate, *, space: str, project: str, crate_name: str, collection: str
) -> spec.UploadPlan:
    """Build the full :class:`~rocrate2openbis.plan.spec.UploadPlan` for a crate.

    Args:
        crate: The parsed crate.
        space: Target openBIS space code.
        project: Target openBIS project code.
        crate_name: Display name of the crate input (for the plan header).
        collection: Target openBIS collection name — every object the crate produces lands here.

    Returns:
        A validated plan (``check_integrity`` has already passed).

    Raises:
        spec.PlanError: If the assembled plan has a duplicate code or dangling link.
    """
    coll_code = naming.collection_code(collection)
    records = _hash_files(crate)
    file_records, code_of = _place_files(records, coll_code)

    step_plans, produced_by, consumed_by = _plan_steps(crate, code_of, coll_code)
    file_objects = _build_file_objects(file_records, produced_by, consumed_by, coll_code)
    step_objects = _build_step_objects(step_plans, coll_code)
    warnings = _missing_file_warnings(file_records)

    _link_snakefile_spine(crate, code_of, file_objects)

    plan = _assemble(
        crate=crate,
        space=space,
        project=project,
        crate_name=crate_name,
        collection=coll_code,
        file_objects=file_objects,
        step_objects=step_objects,
        warnings=warnings,
    )
    plan.check_integrity()
    return plan


def _hash_files(crate: model.Crate) -> list[_FileRecord]:
    """Resolve and hash every declared file (a missing file is recorded, not fatal)."""
    records: list[_FileRecord] = []
    for file in crate.files:
        source = crate.root / file.id
        if source.is_file():
            records.append(
                _FileRecord(file, source, True, hashing.sha256_file(source), source.stat().st_size)
            )
        else:
            logger.warning("crate declares %s but it is absent from the archive", file.id)
            records.append(_FileRecord(file, source, False, None, None))
    return records


def _place_files(
    records: list[_FileRecord], collection: str
) -> tuple[dict[str, _FileRecord], dict[str, str]]:
    """Assign one object code per declared file.

    Returns:
        ``(file_records, code_of)`` where ``file_records`` maps object code → :class:`_FileRecord`
        and ``code_of`` maps the file's crate-relative path (``file.id``) → its object code.
    """
    file_records: dict[str, _FileRecord] = {}
    code_of: dict[str, str] = {}
    for record in records:
        code = naming.file_code(collection, record.file.id)
        _assign_code(file_records, code, record)
        code_of[record.file.id] = code
    return file_records, code_of


def _assign_code(file_records: dict[str, _FileRecord], code: str, record: _FileRecord) -> None:
    """Register a file object code, failing loudly if two distinct files would share it.

    Codes are minted from the collection and the file's RO-Crate ``@id`` (its full crate-relative
    path — IMPLEMENTATION_PLAN.md §13.2), so files that share a leaf filename but live in different
    directories mint distinct codes. The ``@id`` is unique within a crate, but two distinct ones can
    still *sanitize* to the same string (e.g. ``a/b.json`` and ``a_b.json``); silently overwriting
    would drop a file's dataset and reroute its provenance links *before* ``check_integrity`` could
    notice, so we raise instead.
    """
    existing = file_records.get(code)
    if existing is not None:
        raise spec.PlanError(
            f"file code collision: {code!r} maps to two distinct files "
            f"({existing.file.id!r} vs {record.file.id!r}); sanitized ids collide"
        )
    file_records[code] = record


@dataclasses.dataclass
class _StepPlan:
    """A step's resolved links, before its properties are rendered."""

    step: model.Step
    code: str
    parents: tuple[str, ...]
    children: tuple[str, ...]


def _plan_steps(
    crate: model.Crate, code_of: dict[str, str], collection: str
) -> tuple[list[_StepPlan], dict[str, list[str]], dict[str, list[str]]]:
    """Resolve every step's file links, and record which steps produce/consume each file.

    Links are only ever authored where the ``CreateAction`` declares them: a step's parents are the
    files it consumes (``object``) and its children the files it produces (``result``). The
    synthetic wrapper step declares neither, so it is uploaded with no parent/child links at all.
    """
    step_plans: list[_StepPlan] = []
    produced_by: dict[str, list[str]] = collections.defaultdict(list)
    consumed_by: dict[str, list[str]] = collections.defaultdict(list)

    for step in crate.steps:
        code = naming.step_code(collection, step.id)
        if step.is_synthetic:
            step_plans.append(_StepPlan(step, code, parents=(), children=()))
            continue
        parents = tuple(code_of[p] for p in step.inputs if p in code_of)
        children = tuple(code_of[o] for o in step.outputs if o in code_of)
        for child in children:
            produced_by[child].append(code)
        for parent in parents:
            consumed_by[parent].append(code)
        step_plans.append(_StepPlan(step, code, parents, children))

    return step_plans, produced_by, consumed_by


def _build_file_objects(
    file_records: dict[str, _FileRecord],
    produced_by: dict[str, list[str]],
    consumed_by: dict[str, list[str]],
    collection: str,
) -> dict[str, spec.ObjectSpec]:
    """Build the file ENTRY objects."""
    objects: dict[str, spec.ObjectSpec] = {}
    for code, rep in file_records.items():
        preview_text = (
            preview.preview(rep.source, rep.file.encoding_format) if rep.present else None
        )
        properties = mapping.entry_properties(
            name=rep.file.id,
            sha256=rep.sha256,
            size=rep.size,
            encoding_format=rep.file.encoding_format,
            preview=preview_text,
            produced_by=sorted(set(produced_by.get(code, []))),
            consumed_by=sorted(set(consumed_by.get(code, []))),
        )
        dataset = (
            spec.DatasetSpec(
                kind=mapping.RAW_DATA,
                source=rep.source,
                relpath=rep.file.id,
                size=rep.size,
                sha256=rep.sha256,
            )
            if rep.present
            else None
        )
        objects[code] = spec.ObjectSpec(
            code=code,
            object_type=mapping.ENTRY_TYPE,
            collection=collection,
            name=rep.file.id,
            kind=spec.FILE_KIND,
            properties=properties,
            dataset=dataset,
            has_preview=preview_text is not None,
        )
    return objects


def _build_step_objects(step_plans: list[_StepPlan], collection: str) -> dict[str, spec.ObjectSpec]:
    """Build the step EXPERIMENTAL_STEP objects."""
    objects: dict[str, spec.ObjectSpec] = {}
    for plan in step_plans:
        step = plan.step
        properties = mapping.step_properties(
            name=step.raw_name,
            start_time=step.start_time,
            end_time=step.end_time,
            tools=[(t.name, t.version) for t in step.tools],
            action_id=step.id,
        )
        objects[plan.code] = spec.ObjectSpec(
            code=plan.code,
            object_type=mapping.STEP_TYPE,
            collection=collection,
            name=step.raw_name,
            kind=spec.STEP_KIND,
            properties=properties,
            parents=plan.parents,
            children=plan.children,
            job_id=step.job_id,
            synthetic=step.is_synthetic,
        )
    return objects


def _missing_file_warnings(file_records: dict[str, _FileRecord]) -> list[spec.PlanWarning]:
    """One warning per file declared in the crate but absent from the archive."""
    warnings: list[spec.PlanWarning] = []
    for code, rep in file_records.items():
        if not rep.present:
            warnings.append(
                spec.PlanWarning(
                    kind=spec.MISSING_FILE,
                    message=f"{rep.file.id} is declared but absent",
                    object_code=code,
                )
            )
    return warnings


def _link_snakefile_spine(
    crate: model.Crate,
    code_of: dict[str, str],
    file_objects: dict[str, spec.ObjectSpec],
) -> None:
    """Author the Snakefile → script ``children`` links (the definitional spine, §7).

    The Snakefile is identified structurally as the crate's ``mainEntity``; scripts are Python-source
    files that are not that main entity.
    """
    snakefile_code = code_of.get(crate.main_entity) if crate.main_entity else None
    script_codes = {
        code_of[file.id]
        for file in crate.files
        if file.encoding_format == _PYTHON_ENCODING and file.id != crate.main_entity
    }

    if snakefile_code is None or snakefile_code not in file_objects:
        return
    file_objects[snakefile_code].children = tuple(sorted(script_codes))


def _assemble(
    *,
    crate: model.Crate,
    space: str,
    project: str,
    crate_name: str,
    collection: str,
    file_objects: dict[str, spec.ObjectSpec],
    step_objects: dict[str, spec.ObjectSpec],
    warnings: list[spec.PlanWarning],
) -> spec.UploadPlan:
    """Lay every object out into the single named collection."""
    files = sorted(file_objects.values(), key=lambda o: o.code)
    steps = [step_objects[naming.step_code(collection, s.id)] for s in crate.steps]
    collection_spec = spec.CollectionSpec(
        code=collection, collection_type=mapping.COLLECTION_TYPE, objects=[*files, *steps]
    )

    return spec.UploadPlan(
        space=space,
        project=project,
        crate_name=crate_name,
        profile=crate.profile,
        collections=[collection_spec],
        warnings=warnings,
    )
