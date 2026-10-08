"""Turn a crate's ``startTime`` / ``endTime`` strings into openBIS's TIMESTAMP format.

Crates differ in what they emit, so both shapes are accepted (IMPLEMENTATION_PLAN.md §14.1):

- **naive** wall-clock, no timezone — ``2026-06-30 18:59:12.208600``. Interpreted as
  **Europe/Berlin** local time, DST-correct offset supplied by :mod:`zoneinfo` (§12 point 1).
- **timezone-aware** ISO-8601 — ``2026-09-28T10:56:31.406+00:00``, or ``Z``, or nanosecond
  fractions. Its own offset already fixes the instant, so the value is **converted** into Berlin,
  never reinterpreted as if the wall-clock reading had been local. Reinterpreting would shift the
  instant by the offset — silently wrong by two hours for the `+00:00` the Snakemake reporter emits.

Never used to compute a duration, which would be meaningless at openBIS's whole-second resolution
(HANDOVER.md §4.2).
"""

import datetime as dt
import typing
import zoneinfo

BERLIN: typing.Final[zoneinfo.ZoneInfo] = zoneinfo.ZoneInfo("Europe/Berlin")

# The one openBIS/pybis TIMESTAMP format that keeps a timezone (pybis ``property_reformatter``'s
# "LongDateFormat with timezone"): ``2026-06-30 18:59:12 +0200``. Any other form (ISO offset with a
# colon, or sub-second precision) makes pybis silently drop the offset, so we emit exactly this.
_OPENBIS_TIMESTAMP_FORMAT: typing.Final[str] = "%Y-%m-%d %H:%M:%S %z"


def parse(value: str | None) -> dt.datetime | None:
    """Parse a crate timestamp, naive or timezone-aware, or ``None`` if absent/unparseable.

    :func:`datetime.datetime.fromisoformat` covers every shape seen in practice on the supported
    Python (``T`` or space separator, ``Z`` or ``±HH:MM`` offset, and fractional seconds of any
    length — the Nextflow reporter emits nine digits). The returned value keeps whatever awareness
    the input had; :func:`to_openbis` decides what to do with it.
    """
    if not value:
        return None
    try:
        return dt.datetime.fromisoformat(value.strip())
    except ValueError:
        return None


def to_openbis(value: str | None) -> str | None:
    """Return the timestamp in openBIS's TIMESTAMP format, or ``None`` if absent/unparseable.

    A naive value is *assumed* to be Berlin local time; an aware value is *converted* into Berlin,
    preserving the instant it denotes. Both therefore render with Berlin's DST-correct offset, e.g.
    ``"2026-06-30 18:59:12 +0200"``.

    Sub-second precision is dropped — openBIS ``TIMESTAMP`` has none. Returning ``None`` rather than
    a best-effort string is deliberate: the caller omits the property entirely (§17.7) instead of
    sending something openBIS would reject.
    """
    parsed = parse(value)
    if parsed is None:
        return None
    berlin = parsed.replace(tzinfo=BERLIN) if parsed.tzinfo is None else parsed.astimezone(BERLIN)
    return berlin.strftime(_OPENBIS_TIMESTAMP_FORMAT)
