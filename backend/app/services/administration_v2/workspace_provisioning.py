"""Controlled workspace-root and initial-owner provisioning.

Workspace roots and their initial owner membership are created only by the
existing SECURITY DEFINER database function. This service then verifies the
returned owner membership under the user's RLS scope, promotes the transaction
to the verified workspace scope, and creates the canonical customer
pre-subscription V2 access baseline in the same outer transaction.

The caller owns commit/rollback. This service never commits independently.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.rls_context import set_rls_user_context, set_rls_workspace_context
from app.core.config import settings
from app.services.billing_v2.workspace_entitlements import materialize_workspace_entitlements
from app.models.workspace import Workspace
from app.models.workspace_membership import WorkspaceMembership
from app.services.administration_v2.access_catalog import CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE
from app.services.administration_v2.membership_lifecycle import ensure_initial_membership_assignment


_CREATE_WORKSPACE_WITH_OWNER_SQL = text(
    "SELECT public.ttl_create_workspace_with_owner(:workspace_name, :user_id)"
)

_ALLOWED_WORKSPACE_OVERRIDES = frozenset(
    {
        "plan_code",
        "billing_status",
        "claim_limit",
        "trade_limit",
        "member_limit",
        "storage_limit_mb",
    }
)
_LIMIT_FIELDS = frozenset(
    {"claim_limit", "trade_limit", "member_limit", "storage_limit_mb"}
)
_STRING_FIELDS = frozenset({"plan_code", "billing_status"})


def _validated_workspace_overrides(
    workspace_overrides: Mapping[str, Any] | None,
) -> dict[str, Any]:
    if workspace_overrides is None:
        return {}
    if not isinstance(workspace_overrides, Mapping):
        raise HTTPException(status_code=422, detail="Workspace creation defaults must be a mapping.")

    supplied = dict(workspace_overrides)
    unknown = set(supplied) - _ALLOWED_WORKSPACE_OVERRIDES
    if unknown:
        raise HTTPException(
            status_code=422,
            detail="Unsupported workspace creation fields: " + ", ".join(sorted(unknown)),
        )

    for field in _LIMIT_FIELDS.intersection(supplied):
        value = supplied[field]
        if type(value) is not int or value < 0:
            raise HTTPException(
                status_code=422,
                detail=f"Workspace creation field '{field}' must be a non-negative integer.",
            )

    for field in _STRING_FIELDS.intersection(supplied):
        value = supplied[field]
        if not isinstance(value, str) or not value.strip():
            raise HTTPException(
                status_code=422,
                detail=f"Workspace creation field '{field}' must be a non-empty string.",
            )
        supplied[field] = value.strip()

    return supplied


def provision_workspace_with_owner(
    db: Session,
    *,
    user_id: int,
    workspace_name: str,
    workspace_overrides: Mapping[str, Any] | None = None,
    baseline_reason: str = "Initial customer pre-subscription access baseline.",
    materialize_entitlements: bool = False,
) -> tuple[Workspace, WorkspaceMembership]:
    """Create one workspace and its owner baseline atomically in the caller's transaction.

    ``workspace_overrides`` is reserved for fixed, server-authored compatibility
    defaults on controlled workspace creation, including registration's Sandbox
    baseline. Callers cannot supply these values directly from browser input.
    Callers cannot choose a baseline or any elevated permission through this
    interface: initial access is always ``customer_pre_subscription_v2``.
    """
    if isinstance(user_id, bool):
        raise HTTPException(status_code=422, detail="A valid authenticated user is required.")
    try:
        normalized_user_id = int(user_id)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="A valid authenticated user is required.") from exc
    if normalized_user_id <= 0:
        raise HTTPException(status_code=422, detail="A valid authenticated user is required.")

    normalized_name = str(workspace_name or "").strip()
    if len(normalized_name) < 3 or len(normalized_name) > 200:
        raise HTTPException(
            status_code=422,
            detail="Workspace name must contain between 3 and 200 non-whitespace characters.",
        )

    overrides = _validated_workspace_overrides(workspace_overrides)
    normalized_reason = str(baseline_reason or "").strip()
    if not normalized_reason:
        raise HTTPException(status_code=422, detail="An initial access-baseline reason is required.")

    # The definer function binds its owner argument to ttl.user_id. Establish
    # the authenticated user context before invoking it; do not supply an
    # arbitrary principal or write workspace/membership rows through the ORM.
    set_rls_user_context(db, normalized_user_id)
    returned_workspace_id = db.execute(
        _CREATE_WORKSPACE_WITH_OWNER_SQL,
        {"workspace_name": normalized_name, "user_id": normalized_user_id},
    ).scalar_one()
    try:
        workspace_id = int(returned_workspace_id)
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=503,
            detail="Controlled workspace provisioning did not return a valid workspace identifier.",
        ) from exc
    if workspace_id <= 0:
        raise HTTPException(
            status_code=503,
            detail="Controlled workspace provisioning did not return a valid workspace identifier.",
        )

    # The definer function atomically inserts both records. Verify the active
    # owner membership while still in the authenticated user's membership
    # scope before promoting the transaction to a workspace scope.
    membership = (
        db.query(WorkspaceMembership)
        .filter(
            WorkspaceMembership.workspace_id == workspace_id,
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
            detail="Controlled workspace provisioning did not produce the expected active owner membership.",
        )

    set_rls_workspace_context(db, normalized_user_id, workspace_id)
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise HTTPException(
            status_code=503,
            detail="The newly provisioned workspace could not be resolved in its verified workspace scope.",
        )

    for field, value in overrides.items():
        setattr(workspace, field, value)

    # The materializer reads plan_code and limits through SQL. Persist the
    # server-authored workspace defaults first; SQLAlchemy autoflush is disabled
    # on the runtime sessions, so relying on an implicit flush would materialize
    # the SECURITY DEFINER's legacy starter defaults instead of Sandbox.
    if overrides:
        db.flush()

    assignment = ensure_initial_membership_assignment(
        db,
        membership=membership,
        actor_user_id=normalized_user_id,
        customer_pre_subscription_baseline=True,
        reason=normalized_reason,
    )
    baseline_code = str(getattr(assignment, "baseline_code", "") or "").strip().lower()
    if baseline_code != CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE:
        raise HTTPException(
            status_code=409,
            detail=(
                "Workspace provisioning encountered an unexpected active system baseline; "
                "the transaction must be rolled back rather than widen or replace owner access."
            ),
        )

    materialization_enabled = (
        bool(getattr(settings, "TTL_WORKSPACE_ENTITLEMENT_MATERIALIZATION_V2_ENABLED", False))
        or bool(getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False))
    )
    if materialize_entitlements and materialization_enabled:
        materialize_workspace_entitlements(
            db,
            workspace_id=workspace_id,
            actor_user_id=normalized_user_id,
        )

    db.flush()
    return workspace, membership
