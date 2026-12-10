from __future__ import annotations

from calendar import monthrange
from datetime import date, timedelta
from typing import Any


def resolve_period_end(period_start: date, period_end: date | None, frequency: str | None) -> date:
    """Return an inclusive reference-period end without inventing publication data."""
    if period_end is not None:
        return period_end

    normalized = str(frequency or "").strip().upper().replace("-", "_")
    if normalized in {"MONTHLY", "MONTH"}:
        return date(period_start.year, period_start.month, monthrange(period_start.year, period_start.month)[1])
    if normalized in {"QUARTERLY", "QUARTER"}:
        end_month = ((period_start.month - 1) // 3 + 1) * 3
        return date(period_start.year, end_month, monthrange(period_start.year, end_month)[1])
    if normalized in {"ANNUAL", "YEARLY", "YEAR"}:
        return date(period_start.year, 12, 31)
    if normalized in {"WEEKLY", "WEEK"}:
        return period_start + timedelta(days=6)
    if normalized in {"SEMIANNUAL", "HALF_YEARLY"}:
        end_month = 6 if period_start.month <= 6 else 12
        return date(period_start.year, end_month, monthrange(period_start.year, end_month)[1])
    return period_start


def reference_period_label(period_start: date, period_end: date, frequency: str | None) -> str:
    normalized = str(frequency or "").strip().upper().replace("-", "_")
    if normalized in {"QUARTERLY", "QUARTER"}:
        quarter = ((period_start.month - 1) // 3) + 1
        return f"{period_start.year} Q{quarter}"
    if normalized in {"MONTHLY", "MONTH"}:
        return period_start.strftime("%B %Y")
    if normalized in {"ANNUAL", "YEARLY", "YEAR"}:
        return str(period_start.year)
    if normalized in {"WEEKLY", "WEEK"}:
        return f"{period_start.isoformat()} to {period_end.isoformat()}"
    if period_start == period_end:
        return period_start.isoformat()
    return f"{period_start.isoformat()} to {period_end.isoformat()}"


def build_release_name(
    *,
    series_name: str,
    source_release_key: str,
    vintage_date: date | None,
    period_start: date,
    period_end: date,
    frequency: str | None,
) -> tuple[str, str]:
    """Build a transparent display identity; never present it as a provider title."""
    if source_release_key.casefold().startswith("fred:") and vintage_date:
        return f"{series_name} — Source vintage {vintage_date.isoformat()}", "DERIVED_FROM_SERIES_AND_SOURCE_VINTAGE"
    if source_release_key.casefold().startswith("fred:"):
        return (
            f"{series_name} — Observation coverage {period_start.isoformat()} to {period_end.isoformat()}",
            "DERIVED_FROM_SERIES_AND_OBSERVATION_COVERAGE",
        )
    label = reference_period_label(period_start, period_end, frequency)
    return f"{series_name} — {label}", "DERIVED_FROM_SERIES_AND_REFERENCE_PERIOD"


def release_source_attributes(raw_payload: Any) -> dict[str, Any]:
    """Retain only source-native release/date/period attributes in release metadata."""
    if not isinstance(raw_payload, dict):
        return {}
    selected: dict[str, Any] = {}
    needles = ("release", "publish", "vintage", "period", "date", "time", "update", "realtime", "year", "footnote", "latest")
    for key, value in raw_payload.items():
        normalized = str(key).casefold()
        if not any(token in normalized for token in needles):
            continue
        if value is None or isinstance(value, (str, int, float, bool)):
            selected[str(key)] = value
    return selected
