"""Size-capped text preview of a payload file, for the ENTRY ``$document`` (yaml/json only).

Only structured-text files (JSON / YAML) get a preview — a binary mesh or a result zip does not.
The preview is capped so a large parameter dump cannot bloat the object document.
"""

import json
import logging
import pathlib
import typing

logger = logging.getLogger(__name__)

MAX_PREVIEW_BYTES: typing.Final[int] = 4096

# Never pull more than this many bytes into memory for a preview. The plugin is still under
# development (HANDOVER.md §2), so a file mis-tagged as JSON/YAML could be arbitrarily large.
_MAX_READ_BYTES: typing.Final[int] = 1 << 16  # 64 KiB

_PREVIEWABLE_SUFFIXES: typing.Final[frozenset[str]] = frozenset({".json", ".yaml", ".yml"})
_PREVIEWABLE_ENCODINGS: typing.Final[frozenset[str]] = frozenset(
    {
        "application/json",
        "application/x-yaml",
        "application/yaml",
        "text/yaml",
        "text/x-yaml",
    }
)


def is_previewable(path: pathlib.Path, encoding_format: str | None) -> bool:
    """Return whether the file is structured text (JSON/YAML) eligible for a preview."""
    if path.suffix.lower() in _PREVIEWABLE_SUFFIXES:
        return True
    return encoding_format is not None and encoding_format.lower() in _PREVIEWABLE_ENCODINGS


def preview(path: pathlib.Path, encoding_format: str | None) -> str | None:
    """Return a size-capped text preview of ``path``, or ``None`` if it is not previewable.

    At most :data:`_MAX_READ_BYTES` are read into memory. JSON is pretty-printed when the whole
    (small enough) file parses cleanly; anything else (including YAML, truncated reads, and
    malformed JSON) is returned as raw decoded text. The result is truncated to
    :data:`MAX_PREVIEW_BYTES` characters with a trailing marker.

    Args:
        path: File to preview.
        encoding_format: The crate's declared ``encodingFormat`` for the file, if any.

    Returns:
        The preview text, or ``None`` when the file is not a previewable type or cannot be read.
    """
    if not is_previewable(path, encoding_format):
        return None
    try:
        with path.open("rb") as handle:
            raw = handle.read(_MAX_READ_BYTES + 1)
    except OSError as exc:
        logger.warning("could not read %s for preview: %s", path, exc)
        return None

    read_truncated = len(raw) > _MAX_READ_BYTES
    text = raw[:_MAX_READ_BYTES].decode("utf-8", errors="replace")
    is_json = (
        path.suffix.lower() == ".json" or (encoding_format or "").lower() == "application/json"
    )
    if is_json and not read_truncated:
        try:
            text = json.dumps(json.loads(text), indent=2, ensure_ascii=False)
        except (json.JSONDecodeError, ValueError):
            pass  # not valid JSON after all — fall back to the raw decoded bytes

    if read_truncated or len(text) > MAX_PREVIEW_BYTES:
        return text[:MAX_PREVIEW_BYTES] + "\n… (truncated)"
    return text
