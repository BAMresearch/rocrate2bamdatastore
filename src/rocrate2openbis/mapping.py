"""The one module that names openBIS object types and properties.

Nothing outside this module mentions ``ENTRY``, ``EXPERIMENTAL_STEP``, ``$name`` or ``$document``.
That is what makes adopting the final datamodel — decided after the prototype — a one-file change
(IMPLEMENTATION_PLAN.md §5). Today: files → ``ENTRY``, rules → ``EXPERIMENTAL_STEP``.

``preflight`` (verifying the types/properties exist on the live instance before uploading) needs a
backend and lands with the executor in Phase 2.
"""

import typing

from rocrate2openbis.util import timestamps

# Object / collection / dataset types.
ENTRY_TYPE: typing.Final[str] = "ENTRY"
STEP_TYPE: typing.Final[str] = "EXPERIMENTAL_STEP"
COLLECTION_TYPE: typing.Final[str] = "COLLECTION"
RAW_DATA: typing.Final[str] = "RAW_DATA"

# ENTRY property names.
PROP_NAME: typing.Final[str] = "$name"
PROP_DOCUMENT: typing.Final[str] = "$document"
PROP_SHOW_IN_OVERVIEW: typing.Final[str] = "$show_in_project_overview"

# EXPERIMENTAL_STEP property names.
STEP_NAME: typing.Final[str] = "name"
START_DATE: typing.Final[str] = "start_date"
END_DATE: typing.Final[str] = "end_date"
FINISHED_FLAG: typing.Final[str] = "finished_flag"
NOTES: typing.Final[str] = "notes"


def entry_properties(
    *,
    name: str,
    sha256: str | None,
    size: int | None,
    encoding_format: str | None,
    preview: str | None,
    produced_by: typing.Sequence[str],
    consumed_by: typing.Sequence[str],
    shared_run_count: int,
) -> dict[str, str]:
    """Build the ``ENTRY`` property set for a file (IMPLEMENTATION_PLAN.md §5).

    Args:
        name: The file's crate-relative path — the ``$name`` value.
        sha256: The content hash, or ``None`` if the file was missing from the archive.
        size: The file size in bytes, or ``None`` if missing.
        encoding_format: The declared MIME type, if any.
        preview: A yaml/json preview, or ``None`` for non-previewable / missing files.
        produced_by: Codes of steps that output this file.
        consumed_by: Codes of steps that input this file.
        shared_run_count: How many runs share this (deduped) file; ``1`` for a per-run file.

    Returns:
        The property-name → value mapping for the ENTRY.
    """
    document = _entry_document(
        sha256=sha256,
        size=size,
        encoding_format=encoding_format,
        preview=preview,
        produced_by=produced_by,
        consumed_by=consumed_by,
        shared_run_count=shared_run_count,
    )
    return {PROP_NAME: name, PROP_DOCUMENT: document, PROP_SHOW_IN_OVERVIEW: "false"}


def step_properties(
    *,
    rule_name: str,
    start_time: str | None,
    end_time: str | None,
    tools: typing.Sequence[tuple[str, str | None]],
    action_id: str,
    negative_duration: bool,
) -> dict[str, str]:
    """Build the ``EXPERIMENTAL_STEP`` property set for a rule invocation.

    ``start_date`` / ``end_date`` are the crate's ``startTime`` / ``endTime`` localised to
    Europe/Berlin (falling back to the verbatim string if unparseable). The inverted-timestamp bug
    is surfaced in ``notes``, never turned into a computed duration.

    Args:
        rule_name: The rule name (``create_mesh``).
        start_time: The action's ``startTime``, verbatim from the crate.
        end_time: The action's ``endTime``, verbatim from the crate.
        tools: ``(name, version)`` pairs of the software used.
        action_id: The RO-Crate ``@id`` of the action, for traceability.
        negative_duration: Whether ``end_time`` precedes ``start_time`` (the upstream bug).

    Returns:
        The property-name → value mapping for the EXPERIMENTAL_STEP.
    """
    properties = {
        STEP_NAME: rule_name,
        START_DATE: timestamps.localize_berlin(start_time) or (start_time or ""),
        END_DATE: timestamps.localize_berlin(end_time) or (end_time or ""),
        FINISHED_FLAG: "true",
    }
    notes = _step_notes(tools=tools, action_id=action_id, negative_duration=negative_duration)
    if notes:
        properties[NOTES] = notes
    return properties


def _entry_document(
    *,
    sha256: str | None,
    size: int | None,
    encoding_format: str | None,
    preview: str | None,
    produced_by: typing.Sequence[str],
    consumed_by: typing.Sequence[str],
    shared_run_count: int,
) -> str:
    """Assemble the human-readable ``$document`` body for an ENTRY."""
    lines: list[str] = []
    if sha256 is None:
        lines.append("MISSING: declared in the crate but absent from the archive")
    else:
        lines.append(f"sha256: {sha256}")
        lines.append(f"size: {size} bytes")
    if encoding_format:
        lines.append(f"encodingFormat: {encoding_format}")
    if produced_by:
        lines.append(f"produced by: {', '.join(produced_by)}")
    if consumed_by:
        lines.append(f"consumed by: {', '.join(consumed_by)}")
    if shared_run_count > 1:
        lines.append(f"shared by {shared_run_count} runs")
    if preview is not None:
        lines.append("")
        lines.append("preview:")
        lines.append(preview)
    return "\n".join(lines)


def _step_notes(
    *,
    tools: typing.Sequence[tuple[str, str | None]],
    action_id: str,
    negative_duration: bool,
) -> str:
    """Assemble the optional ``notes`` body for an EXPERIMENTAL_STEP."""
    lines: list[str] = []
    if tools:
        rendered = ", ".join(f"{name} {version}" if version else name for name, version in tools)
        lines.append(f"software: {rendered}")
    lines.append(f"RO-Crate action: {action_id}")
    if negative_duration:
        lines.append("note: end_date precedes start_date — upstream bug; stored verbatim")
    return "\n".join(lines)
