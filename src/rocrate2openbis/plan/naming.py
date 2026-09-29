"""Deterministic openBIS code minting (IMPLEMENTATION_PLAN.md §13.2).

**One convention for every object**: ``<KIND>_<collection>_<sanitized RO-Crate @id>``, where
``KIND`` is ``FILE`` (an ENTRY) or ``STEP`` (an EXPERIMENTAL_STEP). The crate's ``@id`` is the
natural key — JSON-LD guarantees it is unique within the crate, so distinct entities can never mint
the same code, and the same entity always mints the same one (which is what makes a re-run a no-op).

Codes are a pure function of *what the object is*, so every write is a get-or-create. They embed the
**collection code** because object codes are unique per *space*, not per collection — without it,
one crate uploaded into collection ``RUN_A`` and another into ``RUN_B`` could mint the same code for
two unrelated entities (e.g. both crates have a ``Snakefile``).
"""

import re
import typing

_NON_CODE_CHARS: typing.Final[re.Pattern[str]] = re.compile(r"[^A-Za-z0-9]+")

FILE_KIND_PREFIX: typing.Final[str] = "FILE"
STEP_KIND_PREFIX: typing.Final[str] = "STEP"


def sanitize(text: str) -> str:
    """Uppercase ``text`` and reduce every run of non-alphanumeric characters to a single ``_``.

    Leading/trailing separators are stripped, so ``_EXTERNAL/parameters_1_1.json`` sanitises to
    ``EXTERNAL_PARAMETERS_1_1_JSON``, ``#processing_step_13`` to ``PROCESSING_STEP_13``, and ``1_1``
    stays ``1_1``.
    """
    return _NON_CODE_CHARS.sub("_", text).strip("_").upper()


def collection_code(collection: str) -> str:
    """The openBIS collection code for the user-supplied ``--collection`` value."""
    return sanitize(collection)


def object_code(kind_prefix: str, collection: str, crate_id: str) -> str:
    """Mint an object code: ``<kind_prefix>_<collection>_<sanitized crate @id>``.

    Args:
        kind_prefix: :data:`FILE_KIND_PREFIX` or :data:`STEP_KIND_PREFIX`.
        collection: The target collection name (sanitized here, so the raw value may be passed).
        crate_id: The entity's RO-Crate ``@id``.

    Returns:
        The openBIS object code.
    """
    return f"{kind_prefix}_{sanitize(collection)}_{sanitize(crate_id)}"


def file_code(collection: str, crate_id: str) -> str:
    """The ENTRY code for a file: ``FILE_<collection>_<sanitized @id>``.

    A ``File``'s ``@id`` is its crate-relative path, so the *full* path is sanitized in, not just
    the leaf filename — files that share a basename but live in different directories
    (``inputs/mesh_4/input.yaml`` vs ``inputs/mesh_5/input.yaml``, common in a workflow that sweeps
    several configs in one run) mint distinct codes instead of colliding.
    """
    return object_code(FILE_KIND_PREFIX, collection, crate_id)


def step_code(collection: str, crate_id: str) -> str:
    """The EXPERIMENTAL_STEP code for a step: ``STEP_<collection>_<sanitized @id>``.

    A ``CreateAction``'s ``@id`` is the plugin's per-job identifier (``#processing_step_13`` →
    ``PROCESSING_STEP_13``), so a rule invoked more than once in a single report mints a distinct
    code per invocation. The readable rule name is *not* in the code — it is carried by the object's
    ``$name`` property (``GenerateMesh_13``) instead, which keeps this convention identical to the
    file one. Confirmed stable across independent re-generations of the same report from the same
    completed execution state (2026-09-29), so this stays deterministic for resume/get-or-create.
    """
    return object_code(STEP_KIND_PREFIX, collection, crate_id)
