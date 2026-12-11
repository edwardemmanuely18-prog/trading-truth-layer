"""Provider-connection capacity helpers for the shared Entitlements V2 engine.

The meter counts every persisted ``public.provider_connections`` row in the
request workspace. Connection, verification and health state do not affect
capacity; one durable configured resource occupies one unit until its row is
removed. These helpers do not implement a second counter and never commit the
caller's SQLAlchemy transaction.
"""
from __future__ import annotations

import hashlib
import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings
from .usage import commit_quota_reservation, reserve_quota

PROVIDER_CONNECTION_QUOTA_KEY = "quota.provider_connections"
PROVIDER_CONNECTION_RESERVATION_TTL_SECONDS = 900


def provider_connection_metering_enabled() -> bool:
    """Require all three commercial and usage gates before enforcing this meter."""
    return bool(
        getattr(settings, "TTL_BILLING_V2_ENABLED", False)
        and getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False)
        and getattr(settings, "TTL_USAGE_METERING_V2_ENABLED", False)
    )


def _reservation_identity(*, workspace_id: int, connection_id: str) -> tuple[str, str]:
    normalized_id = str(connection_id or "").strip()
    if not normalized_id:
        raise ValueError("connection_id is required for provider-connection capacity")
    digest = hashlib.sha256(normalized_id.encode("utf-8")).hexdigest()
    # Each new durable incarnation receives a fresh reservation key. The
    # canonical provider_connections primary key plus preflight replay check
    # provides business idempotency; a stable reservation key would prevent a
    # deleted connection from being recreated under the same natural key.
    attempt = uuid.uuid4().hex
    return (
        f"provider-connection:create:{int(workspace_id)}:{digest}:{attempt}",
        digest,
    )


def reserve_provider_connection(
    db: Session,
    *,
    workspace_id: int,
    connection_id: str,
    actor_user_id: int | None,
) -> dict[str, Any] | None:
    """Reserve one slot; the caller owns commit and rollback."""
    if not provider_connection_metering_enabled():
        return None
    idempotency_key, operation_reference = _reservation_identity(
        workspace_id=workspace_id, connection_id=connection_id
    )
    return reserve_quota(
        db,
        workspace_id=int(workspace_id),
        quota_key=PROVIDER_CONNECTION_QUOTA_KEY,
        requested_quantity=1,
        idempotency_key=idempotency_key,
        operation_key="provider_connection.create",
        operation_reference=operation_reference,
        actor_user_id=int(actor_user_id) if actor_user_id is not None else None,
        ttl_seconds=PROVIDER_CONNECTION_RESERVATION_TTL_SECONDS,
    )


def commit_provider_connection(
    db: Session,
    *,
    workspace_id: int,
    reservation: dict[str, Any] | None,
    actor_user_id: int | None,
) -> dict[str, Any] | None:
    """Commit one reserved slot after the row has been flushed in this transaction."""
    if reservation is None:
        return None
    reservation_id = str(reservation.get("usage_reservation_id") or "").strip()
    if not reservation_id:
        raise ValueError("provider-connection reservation is missing usage_reservation_id")
    return commit_quota_reservation(
        db,
        workspace_id=int(workspace_id),
        reservation_id=reservation_id,
        committed_quantity=1,
        actor_user_id=int(actor_user_id) if actor_user_id is not None else None,
    )


__all__ = [
    "PROVIDER_CONNECTION_QUOTA_KEY",
    "PROVIDER_CONNECTION_RESERVATION_TTL_SECONDS",
    "provider_connection_metering_enabled",
    "reserve_provider_connection",
    "commit_provider_connection",
]
