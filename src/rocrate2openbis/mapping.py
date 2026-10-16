"""The one module that names openBIS object types and properties.

Nothing outside this module mentions ``ENTRY``, ``EXPERIMENTAL_STEP``, ``$name`` or ``$document``.
That is what makes adopting the final datamodel — decided after the prototype — a one-file change
(IMPLEMENTATION_PLAN.md §5). Today: files → ``ENTRY``, rules → ``EXPERIMENTAL_STEP``.

:func:`preflight` verifies these types (and the step's date/flag properties) actually exist on the
instance **before a single byte is uploaded**, so a datamodel mismatch fails in two seconds.
"""

import typing

from rocrate2openbis.util import timestamps

if typing.TYPE_CHECKING:
    from rocrate2openbis.backend.base import Backend

# Object / collection / dataset types.
ENTRY_TYPE: typing.Final[str] = "ENTRY"
STEP_TYPE: typing.Final[str] = "EXPERIMENTAL_STEP"
COLLECTION_TYPE: typing.Final[str] = "COLLECTION"
RAW_DATA: typing.Final[str] = "RAW_DATA"

# ENTRY property names.
PROP_NAME: typing.Final[str] = "$name"
PROP_DOCUMENT: typing.Final[str] = "$document"
PROP_SHOW_IN_OVERVIEW: typing.Final[str] = "$show_in_project_overview"

# EXPERIMENTAL_STEP property names. The step's title is the built-in ``$name`` (the type has no
# plain ``name`` property — confirmed against the live instance's allowed-property list).
STEP_NAME: typing.Final[str] = "$name"
START_DATE: typing.Final[str] = "start_date"
END_DATE: typing.Final[str] = "end_date"
FINISHED_FLAG: typing.Final[str] = "finished_flag"
NOTES: typing.Final[str] = "notes"

# Properties whose openBIS data type is BOOLEAN. The plan stores every property value as a string
# (so it stays serialisable and diffable), but openBIS rejects the strings "true"/"false" for a
# BOOLEAN property — :func:`to_backend_properties` converts these to real Python bools at write time.
BOOLEAN_PROPERTIES: typing.Final[frozenset[str]] = frozenset({PROP_SHOW_IN_OVERVIEW, FINISHED_FLAG})


def to_backend_properties(properties: dict[str, str]) -> dict[str, str | bool]:
    """Convert a plan's string property values to the Python types openBIS/pybis expects.

    Only :data:`BOOLEAN_PROPERTIES` are affected: their ``"true"`` / ``"false"`` strings become
    Python ``True`` / ``False``. Every other value is passed through unchanged.

    Args:
        properties: The property mapping from an :class:`~rocrate2openbis.plan.spec.ObjectSpec`.

    Returns:
        The same mapping with boolean-typed values converted to ``bool``.
    """
    converted: dict[str, str | bool] = {}
    for code, value in properties.items():
        if code in BOOLEAN_PROPERTIES:
            converted[code] = value.strip().lower() == "true"
        else:
            converted[code] = value
    return converted


# Object types that must exist on the instance, each → the property codes preflight insists are
# assigned. The ENTRY ``$``-properties are openBIS built-ins (present on every object), so only the
# type's existence is checked there. For the step we list every property ``step_properties`` writes
# unconditionally (``name`` and ``notes`` are always set — ``_step_notes`` always emits at least the
# action id), so preflight fails fast rather than mid-upload if any of them is missing.
_REQUIRED_TYPES: typing.Final[dict[str, set[str]]] = {
    ENTRY_TYPE: set(),
    STEP_TYPE: {STEP_NAME, START_DATE, END_DATE, FINISHED_FLAG, NOTES},
}


class PreflightError(Exception):
    """The instance's datamodel does not match what the mapping needs (missing type/property)."""


def _normalise_property_code(code: str) -> str:
    """Normalise a property code for comparison: strip a leading ``$``, upper-case."""
    return code.lstrip("$").upper()


