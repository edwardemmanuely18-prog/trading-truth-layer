from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum


class ProviderEventDisposition(str, Enum):
    APPLY = "apply"
    DUPLICATE = "duplicate"
    STALE = "stale"
    RECONCILIATION_REQUIRED = "reconciliation_required"


_PADDLE_STATUS_MAP = {
    "trialing": "trialing",
    "active": "active",
    "past_due": "past_due",
    "paused": "paused",
    "canceled": "canceled",
    "cancelled": "canceled",
}


def normalize_paddle_subscription_status(provider_status: str | None) -> str:
    """Normalize Paddle subscription state without inferring entitlement grants."""
    raw = str(provider_status or "").strip().lower()
    return _PADDLE_STATUS_MAP.get(raw, "unknown")


def classify_provider_event_order(
    *,
    incoming_event_id: str,
    incoming_occurred_at: datetime,
    current_event_id: str | None,
    current_occurred_at: datetime | None,
) -> ProviderEventDisposition:
    """Classify event order using provider occurrence time and event identity.

    Equal timestamps for different event IDs are deliberately not ordered by
    lexicographic event ID. They require provider-state reconciliation.
    """
    incoming_id = str(incoming_event_id or "").strip()
    if not incoming_id:
        return ProviderEventDisposition.RECONCILIATION_REQUIRED
    if current_event_id and incoming_id == str(current_event_id):
        return ProviderEventDisposition.DUPLICATE
    if current_occurred_at is None:
        return ProviderEventDisposition.APPLY

    incoming = _as_utc(incoming_occurred_at)
    current = _as_utc(current_occurred_at)
    if incoming is None:
        return ProviderEventDisposition.RECONCILIATION_REQUIRED
    if incoming > current:
        return ProviderEventDisposition.APPLY
    if incoming < current:
        return ProviderEventDisposition.STALE
    return ProviderEventDisposition.RECONCILIATION_REQUIRED


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
