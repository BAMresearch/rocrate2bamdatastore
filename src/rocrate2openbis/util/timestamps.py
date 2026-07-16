"""Timestamp handling for the crate's naive ``startTime`` / ``endTime`` strings.

The crate stores wall-clock times with no timezone (HANDOVER.md §4.2). We interpret them as
**Europe/Berlin** local time and attach the DST-correct offset via :mod:`zoneinfo` (June runs get
``+02:00``). Parsing is used only to *detect* the upstream inverted-timestamp bug — never to compute
a duration, which would be meaningless.
"""

import datetime as dt
import typing
import zoneinfo

BERLIN: typing.Final[zoneinfo.ZoneInfo] = zoneinfo.ZoneInfo("Europe/Berlin")

_FORMATS: typing.Final[tuple[str, ...]] = (
    "%Y-%m-%d %H:%M:%S.%f",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S.%f",
    "%Y-%m-%dT%H:%M:%S",
)


def parse_naive(value: str | None) -> dt.datetime | None:
    """Parse a naive crate timestamp string, or return ``None`` if it is absent/unparseable."""
    if not value:
        return None
    for fmt in _FORMATS:
        try:
            return dt.datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def localize_berlin(value: str | None) -> str | None:
    """Return the timestamp as an Europe/Berlin-aware ISO string, or ``None`` if unparseable.

    The naive wall-clock time is interpreted as Berlin local time; :mod:`zoneinfo` supplies the
    DST-correct offset for that date. The output keeps the original sub-second precision, e.g.
    ``"2026-06-30 18:59:12.208600+02:00"``.
    """
    parsed = parse_naive(value)
    if parsed is None:
        return None
    return parsed.replace(tzinfo=BERLIN).isoformat(sep=" ")