def preflight(backend: "Backend") -> None:
    """Verify the instance has the object types and step properties the mapping writes.

    Runs before the executor touches anything, so a datamodel mismatch fails fast rather than
    part-way through a large upload.

    Args:
        backend: The backend to introspect (any :class:`~rocrate2openbis.backend.base.Backend`).

    Raises:
        PreflightError: If any required object type is absent, or a required property is not
            assigned to its type. All problems are collected into one message.
    """
    problems: list[str] = []
    for type_code, required_properties in _REQUIRED_TYPES.items():
        if not backend.object_type_exists(type_code):
            problems.append(f"object type {type_code!r} does not exist on the instance")
            continue
        assigned = {_normalise_property_code(p) for p in backend.assigned_property_codes(type_code)}
        for prop in sorted(required_properties):
            if _normalise_property_code(prop) not in assigned:
                problems.append(f"property {prop!r} is not assigned to object type {type_code!r}")
    if problems:
        raise PreflightError("; ".join(problems))


def entry_properties(
    *,
    name: str,
    sha256: str | None,
    size: int | None,
    encoding_format: str | None,
    preview: str | None,
    produced_by: typing.Sequence[str],
    consumed_by: typing.Sequence[str],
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
    )
    return {PROP_NAME: name, PROP_DOCUMENT: document, PROP_SHOW_IN_OVERVIEW: "false"}


def step_properties(
    *,
    name: str,
    start_time: str | None,
    end_time: str | None,
    tools: typing.Sequence[tuple[str, str | None]],
    action_id: str,
) -> dict[str, str]:
    """Build the ``EXPERIMENTAL_STEP`` property set for a rule invocation.

    ``start_date`` / ``end_date`` are the crate's ``startTime`` / ``endTime`` rendered in openBIS's
    TIMESTAMP format (``util.timestamps``), used as reported — never turned into a computed
    duration. A step that declares no usable time gets **neither property**, rather than an empty
    one (§17.7).

    Args:
        name: The step's raw, job-id-numbered name (``create_mesh_2``, ``GenerateMesh_13``) — not
            the stripped rule name, so that a rule invoked more than once in one report (e.g. a
            config sweep) gets a distinguishable ``$name`` per invocation.
        start_time: The action's ``startTime``, verbatim from the crate.
        end_time: The action's ``endTime``, verbatim from the crate.
        tools: ``(name, version)`` pairs of the software used.
        action_id: The RO-Crate ``@id`` of the action, for traceability.

    Returns:
        The property-name → value mapping for the EXPERIMENTAL_STEP.
    """
    properties = {STEP_NAME: name, FINISHED_FLAG: "true"}
    # Omitted, not blanked, when a step declares no usable time — many reporters leave task
    # timestamps out entirely (§17.7). openBIS rejects "" for a TIMESTAMP the same way it rejects
    # "false" for a BOOLEAN (§5a), and the old code sent the raw unparsed string through, which
    # openBIS would also reject. Absent is the only safe representation of "unknown".
    for prop, raw in ((START_DATE, start_time), (END_DATE, end_time)):
        formatted = timestamps.to_openbis(raw)
        if formatted is not None:
            properties[prop] = formatted
    notes = _step_notes(tools=tools, action_id=action_id)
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
    if preview is not None:
        lines.append("")
        lines.append("preview:")
        lines.append(preview)
    return "\n".join(lines)


def _step_notes(*, tools: typing.Sequence[tuple[str, str | None]], action_id: str) -> str:
    """Assemble the optional ``notes`` body for an EXPERIMENTAL_STEP."""
    lines: list[str] = []
    if tools:
        rendered = ", ".join(f"{name} {version}" if version else name for name, version in tools)
        lines.append(f"software: {rendered}")
    lines.append(f"RO-Crate action: {action_id}")
    return "\n".join(lines)
