"""Streaming SHA-256 — the content-dedup key for every file in the crate.

The crate carries no checksums (HANDOVER.md §4.3), so we compute them ourselves. The hash is what
lets the planner recognise that ``create_mesh.py`` is byte-identical across all runs and hoist it
into a single ``WORKFLOW`` entry (IMPLEMENTATION_PLAN.md §6).
"""

import hashlib
import pathlib
import typing

_CHUNK_SIZE: typing.Final[int] = 1 << 20  # 1 MiB


def sha256_file(path: pathlib.Path, *, chunk_size: int = _CHUNK_SIZE) -> str:
    """Return the hex SHA-256 of a file, read in streaming chunks.

    Args:
        path: File to hash.
        chunk_size: Number of bytes to read per iteration.

    Returns:
        The lower-case hexadecimal SHA-256 digest.

    Raises:
        FileNotFoundError: If ``path`` does not exist.
    """
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(chunk_size), b""):
            digest.update(block)
    return digest.hexdigest()
