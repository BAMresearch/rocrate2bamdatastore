"""Timestamp handling for the crate's naive ``startTime`` / ``endTime`` strings.

The crate stores wall-clock times with no timezone (HANDOVER.md §4.2). We interpret them as
**Europe/Berlin** local time and attach the DST-correct offset via :mod:`zoneinfo` (June runs get
``+02:00``). Never used to compute a duration, which would be meaningless — a per-step interval this
short is smaller than openBIS's whole-second TIMESTAMP resolution anyway (HANDOVER.md §4.2).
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

# The one openBIS/pybis TIMESTAMP format that keeps a timezone (pybis ``property_reformatter``'s
# "LongDateFormat with timezone"): ``2026-06-30 18:59:12 +0200``. Any other form (ISO offset with a
# colon, or sub-second precision) makes pybis silently drop the offset, so we emit exactly this.
_OPENBIS_TIMESTAMP_FORMAT: typing.Final[str] = "%Y-%m-%d %H:%M:%S %z"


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
    """Return the timestamp in openBIS's timezone-aware TIMESTAMP format, or ``None`` if unparseable.

    The naive wall-clock time is interpreted as Berlin local time; :mod:`zoneinfo` supplies the
    DST-correct offset for that date. The output is :data:`_OPENBIS_TIMESTAMP_FORMAT`, e.g.
    ``"2026-06-30 18:59:12 +0200"`` — accepted by openBIS as-is, with the offset preserved. openBIS
    TIMESTAMP has no sub-second precision, so the microseconds are dropped here (the model keeps the
    verbatim string, unused elsewhere).
    """
    parsed = parse_naive(value)
    if parsed is None:
        return None
    return parsed.replace(tzinfo=BERLIN).strftime(_OPENBIS_TIMESTAMP_FORMAT)
