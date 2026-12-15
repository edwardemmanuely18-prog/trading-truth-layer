"""Provision an additional workspace under an existing billing account.

The caller must already have passed the canonical Authorization V2 route
policy for the source workspace. The database SECURITY DEFINER helper
independently revalidates actor, workspace, Administration Operating,
separately approved administration:administer, account mapping, entitlement,
and reservation provenance. The service owns no transaction commit.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.rls_context import (
    context_values,
    set_rls_user_context,
    set_rls_workspace_context,
)
from app.models.workspace import Workspace
from app.models.workspace_membership import WorkspaceMembership
from app.services.administration_v2.access_catalog import (
    CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE,
)
from app.services.billing_v2.workspace_entitlements import materialize_workspace_entitlements
from app.services.administration_v2.membership_lifecycle import (
    ensure_initial_membership_assignment,
)
from app.services.entitlements_v2.usage import (
    commit_quota_reservation,
    reserve_quota,
)

WORKSPACE_QUOTA_KEY = "quota.workspaces"
WORKSPACE_RESERVATION_OPERATION = "workspace.create_under_billing_account"
WORKSPACE_RESERVATION_TTL_SECONDS = 900

_CREATE_SHARED_WORKSPACE_SQL = text(
    "SELECT public.ttl_create_workspace_with_owner_in_billing_account("
    ":workspace_name, :user_id, CAST(:reservation_id AS uuid))"
)

# Preserve the pre-subscription compatibility defaults used by the existing
# self-service workspace route. These are not commercial quota values.
_WORKSPACE_COMPATIBILITY_DEFAULTS = {
    "plan_code": "sandbox",
    "billing_status": "inactive",
    "claim_limit": 5,
    "trade_limit": 1000,
    "member_limit": 3,
    "storage_limit_mb": 100,
}


def workspace_quota_metering_enabled() -> bool:
    """Require all three production gates; never fall back to legacy limits."""
    return bool(
        getattr(settings, "TTL_BILLING_V2_ENABLED", False)
        and getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False)
        and getattr(settings, "TTL_USAGE_METERING_V2_ENABLED", False)
    )


def _positive_int(value: Any, label: str) -> int:
    if isinstance(value, bool):
        raise HTTPException(status_code=422, detail=f"{label} must be a positive integer.")
    try:
        normalized = int(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail=f"{label} must be a positive integer.") from exc
    if normalized <= 0 or str(normalized) != str(value).strip():
        raise HTTPException(status_code=422, detail=f"{label} must be a positive integer.")
    return normalized


def _normalize_workspace_name(value: Any) -> str:
    normalized = str(value or "").strip()
    if len(normalized) < 3 or len(normalized) > 200:
        raise HTTPException(
            status_code=422,
            detail="Workspace name must contain between 3 and 200 non-whitespace characters.",
        )
    return normalized


def _reservation_idempotency_key(
    *, source_workspace_id: int, actor_user_id: int, supplied_key: Any
) -> str:
    raw = str(supplied_key or "").strip()
    if not raw or len(raw) > 200:
        raise HTTPException(
            status_code=422,
            detail="Idempotency-Key must contain between 1 and 200 non-whitespace characters.",
        )
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    # Scope the caller's key to this actor and source workspace. A stable hash
    # also avoids copying arbitrary client text into the durable ledger.
    return f"workspace-create:{source_workspace_id}:{actor_user_id}:{digest}"


def provision_additional_workspace_with_owner(
    db: Session,
    *,
    source_workspace_id: int,
    user_id: int,
    workspace_name: str,
    idempotency_key: str,
) -> dict[str, Any]:
    """Create a sibling workspace atomically within the caller's transaction.

    The account ID is deliberately not an argument. It is derived inside the
    database helper from the verified source-workspace billing mapping. The
    service reserves capacity before creation, delegates the protected root,
    membership, and account-association writes to SECURITY DEFINER SQL, creates
    the new workspace's customer pre-subscription baseline under its RLS scope,
    restores the source scope, and finalizes the reservation. The FastAPI route
    owns commit/rollback.
    """
    normalized_source_workspace_id = _positive_int(source_workspace_id, "source_workspace_id")
    normalized_user_id = _positive_int(user_id, "user_id")
    normalized_name = _normalize_workspace_name(workspace_name)
    normalized_idempotency_key = _reservation_idempotency_key(
        source_workspace_id=normalized_source_workspace_id,
        actor_user_id=normalized_user_id,
        supplied_key=idempotency_key,
    )

    if not workspace_quota_metering_enabled():
        raise HTTPException(
            status_code=503,
            detail={
                "code": "workspace_quota_enforcement_disabled",
                "message": "Additional workspace creation is unavailable until all approved V2 billing, entitlement, and usage-metering gates are enabled.",
            },
        )

    current_context = context_values(db)
    if (
        current_context.get("user_id") != str(normalized_user_id)
        or current_context.get("workspace_id") != str(normalized_source_workspace_id)
    ):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "verified_source_workspace_context_required",
                "message": "Additional workspace creation requires the verified source-workspace authorization context.",
            },
        )

    reservation = reserve_quota(
        db,
        workspace_id=normalized_source_workspace_id,
        quota_key=WORKSPACE_QUOTA_KEY,
        requested_quantity=1,
        idempotency_key=normalized_idempotency_key,
        operation_key=WORKSPACE_RESERVATION_OPERATION,
        operation_reference=normalized_name,
        actor_user_id=normalized_user_id,
        ttl_seconds=WORKSPACE_RESERVATION_TTL_SECONDS,
    )
    reservation_id = str(reservation.get("usage_reservation_id") or "").strip()
    if not reservation_id:
        raise RuntimeError("workspace_quota_reservation_missing_identifier")

    reservation_status = str(reservation.get("reservation_status") or "").strip().lower()
    if reservation_status not in {"reserved", "committed"}:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "workspace_quota_reservation_not_replayable",
                "message": "The Idempotency-Key is already associated with a finalized or expired workspace reservation.",
            },
        )
    if reservation_status == "reserved":
        expiry = reservation.get("expires_at")
        if not isinstance(expiry, datetime) or expiry.tzinfo is None or expiry <= datetime.now(timezone.utc):
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "workspace_quota_reservation_expired",
                    "message": "The workspace reservation expired; submit a new Idempotency-Key to start a new operation.",
                },
            )

    returned_workspace_id = db.execute(
        _CREATE_SHARED_WORKSPACE_SQL,
        {
            "workspace_name": normalized_name,
            "user_id": normalized_user_id,
            "reservation_id": reservation_id,
        },
    ).scalar_one()
    created_workspace_id = _positive_int(returned_workspace_id, "created_workspace_id")

    # The SQL helper and existing owner helper have inserted the workspace and
    # active owner membership in this transaction. Verify ownership while in
    # user scope before promoting the session to the new workspace.
    set_rls_user_context(db, normalized_user_id)
    membership = (
        db.query(WorkspaceMembership)
        .filter(
            WorkspaceMembership.workspace_id == created_workspace_id,
            WorkspaceMembership.user_id == normalized_user_id,
        )
        .first()
    )
    if (
        membership is None
        or str(getattr(membership, "membership_status", "") or "").strip().lower() != "active"
        or str(getattr(membership, "role", "") or "").strip().lower() != "owner"
    ):
        raise HTTPException(
            status_code=503,
            detail={
                "code": "shared_workspace_owner_membership_incomplete",
                "message": "The controlled provisioning helper did not produce the expected active owner membership.",
            },
        )

    set_rls_workspace_context(db, normalized_user_id, created_workspace_id)
    workspace = db.query(Workspace).filter(Workspace.id == created_workspace_id).first()
    if workspace is None:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "shared_workspace_unreadable_after_creation",
                "message": "The newly created workspace could not be resolved in its verified workspace scope.",
            },
        )

    for field, value in _WORKSPACE_COMPATIBILITY_DEFAULTS.items():
        setattr(workspace, field, value)

    assignment = ensure_initial_membership_assignment(
        db,
        membership=membership,
        actor_user_id=normalized_user_id,
        customer_pre_subscription_baseline=True,
        reason="Additional workspace customer pre-subscription access baseline.",
    )
    baseline_code = str(getattr(assignment, "baseline_code", "") or "").strip().lower()
    if baseline_code != CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "shared_workspace_initial_access_baseline_mismatch",
                "message": "Workspace provisioning encountered an unexpected active system baseline; the transaction must be rolled back.",
            },
        )

    if bool(getattr(settings, "TTL_WORKSPACE_ENTITLEMENT_MATERIALIZATION_V2_ENABLED", False)):
        materialize_workspace_entitlements(
            db,
            workspace_id=int(workspace.id),
            actor_user_id=normalized_user_id,
        )

    db.flush()
    response = {
        "workspace_id": int(workspace.id),
        "workspace_name": str(workspace.name),
        "workspace_role": str(membership.role),
        "idempotent_replay": bool(reservation.get("idempotent_replay", False)),
    }

    # The account-level usage helper intentionally derives its security scope
    # from the caller's source workspace. Restore that verified scope before
    # the post-insert capacity check and reservation finalization.
    set_rls_workspace_context(db, normalized_user_id, normalized_source_workspace_id)
    finalized = commit_quota_reservation(
        db,
        workspace_id=normalized_source_workspace_id,
        reservation_id=reservation_id,
        committed_quantity=1,
        actor_user_id=normalized_user_id,
    )
    if str(finalized.get("reservation_status") or "").lower() != "committed":
        raise RuntimeError("workspace_quota_reservation_not_committed")

    db.flush()
    return response


__all__ = [
    "WORKSPACE_QUOTA_KEY",
    "WORKSPACE_RESERVATION_OPERATION",
    "workspace_quota_metering_enabled",
    "provision_additional_workspace_with_owner",
]
