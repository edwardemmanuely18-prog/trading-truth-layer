"""Active Investigation Centre case capacity for Entitlements V2.

The count is the current number of cases in the exact A2 active-state set.
Reservations and the case status mutation must share the caller-owned SQLAlchemy
transaction; this module never commits or creates a second counter.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings
from .usage import commit_quota_reservation, reserve_quota

INVESTIGATION_QUOTA_KEY = "quota.investigations.active"
INVESTIGATION_RESERVATION_TTL_SECONDS = 900
ACTIVE_INVESTIGATION_STATUSES = frozenset({
    "ACTIVE_INVESTIGATION",
    "ANALYSIS",
    "INDEPENDENT_REVIEW",
    "REPORTING",
    "REOPENED",
})


def investigation_metering_enabled() -> bool:
    """Require all billing, entitlement and usage flags together."""
    return bool(
        getattr(settings, "TTL_BILLING_V2_ENABLED", False)
        and getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False)
        and getattr(settings, "TTL_USAGE_METERING_V2_ENABLED", False)
    )


def enters_active_investigation(current_status: str, target_status: str) -> bool:
    """True only when a case crosses from a non-active state into the A2 set."""
    current = str(current_status or "").strip().upper()
    target = str(target_status or "").strip().upper()
    return target in ACTIVE_INVESTIGATION_STATUSES and current not in ACTIVE_INVESTIGATION_STATUSES


def _actor_user_id(value: int | str | None) -> int | None:
    if value is None:
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def reserve_active_investigation(
    db: Session,
    *,
    workspace_id: int,
    investigation_id: str,
    idempotency_key: str,
    actor_user_id: int | str | None = None,
) -> dict[str, Any] | None:
    """Reserve one active-case slot before a governed status transition."""
    if not investigation_metering_enabled():
        return None
    operation_reference = str(investigation_id or "").strip()
    key = str(idempotency_key or "").strip()
    if not operation_reference or len(operation_reference) > 200:
        raise ValueError("investigation_id is required for active-case capacity")
    if not key or len(key) > 200:
        raise ValueError("idempotency_key is required for active-case capacity")
    return reserve_quota(
        db,
        workspace_id=int(workspace_id),
        quota_key=INVESTIGATION_QUOTA_KEY,
        requested_quantity=1,
        idempotency_key=key,
        operation_key="iis.investigation.activate",
        operation_reference=operation_reference,
        actor_user_id=_actor_user_id(actor_user_id),
        ttl_seconds=INVESTIGATION_RESERVATION_TTL_SECONDS,
    )


def commit_active_investigation(
    db: Session,
    *,
    workspace_id: int,
    reservation: dict[str, Any] | None,
    actor_user_id: int | str | None = None,
) -> dict[str, Any] | None:
    """Finalize after the target case status is visible in the same transaction."""
    if reservation is None:
        return None
    reservation_id = str(reservation.get("usage_reservation_id") or "").strip()
    if not reservation_id:
        raise ValueError("active-investigation reservation is missing usage_reservation_id")
    return commit_quota_reservation(
        db,
        workspace_id=int(workspace_id),
        reservation_id=reservation_id,
        committed_quantity=1,
        actor_user_id=_actor_user_id(actor_user_id),
    )


__all__ = [
    "ACTIVE_INVESTIGATION_STATUSES",
    "INVESTIGATION_QUOTA_KEY",
    "INVESTIGATION_RESERVATION_TTL_SECONDS",
    "investigation_metering_enabled",
    "enters_active_investigation",
    "reserve_active_investigation",
    "commit_active_investigation",
]
