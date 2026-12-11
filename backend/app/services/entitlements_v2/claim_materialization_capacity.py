from __future__ import annotations

import hashlib
from typing import Any

from app.core.config import settings
from sqlalchemy import text
from sqlalchemy.orm import Session

from .resource_mappings import require_validated_resource_mapping
from .usage import commit_quota_reservation, reserve_quota

CLAIM_MATERIALIZATION_QUOTA_KEY = "quota.claims.monthly"
CLAIM_MATERIALIZATION_RESOURCE_TYPE = "operation"
CLAIM_MATERIALIZATION_RESOURCE_KEY = "ucs_claim_snapshots.successful_materialization"
CLAIM_MATERIALIZATION_OPERATION_KEY = "ucs.claim.materialization"
CLAIM_MATERIALIZATION_RESERVATION_TTL_SECONDS = 900


def claim_materialization_metering_enabled() -> bool:
    """Require the complete Billing/Entitlements/Usage flag set."""
    return bool(
        getattr(settings, "TTL_BILLING_V2_ENABLED", False)
        and getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False)
        and getattr(settings, "TTL_USAGE_METERING_V2_ENABLED", False)
    )


def _snapshot_identity(
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
    snapshot_revision_id: str,
) -> tuple[str, str]:
    """Return bounded, stable identities for one immutable snapshot revision.

    A revision ID, not the mutable legacy composite ID, is the charge identity.
    Replaying the same durable request cannot produce a second usage event.
    """
    identity = "|".join((
        str(int(workspace_id)),
        str(int(claim_id)),
        str(int(version_number)),
        str(snapshot_revision_id).strip(),
    ))
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return (
        f"ucs-claim-materialization-v2:{digest}",
        f"ucs-snapshot:{int(workspace_id)}:{int(claim_id)}:{int(version_number)}:{digest[:32]}",
    )


def _resolve_actor_user_id(db: Session, actor_user_id: int | None) -> int | None:
    """Use an explicit actor or the verified transaction-local RLS actor."""
    if actor_user_id is not None:
        parsed = int(actor_user_id)
        if parsed < 1:
            raise ValueError("actor_user_id must be positive when supplied")
        return parsed
    raw_value = db.execute(
        text("SELECT NULLIF(current_setting('ttl.user_id', true), '')")
    ).scalar_one_or_none()
    if raw_value is None:
        # Background materializers may run without a human session identity.
        return None
    try:
        parsed = int(raw_value)
    except (TypeError, ValueError) as exc:
        raise ValueError("verified RLS actor context is not a positive integer") from exc
    if parsed < 1:
        raise ValueError("verified RLS actor context is not a positive integer")
    return parsed


def record_successful_claim_materialization(
    db: Session,
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
    snapshot_revision_id: str,
    actor_user_id: int | None = None,
) -> dict[str, Any] | None:
    """Record one successful canonical snapshot materialization.

    Call this only after the immutable revision insert/request completion flush has succeeded and
    before the caller commits the same SQLAlchemy Session. The helper never
    commits, rolls back, or opens another Session. The caller owns the atomic
    snapshot + reservation + immutable usage-event transaction.

    The feature flags are deliberately all-or-nothing. With any flag disabled,
    the function performs no database work. With all flags enabled, it fails
    closed unless the exact resource mapping and effective quota grant exist.
    """
    if not claim_materialization_metering_enabled():
        return None

    if int(workspace_id) < 1 or int(claim_id) < 1 or int(version_number) < 1:
        raise ValueError("workspace_id, claim_id and version_number must be positive")
    snapshot_id = str(snapshot_revision_id or "").strip()
    if not snapshot_id or len(snapshot_id) > 36:
        raise ValueError("snapshot_revision_id must be a non-empty UUID identity")
    import uuid
    try:
        snapshot_id = str(uuid.UUID(snapshot_id))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError("snapshot_revision_id must be a UUID") from exc

    require_validated_resource_mapping(
        db,
        entitlement_key=CLAIM_MATERIALIZATION_QUOTA_KEY,
        resource_type=CLAIM_MATERIALIZATION_RESOURCE_TYPE,
        resource_key=CLAIM_MATERIALIZATION_RESOURCE_KEY,
    )
    idempotency_key, operation_reference = _snapshot_identity(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        snapshot_revision_id=snapshot_id,
    )
    resolved_actor_user_id = _resolve_actor_user_id(db, actor_user_id)
    reservation = reserve_quota(
        db,
        workspace_id=int(workspace_id),
        quota_key=CLAIM_MATERIALIZATION_QUOTA_KEY,
        requested_quantity=1,
        idempotency_key=idempotency_key,
        operation_key=CLAIM_MATERIALIZATION_OPERATION_KEY,
        operation_reference=operation_reference,
        actor_user_id=resolved_actor_user_id,
        ttl_seconds=CLAIM_MATERIALIZATION_RESERVATION_TTL_SECONDS,
    )
    reservation_id = str(reservation.get("usage_reservation_id") or "").strip()
    if not reservation_id:
        raise RuntimeError("claim_materialization_reservation_missing_id")

    committed = commit_quota_reservation(
        db,
        workspace_id=int(workspace_id),
        reservation_id=reservation_id,
        committed_quantity=1,
        actor_user_id=resolved_actor_user_id,
    )
    return {
        "quota_key": CLAIM_MATERIALIZATION_QUOTA_KEY,
        "usage_reservation_id": reservation_id,
        "usage_event_id": committed.get("usage_event_id"),
        "idempotent_replay": bool(
            reservation.get("idempotent_replay") or committed.get("idempotent_replay")
        ),
    }


__all__ = [
    "CLAIM_MATERIALIZATION_OPERATION_KEY",
    "CLAIM_MATERIALIZATION_QUOTA_KEY",
    "CLAIM_MATERIALIZATION_RESOURCE_KEY",
    "CLAIM_MATERIALIZATION_RESOURCE_TYPE",
    "claim_materialization_metering_enabled",
    "record_successful_claim_materialization",
]
