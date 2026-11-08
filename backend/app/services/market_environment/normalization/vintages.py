"""Point-in-time eligibility helpers. Acquisition time is never substituted for a source vintage."""
from __future__ import annotations
from datetime import date, datetime, time, timezone
from typing import Iterable, Any

KNOWN_BASES = {"SOURCE_VINTAGE", "SOURCE_RELEASE_TIMESTAMP"}

def cutoff_end_utc(cutoff: date) -> datetime:
    return datetime.combine(cutoff, time.max, tzinfo=timezone.utc)

def attach_linked_release_timing(rows: Iterable[Any], releases_by_id: dict[str, Any]) -> None:
    """Attach provider release timestamps to ORM rows for point-in-time evaluation.

    The values are transient Python attributes only; this helper never writes to
    canonical observation columns or substitutes ingestion time.
    """
    for row in rows:
        release_id = getattr(row, "release_id", None)
        release = releases_by_id.get(release_id) if release_id else None
        setattr(row, "_linked_release_vintage_date", getattr(release, "vintage_date", None))
        setattr(row, "_linked_release_published_at", getattr(release, "published_at", None))


def _effective_vintage(obs: Any):
    return getattr(obs, "vintage_date", None) or getattr(obs, "_linked_release_vintage_date", None)


def _effective_release_timestamp(obs: Any):
    return getattr(obs, "released_at", None) or getattr(obs, "_linked_release_published_at", None)


def temporal_availability(obs: Any, cutoff: date) -> tuple[bool, str]:
    """Return whether source evidence proves the observation was available by cutoff.

    Direct observation vintage/release metadata takes precedence. When absent,
    the linked provider release's own publication/vintage metadata may qualify.
    Observation period and ingestion timestamps are never used as substitutes.
    """
    vintage = _effective_vintage(obs)
    released = _effective_release_timestamp(obs)
    end = cutoff_end_utc(cutoff)
    if vintage is not None and vintage > cutoff:
        return False, "VINTAGE_AFTER_CUTOFF"
    if released is not None:
        if released.tzinfo is None:
            released = released.replace(tzinfo=timezone.utc)
        if released.astimezone(timezone.utc) > end:
            return False, "RELEASE_AFTER_CUTOFF"
    if vintage is not None and vintage <= cutoff:
        return True, "SOURCE_VINTAGE"
    if released is not None and released.astimezone(timezone.utc) <= end:
        return True, "SOURCE_RELEASE_TIMESTAMP"
    basis = (getattr(obs, "temporal_availability_basis", None) or "UNKNOWN").upper()
    return False, "TEMPORAL_AVAILABILITY_UNKNOWN" if basis not in KNOWN_BASES else "SOURCE_TIMESTAMP_MISSING"

def _utc_rank(value: datetime | None) -> datetime:
    if value is None:
        return datetime.min.replace(tzinfo=timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def latest_available_observations(rows: Iterable[Any], cutoff: date) -> tuple[list[Any], dict[str, int]]:
    """Select the latest source vintage per series/period, as known at cutoff."""
    chosen: dict[tuple[str, date], Any] = {}
    counts = {"eligible": 0, "unknown": 0, "future": 0}
    for row in rows:
        allowed, reason = temporal_availability(row, cutoff)
        if not allowed:
            if reason in {"VINTAGE_AFTER_CUTOFF", "RELEASE_AFTER_CUTOFF"}:
                counts["future"] += 1
            else:
                counts["unknown"] += 1
            continue
        key = (str(getattr(row, "series_id", "")), row.observation_period_start)
        current = chosen.get(key)
        row_rank = (_effective_vintage(row) or date.min,
                    _utc_rank(_effective_release_timestamp(row)),
                    int(getattr(row, "revision_number", 1)), int(getattr(row, "id", 0)))
        if current is None:
            chosen[key] = row
        else:
            current_rank = (_effective_vintage(current) or date.min,
                            _utc_rank(_effective_release_timestamp(current)),
                            int(getattr(current, "revision_number", 1)), int(getattr(current, "id", 0)))
            if row_rank > current_rank:
                chosen[key] = row
    output = sorted(chosen.values(), key=lambda x: (x.observation_period_start, str(getattr(x, "series_id", ""))))
    counts["eligible"] = len(output)
    return output, counts
