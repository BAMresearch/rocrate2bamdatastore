"""The single error type the crate-reading layer raises.

It lives in its own module so that :mod:`~rocrate2openbis.crate.reader` and
:mod:`~rocrate2openbis.crate.rdf` can both raise it without importing each other. ``reader``
re-exports it, so ``reader.CrateError`` keeps working.
"""

import typing


class CrateError(Exception):
    """Input is not a readable RO-Crate (missing metadata, unreadable zip, unknown context, …)."""


__all__: typing.Final[list[str]] = ["CrateError"]
