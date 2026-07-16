"""Turn a parsed :class:`~rocrate2openbis.crate.model.Crate` into an ``UploadPlan`` — pure, no network.

The planner is where the two design-defining behaviours live:

- **Content dedup (IMPLEMENTATION_PLAN.md §6).** Every file is hashed; a content that appears in more
  than one run becomes a single ENTRY in ``WORKFLOW`` linked to every step that uses it, while a
  content unique to one run stays in that run. Applied uniformly, with no special-casing — so
  ``create_mesh.py`` is hoisted once and ``mesh.msh`` stays per-run.
- **Links authored on one side only (§7).** A step's ``parents`` are its input files and its
  ``children`` are its outputs; the Snakefile owns the ``children`` links to its scripts. mesh.msh
  therefore becomes one ENTRY that is ``create_mesh``'s child *and* ``run_simulation``'s parent —
  the chain that the earlier uploader broke, linked by construction.
"""

import collections
import dataclasses
import logging
import pathlib
import typing

from rocrate2openbis import mapping
from rocrate2openbis.crate import model
from rocrate2openbis.plan import naming, spec
from rocrate2openbis.util import hashing, preview, timestamps

logger = logging.getLogger(__name__)

_PYTHON_ENCODING: typing.Final[str] = "text/x-python"


@dataclasses.dataclass(frozen=True)
class _FileRecord:
    """One (run, file) occurrence with its resolved on-disk facts."""

    run_key: str
    file: model.FileEntity
    source: pathlib.Path
    present: bool
    sha256: str | None
    size: int | None


@dataclasses.dataclass
class _FileInfo:
    """Everything needed to emit one file ENTRY, before its step links are known."""

    rep: _FileRecord
    owner_run: str | None  # None ⟺ shared → WORKFLOW
    collection: str
    shared_run_count: int


def build_plan(crate: model.Crate, *, space: str, project: str, crate_name: str) -> spec.UploadPlan:
    """Build the full :class:`~rocrate2openbis.plan.spec.UploadPlan` for a crate.

    Args:
        crate: The parsed crate.
        space: Target openBIS space code.
        project: Target openBIS project code.
        crate_name: Display name of the crate input (for the plan header).

    Returns:
        A validated plan (``check_integrity`` has already passed).

    Raises:
        spec.PlanError: If the assembled plan has a duplicate code or dangling link.
    """
    records = _hash_files(crate)
    file_info, code_of = _dedup_files(records)

    step_plans, produced_by, consumed_by = _plan_steps(crate, code_of)
    file_objects = _build_file_objects(file_info, produced_by, consumed_by)
    step_objects, warnings = _build_step_objects(crate, step_plans)
    warnings.extend(_missing_file_warnings(file_info))

    _link_snakefile_spine(crate, code_of, file_objects)

    plan = _assemble(
        crate=crate,
        space=space,
        project=project,
        crate_name=crate_name,
        file_info=file_info,
        file_objects=file_objects,
        step_objects=step_objects,
        warnings=warnings,
    )
    plan.check_integrity()
    return plan


def _hash_files(crate: model.Crate) -> list[_FileRecord]:
    """Pass 1: resolve and hash every file in every run (missing files are recorded, not fatal)."""
    records: list[_FileRecord] = []
    for run in crate.runs:
        for file in run.files:
            source = run.root / file.id
            if source.is_file():
                records.append(
                    _FileRecord(
                        run.key,
                        file,
                        source,
                        True,
                        hashing.sha256_file(source),
                        source.stat().st_size,
                    )
                )
            else:
                logger.warning(
                    "run %s declares %s but it is absent from the archive", run.key, file.id
                )
                records.append(_FileRecord(run.key, file, source, False, None, None))
    return records


