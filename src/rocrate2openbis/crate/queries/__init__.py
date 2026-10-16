"""SPARQL query texts loaded at runtime by :mod:`rocrate2openbis.crate.parser`.

The queries are kept as ``.rq`` files (not inline strings) so the one load-bearing query — the
cross-producer link resolution of :mod:`~rocrate2openbis.crate.parser` — reads as SPARQL and can be
re-run against the ``spikes/sparql`` evidence unchanged (IMPLEMENTATION_PLAN.md §15.1).
"""

import typing

__all__: typing.Final[list[str]] = []
