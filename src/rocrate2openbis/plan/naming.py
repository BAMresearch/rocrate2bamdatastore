"""Deterministic openBIS code minting (IMPLEMENTATION_PLAN.md §8).

Every object gets a code that is a pure function of *what it is*, so that every write is a
get-or-create and a re-run is a no-op. Codes are **prefixed** (``RUN_``, ``FILE_``, ``STEP_``) as
insurance against a leading-digit restriction on collection codes, and they embed the **run key**
because object codes are unique per *space*, not per collection — without it, run ``2_1``'s
``mesh.msh`` would collide with run ``1_1``'s. Shared (deduped) files use the ``WF`` key.
"""

import re
import typing

WORKFLOW_COLLECTION: typing.Final[str] = "WORKFLOW"
SHARED_KEY: typing.Final[str] = "WF"

_NON_CODE_CHARS: typing.Final[re.Pattern[str]] = re.compile(r"[^A-Za-z0-9]+")


def sanitize(text: str) -> str:
    """Uppercase ``text`` and reduce every run of non-alphanumeric characters to a single ``_``.

    Leading/trailing separators are stripped, so ``_EXTERNAL/parameters_1_1.json`` sanitises to
    ``EXTERNAL_PARAMETERS_1_1_JSON`` and ``1_1`` stays ``1_1``.
    """
    return _NON_CODE_CHARS.sub("_", text).strip("_").upper()


def collection_code(run_key: str) -> str:
    """The collection code for a run (``1_1`` → ``RUN_1_1``)."""
    return f"RUN_{sanitize(run_key)}"


def file_code(key: str, basename: str) -> str:
    """The ENTRY code for a file: ``FILE_<key>_<basename>`` (key is a run key or ``WF``)."""
    return f"FILE_{sanitize(key)}_{sanitize(basename)}"


def step_code(run_key: str, rule_name: str) -> str:
    """The EXPERIMENTAL_STEP code for a step (``1_1`` + ``create_mesh`` → ``STEP_1_1_CREATE_MESH``)."""
    return f"STEP_{sanitize(run_key)}_{sanitize(rule_name)}"
