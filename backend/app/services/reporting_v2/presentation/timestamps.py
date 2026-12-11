"""Human-readable formatting for timezone-aware timestamps in TTL V2 reports."""
from __future__ import annotations

from datetime import datetime, timedelta


def format_timestamp(value: datetime) -> str:
    """Format an aware timestamp without changing its instant or timezone.

    Canonical timestamp values remain timezone-aware datetimes in the document
    contract, including their full microsecond precision. This helper changes
    presentation only: it uses a month name, whole-second display precision,
    and an unambiguous UTC offset. It deliberately does not mutate or round the
    canonical value, convert to the viewer's local timezone, or silently assign
    a timezone to naive values.
    """
    if not isinstance(value, datetime):
        raise TypeError("timestamp presentation requires a datetime value")
    offset = value.utcoffset()
    if value.tzinfo is None or offset is None:
        raise ValueError("timestamp presentation requires a timezone-aware datetime")

    if offset == timedelta(0):
        zone_label = "UTC"
    else:
        total_seconds = int(offset.total_seconds())
        sign = "+" if total_seconds >= 0 else "-"
        absolute_seconds = abs(total_seconds)
        hours, remainder = divmod(absolute_seconds, 3600)
        minutes = remainder // 60
        zone_label = f"UTC{sign}{hours:02d}:{minutes:02d}"

    return f"{value.day:02d} {value.strftime('%B %Y')}, {value:%H:%M:%S} {zone_label}"
