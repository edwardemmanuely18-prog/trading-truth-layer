"""Seat-capacity reservation helpers for membership lifecycle operations.

The helpers deliberately reuse the canonical Entitlements V2 usage engine.
They do not implement a second counter, read a plan limit directly, or commit
transactions. The caller must reserve, mutate the membership, finalize the
reservation, and commit within one SQLAlchemy transaction.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings

from .usage import commit_quota_reservation, reserve_quota


SEAT_QUOTA_KEY = "quota.seats"
SEAT_RESERVATION_TTL_SECONDS = 900


def seat_metering_enabled() -> bool:
    """Return true only when all three V2 commercial/metering gates are on.

    A partial flag configuration must not silently switch a membership write
    to V2 quota enforcement. Conversely, once all gates are on, missing or
    ineffective quota grants are allowed to fail closed in ``reserve_quota``.
    """
    return bool(
        settings.TTL_BILLING_V2_ENABLED
        and settings.TTL_ENTITLEMENTS_V2_ENABLED
        and settings.TTL_USAGE_METERING_V2_ENABLED
    )


def reserve_active_seat(
    db: Session,
    *,
    workspace_id: int,
    operation_key: str,
    operation_reference: str,
    idempotency_key: str,
    actor_user_id: int,
) -> dict[str, Any] | None:
    """Reserve one active seat when V2 usage metering is enabled.

    No reservation is created while the V2 flags are disabled. This preserves
    the currently approved rollout state; once enabled, ``reserve_quota`` is
    authoritative and does not fall back to a legacy limit when no effective
    quota grant exists.
    """
    if not seat_metering_enabled():
        return None
    return reserve_quota(
        db,
        workspace_id=int(workspace_id),
        quota_key=SEAT_QUOTA_KEY,
        requested_quantity=1,
        idempotency_key=idempotency_key,
        operation_key=operation_key,
        operation_reference=operation_reference,
        actor_user_id=int(actor_user_id),
        ttl_seconds=SEAT_RESERVATION_TTL_SECONDS,
    )


def commit_active_seat(
    db: Session,
    *,
    workspace_id: int,
    reservation: dict[str, Any] | None,
    actor_user_id: int,
) -> dict[str, Any] | None:
    """Finalize a seat reservation after the membership becomes active."""
    if reservation is None:
        return None
    reservation_id = str(reservation.get("usage_reservation_id") or "").strip()
    if not reservation_id:
        raise ValueError("seat reservation is missing usage_reservation_id")
    return commit_quota_reservation(
        db,
        workspace_id=int(workspace_id),
        reservation_id=reservation_id,
        committed_quantity=1,
        actor_user_id=int(actor_user_id),
    )


__all__ = [
    "SEAT_QUOTA_KEY",
    "SEAT_RESERVATION_TTL_SECONDS",
    "seat_metering_enabled",
    "reserve_active_seat",
    "commit_active_seat",
]
