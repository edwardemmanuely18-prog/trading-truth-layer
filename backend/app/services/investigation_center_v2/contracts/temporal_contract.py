from __future__ import annotations

from datetime import datetime, timezone

from .identifiers import ContractValidationError


TEMPORAL_FIELDS = (
    "occurred_at",
    "effective_at",
    "observation_period_start",
    "observation_period_end",
    "published_at",
    "source_as_of",
    "acquired_at",
    "registered_at",
    "processed_at",
    "analysis_run_at",
    "finding_created_at",
    "superseded_at",
)


def require_aware_utc(value: datetime | None, field_name: str) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        raise ContractValidationError(f"{field_name} must be timezone-aware")
    return value.astimezone(timezone.utc)