def _dedup_files(
    records: list[_FileRecord],
) -> tuple[dict[str, _FileInfo], dict[tuple[str, str], str]]:
    """Pass 2: group present files by content hash, assign codes, and map every occurrence to one.

    Returns:
        ``(file_info, code_of)`` where ``file_info`` maps object code → :class:`_FileInfo` and
        ``code_of`` maps ``(run_key, crate_path)`` → the object code that will represent it.
    """
    file_info: dict[str, _FileInfo] = {}
    code_of: dict[tuple[str, str], str] = {}

    by_hash: dict[str, list[_FileRecord]] = collections.defaultdict(list)
    for record in records:
        if record.present:
            assert record.sha256 is not None  # present ⟹ hashed
            by_hash[record.sha256].append(record)

    for group in by_hash.values():
        runs_in_group = {r.run_key for r in group}
        shared = len(runs_in_group) > 1
        rep = group[0]
        if shared:
            code = naming.file_code(naming.SHARED_KEY, rep.file.basename)
            info = _FileInfo(rep, None, naming.WORKFLOW_COLLECTION, len(runs_in_group))
        else:
            code = naming.file_code(rep.run_key, rep.file.basename)
            info = _FileInfo(rep, rep.run_key, naming.collection_code(rep.run_key), 1)
        _assign_code(file_info, code, info)
        for record in group:
            code_of[(record.run_key, record.file.id)] = code

    for record in records:
        if not record.present:
            code = naming.file_code(record.run_key, record.file.basename)
            info = _FileInfo(record, record.run_key, naming.collection_code(record.run_key), 1)
            _assign_code(file_info, code, info)
            code_of[(record.run_key, record.file.id)] = code

    return file_info, code_of


def _assign_code(file_info: dict[str, _FileInfo], code: str, info: _FileInfo) -> None:
    """Register a file object code, failing loudly if two distinct files would share it.

    Codes are minted from the run key and the file's *basename* (IMPLEMENTATION_PLAN.md §8), so two
    different-content files that share a basename within one run — or two distinct shared contents
    with the same basename — collide. Silently overwriting would drop a file's dataset and reroute
    its provenance links *before* ``check_integrity`` could notice, so we raise instead.
    """
    existing = file_info.get(code)
    if existing is not None:
        raise spec.PlanError(
            f"file code collision: {code!r} maps to two distinct files "
            f"({existing.rep.file.id} in run {existing.rep.run_key!r} vs "
            f"{info.rep.file.id} in run {info.rep.run_key!r}); basenames collide"
        )
    file_info[code] = info


@dataclasses.dataclass
class _StepPlan:
    """A step's resolved links, before its properties are rendered."""

    run: model.Run
    step: model.Step
    code: str
    parents: tuple[str, ...]
    children: tuple[str, ...]


def _plan_steps(
    crate: model.Crate, code_of: dict[tuple[str, str], str]
) -> tuple[list[_StepPlan], dict[str, list[str]], dict[str, list[str]]]:
    """Resolve every step's file links, and record which steps produce/consume each file.

    The synthetic wrapper step gets no file links; instead its ``children`` are the run's real
    steps, so it parents them (it carries the only trustworthy elapsed time).
    """
    step_plans: list[_StepPlan] = []
    produced_by: dict[str, list[str]] = collections.defaultdict(list)
    consumed_by: dict[str, list[str]] = collections.defaultdict(list)

    for run in crate.runs:
        real_codes = [naming.step_code(run.key, s.name) for s in run.steps if not s.is_synthetic]
        for step in run.steps:
            code = naming.step_code(run.key, step.name)
            if step.is_synthetic:
                step_plans.append(
                    _StepPlan(run, step, code, parents=(), children=tuple(real_codes))
                )
                continue
            parents = tuple(code_of[(run.key, p)] for p in step.inputs if (run.key, p) in code_of)
            children = tuple(code_of[(run.key, o)] for o in step.outputs if (run.key, o) in code_of)
            for child in children:
                produced_by[child].append(code)
            for parent in parents:
                consumed_by[parent].append(code)
            step_plans.append(_StepPlan(run, step, code, parents, children))

    return step_plans, produced_by, consumed_by


def _build_file_objects(
    file_info: dict[str, _FileInfo],
    produced_by: dict[str, list[str]],
    consumed_by: dict[str, list[str]],
) -> dict[str, spec.ObjectSpec]:
    """Build the file ENTRY objects, deferring collection layout to :func:`_assemble`."""
    objects: dict[str, spec.ObjectSpec] = {}
    for code, info in file_info.items():
        rep = info.rep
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
            shared_run_count=info.shared_run_count,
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
            collection=info.collection,
            name=rep.file.id,
            kind=spec.FILE_KIND,
            properties=properties,
            dataset=dataset,
            shared_run_count=info.shared_run_count,
            has_preview=preview_text is not None,
        )
    return objects


