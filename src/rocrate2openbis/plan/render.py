"""Render an ``UploadPlan`` to text (the ``--dry-run`` output) or JSON (``--dry-run --json``).

The JSON form is the machine-readable plan the offline test suite asserts on. It deliberately omits
the dataset's on-disk ``source`` path, which points into a temporary directory and is therefore
non-deterministic — everything else in the plan is a pure function of the crate.
"""

import json
import typing

from rocrate2openbis import mapping
from rocrate2openbis.plan import spec


def _human_size(num_bytes: int) -> str:
    """Format a byte count as a short human-readable string (``2.1 kB``)."""
    size = float(num_bytes)
    for unit in ("B", "kB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def _counts(plan: spec.UploadPlan) -> dict[str, int]:
    """Compute the summary object/dataset counts once."""
    objects = list(plan.all_objects())
    return {
        "collections": len(plan.collections),
        "objects": len(objects),
        "entries": sum(1 for o in objects if o.kind == spec.FILE_KIND),
        "steps": sum(1 for o in objects if o.kind == spec.STEP_KIND),
        "datasets": sum(1 for _ in plan.datasets()),
        "total_bytes": plan.total_bytes(),
    }


def _dataset_to_dict(dataset: spec.DatasetSpec) -> dict[str, typing.Any]:
    """Serialise a dataset, omitting the non-deterministic on-disk source path."""
    return {
        "kind": dataset.kind,
        "relpath": dataset.relpath,
        "size": dataset.size,
        "sha256": dataset.sha256,
    }


def _object_to_dict(obj: spec.ObjectSpec) -> dict[str, typing.Any]:
    """Serialise one object spec to a plain, JSON-safe dict."""
    return {
        "code": obj.code,
        "object_type": obj.object_type,
        "kind": obj.kind,
        "collection": obj.collection,
        "name": obj.name,
        "properties": dict(obj.properties),
        "parents": list(obj.parents),
        "children": list(obj.children),
        "dataset": _dataset_to_dict(obj.dataset) if obj.dataset else None,
        "job_id": obj.job_id,
        "synthetic": obj.synthetic,
        "has_preview": obj.has_preview,
    }


def plan_to_dict(plan: spec.UploadPlan) -> dict[str, typing.Any]:
    """Serialise the whole plan to a plain, deterministic dict (the ``--json`` payload)."""
    return {
        "crate": {"name": plan.crate_name, "profile": plan.profile},
        "target": {"space": plan.space, "project": plan.project},
        "summary": _counts(plan),
        "warnings": {
            "counts": plan.warning_counts(),
            "items": [
                {"kind": w.kind, "message": w.message, "object_code": w.object_code}
                for w in plan.warnings
            ],
        },
        "collections": [
            {
                "code": collection.code,
                "type": collection.collection_type,
                "objects": [_object_to_dict(o) for o in collection.objects],
            }
            for collection in plan.collections
        ],
    }


def render_json(plan: spec.UploadPlan) -> str:
    """Return the plan as an indented, key-sorted JSON string."""
    return json.dumps(plan_to_dict(plan), indent=2, sort_keys=True, ensure_ascii=False)


def render_text(plan: spec.UploadPlan) -> str:
    """Return the human-readable ``--dry-run`` rendering of the plan."""
    lines: list[str] = []

    profile = f" ({plan.profile})" if plan.profile else ""
    lines.append(f"Crate:   {plan.crate_name}{profile}")
    lines.append(f"Target:  /{plan.space}/{plan.project}")

    for collection in plan.collections:
        lines.append("")
        lines.append(f"COLLECTION /{plan.space}/{plan.project}/{collection.code}    [CREATE]")
        for obj in collection.objects:
            if obj.kind == spec.FILE_KIND:
                lines.extend(_render_file(obj))
            else:
                lines.extend(_render_step(obj))

    lines.append("")
    lines.extend(_render_summary(plan))
    return "\n".join(lines)


def _render_file(obj: spec.ObjectSpec) -> list[str]:
    """Render one file ENTRY block."""
    size = _human_size(obj.dataset.size) if obj.dataset else "—"
    dataset = f"+{obj.dataset.kind}" if obj.dataset else "MISSING (no dataset)"
    suffix = "  [preview]" if obj.has_preview else ""
    lines = [f"  {obj.object_type}  {obj.code:32} {obj.name:34} {size:>9}  {dataset}{suffix}"]
    if obj.children:
        lines.append(f"           children → {', '.join(obj.children)}")
    return lines


def _render_step(obj: spec.ObjectSpec) -> list[str]:
    """Render one EXPERIMENTAL_STEP block."""
    tag = "[synthetic wrapper]" if obj.synthetic else f"[job {obj.job_id}]"
    lines = [f"  {obj.object_type}  {obj.code:34} {obj.name:18} {tag}"]
    if obj.parents:
        lines.append(f"           parents  ← {', '.join(obj.parents)}")
    if obj.children:
        lines.append(f"           children → {', '.join(obj.children)}")
    # Only properties actually present are shown. A step whose crate declares no times gets no
    # date property at all rather than an empty one (§17.7), and printing a bare "start_date"
    # label would misrepresent that as a blank value sent to openBIS.
    shown = [
        f"{prop} {obj.properties[prop]}"
        for prop in ("start_date", "end_date", "finished_flag")
        if prop in obj.properties
    ]
    if shown:
        lines.append("           " + "   ".join(shown))
    return lines


def _render_summary(plan: spec.UploadPlan) -> list[str]:
    """Render the trailing SUMMARY and WARNINGS block."""
    counts = _counts(plan)
    lines = [
        f"SUMMARY   {counts['collections']} collections · {counts['objects']} objects "
        f"({counts['entries']} {mapping.ENTRY_TYPE}, {counts['steps']} {mapping.STEP_TYPE}) · "
        f"{counts['datasets']} datasets · ~{_human_size(counts['total_bytes'])}",
    ]
    missing = plan.warning_counts().get(spec.MISSING_FILE, 0)
    lines.append(f"WARNINGS  {missing} missing file(s)")
    return lines