def _build_step_objects(
    crate: model.Crate, step_plans: list[_StepPlan]
) -> tuple[dict[str, spec.ObjectSpec], list[spec.PlanWarning]]:
    """Build the step EXPERIMENTAL_STEP objects and collect their negative-duration warnings."""
    objects: dict[str, spec.ObjectSpec] = {}
    warnings: list[spec.PlanWarning] = []
    for plan in step_plans:
        step = plan.step
        negative = _is_negative_duration(step)
        if negative:
            warnings.append(
                spec.PlanWarning(
                    kind=spec.NEGATIVE_DURATION,
                    message=f"{plan.code}: end_date precedes start_date (upstream bug)",
                    object_code=plan.code,
                )
            )
        properties = mapping.step_properties(
            rule_name=step.name,
            start_time=step.start_time,
            end_time=step.end_time,
            tools=[(t.name, t.version) for t in step.tools],
            action_id=step.id,
            negative_duration=negative,
        )
        objects[plan.code] = spec.ObjectSpec(
            code=plan.code,
            object_type=mapping.STEP_TYPE,
            collection=naming.collection_code(plan.run.key),
            name=step.name,
            kind=spec.STEP_KIND,
            properties=properties,
            parents=plan.parents,
            children=plan.children,
            job_id=step.job_id,
            synthetic=step.is_synthetic,
        )
    return objects, warnings


def _is_negative_duration(step: model.Step) -> bool:
    """Whether a real step's end precedes its start (the inverted-timestamp bug)."""
    if step.is_synthetic:
        return False
    start = timestamps.parse_naive(step.start_time)
    end = timestamps.parse_naive(step.end_time)
    return start is not None and end is not None and end < start


def _missing_file_warnings(file_info: dict[str, _FileInfo]) -> list[spec.PlanWarning]:
    """One warning per file declared in the crate but absent from the archive."""
    warnings: list[spec.PlanWarning] = []
    for code, info in file_info.items():
        if not info.rep.present:
            warnings.append(
                spec.PlanWarning(
                    kind=spec.MISSING_FILE,
                    message=f"{info.rep.file.id} (run {info.rep.run_key}) is declared but absent",
                    object_code=code,
                )
            )
    return warnings


def _link_snakefile_spine(
    crate: model.Crate,
    code_of: dict[tuple[str, str], str],
    file_objects: dict[str, spec.ObjectSpec],
) -> None:
    """Author the Snakefile → script ``children`` links (the definitional spine, §6).

    The Snakefile is identified structurally as each run's ``mainEntity``; scripts are Python-source
    files that are not that main entity. Both are content-deduped into ``WORKFLOW`` beforehand, so
    this links the single shared Snakefile ENTRY to the single shared script ENTRYs.
    """
    snakefile_code: str | None = None
    script_codes: set[str] = set()
    for run in crate.runs:
        if run.main_entity and (run.key, run.main_entity) in code_of:
            snakefile_code = code_of[(run.key, run.main_entity)]
        for file in run.files:
            if file.encoding_format == _PYTHON_ENCODING and file.id != run.main_entity:
                script_codes.add(code_of[(run.key, file.id)])

    if snakefile_code is None or snakefile_code not in file_objects:
        return
    file_objects[snakefile_code].children = tuple(sorted(script_codes))


def _assemble(
    *,
    crate: model.Crate,
    space: str,
    project: str,
    crate_name: str,
    file_info: dict[str, _FileInfo],
    file_objects: dict[str, spec.ObjectSpec],
    step_objects: dict[str, spec.ObjectSpec],
    warnings: list[spec.PlanWarning],
) -> spec.UploadPlan:
    """Lay the objects out into collections: ``WORKFLOW`` first, then one per run."""
    workflow_files = [file_objects[c] for c, i in file_info.items() if i.owner_run is None]
    run_files: dict[str, list[spec.ObjectSpec]] = collections.defaultdict(list)
    for code, info in file_info.items():
        if info.owner_run is not None:
            run_files[info.owner_run].append(file_objects[code])

    collection_specs: list[spec.CollectionSpec] = []
    if workflow_files:
        collection_specs.append(
            spec.CollectionSpec(
                code=naming.WORKFLOW_COLLECTION,
                collection_type=mapping.COLLECTION_TYPE,
                objects=sorted(workflow_files, key=lambda o: o.code),
            )
        )
    for run in crate.runs:
        files = sorted(run_files.get(run.key, []), key=lambda o: o.code)
        steps = [step_objects[naming.step_code(run.key, s.name)] for s in run.steps]
        collection_specs.append(
            spec.CollectionSpec(
                code=naming.collection_code(run.key),
                collection_type=mapping.COLLECTION_TYPE,
                objects=[*files, *steps],
            )
        )

    return spec.UploadPlan(
        space=space,
        project=project,
        crate_name=crate_name,
        is_aggregate=crate.is_aggregate,
        profile=crate.profile,
        n_runs=len(crate.runs),
        collections=collection_specs,
        warnings=warnings,
    )
