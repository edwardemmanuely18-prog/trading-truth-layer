"""Canonical Administration V2 workspace member endpoints.

Registered before the legacy workspaces router so these exact member paths
resolve to V2 without rewriting unrelated workspace APIs.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from datetime import datetime, timezone
from hashlib import sha256
import json
from secrets import token_hex
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.authorization_v2_deps import (
    V2WorkspaceAuthorization,
    require_v2_capability_and_optional_mapped_entitlement,
    require_v2_optional_mapped_entitlement,
    get_v2_workspace_authorization,
    require_v2_elevated_permission,
    require_v2_operating_domain_access,
)
from app.core.db import get_db
from app.services.notifications_v2.administration_membership_publisher import (
    publish_workspace_member_lifecycle_changed_after_commit,
)
from app.models.user import User
from app.models.workspace import Workspace
from app.models.workspace_membership import WorkspaceMembership
from app.models.workspace_member_access_assignment import WorkspaceMemberAccessAssignment
from app.models.workspace_domain_access_grant import WorkspaceDomainAccessGrant
from app.models.workspace_elevated_permission_grant import WorkspaceElevatedPermissionGrant
from app.models.workspace_access_scope_assignment import WorkspaceAccessScopeAssignment
from app.models.workspace_founder_bootstrap import WorkspaceFounderBootstrap
from app.schemas.administration_v2_members import (
    WorkspaceMemberAccessReplace,
    WorkspaceMemberIdentityUpdate,
    WorkspaceMemberLifecycleUpdate,
    FounderAuthorityBootstrapInput,
    WorkspaceSelfPtlApprovalRequest,
)
from app.services.administration_v2.membership_lifecycle import (
    create_access_assignment,
    ensure_membership_active,
    get_active_assignment,
    retire_assignment,
    serialize_assignment,
    serialize_member,
    transition_membership,
)
from app.services.authorization_v2.capabilities import MEMBERSHIP_MANAGE, MEMBERSHIP_READ
from app.services.authorization_v2.member_access_resolver import founder_bootstrap_schema_ready
from app.services.administration_v2.access_catalog import (
    CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE,
    ELEVATED_PERMISSION_DOMAIN_ACTIONS,
    SYSTEM_ACCESS_BASELINE_CODES,
    WORKSPACE_OWNER_BASELINE_CODE,
    WORKSPACE_OWNER_BASELINE_CODES,
)
from app.services.audit_service import log_audit_event
from app.services.entitlements_v2.contracts import EntitlementError
from app.services.entitlements_v2.membership_capacity import (
    commit_active_seat,
    reserve_active_seat,
)

router = APIRouter(tags=["administration-v2-members"])

_ADMINISTER_MEMBERS = require_v2_elevated_permission("administration", "administer")
_MEMBERS_MANAGE_ENTITLEMENT = require_v2_optional_mapped_entitlement(
    "feature.administration.members.manage",
    "operation",
    "feature.administration.members.manage",
)


def _reject_system_access_baseline_replacement(assignment, *, operation: str) -> None:
    """Reject ordinary replacement of a registered immutable system baseline."""
    baseline_code = str(getattr(assignment, "baseline_code", "") or "").strip().lower()
    if assignment is None or baseline_code not in SYSTEM_ACCESS_BASELINE_CODES:
        return

    if baseline_code == CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE:
        baseline_label = "Customer pre-subscription"
        workflow = "governed baseline-transition"
    elif baseline_code in WORKSPACE_OWNER_BASELINE_CODES:
        baseline_label = "Workspace Owner"
        workflow = "governed ownership-transfer"
    else:
        baseline_label = "Canonical system access"
        workflow = "governed baseline-transition"

    raise HTTPException(
        status_code=409,
        detail=(
            f"The active {baseline_label} baseline assignment ({baseline_code}) is immutable through ordinary member "
            f"{operation}. Use the {workflow} workflow; assignment {assignment.id} and its grant history are preserved."
        ),
    )


def _protect_owner_baseline(db: Session, membership: WorkspaceMembership, *, operation: str) -> None:
    """Preserve the historical helper name while protecting every system baseline.

    Workspace Owner V1/V2 and the customer pre-subscription baseline are all
    immutable through ordinary membership lifecycle changes. Founder-bootstrap
    eligibility remains separately and explicitly restricted to Workspace Owner V2.
    """
    assignment = get_active_assignment(db, membership.id)
    _reject_system_access_baseline_replacement(assignment, operation=operation)


def _founder_bootstrap_status(db: Session, access: V2WorkspaceAuthorization) -> dict:
    assignment = get_active_assignment(db, access.membership.id)
    eligible = bool(
        str(access.membership.membership_status or "").lower() == "active"
        and str(access.membership.role or "").strip().lower() == "owner"
        and assignment is not None
        and str(getattr(assignment, "baseline_code", "") or "").lower() == WORKSPACE_OWNER_BASELINE_CODE
        and int(assignment.id) == int(access.effective_access.assignment_id)
    )
    if not founder_bootstrap_schema_ready(db):
        return {
            "workspace_id": int(access.workspace_id),
            "eligible": False,
            "completed": False,
            "bootstrap_id": None,
            "bootstrap_created_at": None,
            "assignment_id": int(assignment.id) if assignment is not None else None,
            "assignment_version": int(assignment.assignment_version) if assignment is not None else None,
            "baseline_code": getattr(assignment, "baseline_code", None) if assignment is not None else None,
            "schema_ready": False,
            "status": "PENDING_DATABASE_INTEGRATION",
        }
    completed = db.query(WorkspaceFounderBootstrap).filter(
        WorkspaceFounderBootstrap.workspace_id == access.workspace_id
    ).first()
    if completed is not None and int(completed.founder_user_id) != int(access.user_id):
        eligible = False
    return {
        "workspace_id": int(access.workspace_id),
        "eligible": bool(eligible and completed is None),
        "completed": completed is not None,
        "bootstrap_id": int(completed.id) if completed is not None else None,
        "bootstrap_created_at": completed.created_at.isoformat() if completed and completed.created_at else None,
        "assignment_id": int(assignment.id) if assignment is not None else None,
        "assignment_version": int(assignment.assignment_version) if assignment is not None else None,
        "baseline_code": getattr(assignment, "baseline_code", None) if assignment is not None else None,
        "schema_ready": True,
        "status": "READY",
    }


def _match_workspace(workspace_id: int, access: V2WorkspaceAuthorization) -> None:
    if int(workspace_id) != int(access.workspace_id):
        raise HTTPException(status_code=403, detail="Workspace authorization scope mismatch.")


def _get_member_or_404(
    db: Session,
    workspace_id: int,
    user_id: int,
) -> tuple[WorkspaceMembership, User]:
    """Resolve a workspace member without locking the target user's row.

    The membership is locked because member lifecycle/access mutations must
    serialize against that membership. The User row is read separately. A
    joined ``FOR UPDATE`` locks both relations; under the Users RLS UPDATE
    policy, an administrator cannot lock another user's identity row, even
    though the workspace-scoped SELECT policy permits reading that user.
    """
    membership = (
        db.query(WorkspaceMembership)
        .filter(
            WorkspaceMembership.workspace_id == workspace_id,
            WorkspaceMembership.user_id == user_id,
        )
        .with_for_update()
        .first()
    )
    if membership is None:
        raise HTTPException(status_code=404, detail="Workspace membership not found.")

    # Read the directory identity under its SELECT policy; do not request a
    # row lock on users, whose UPDATE policy intentionally limits self-updates.
    user = db.query(User).filter(User.id == membership.user_id).first()
    if user is None:
        # Preserve the endpoint's non-disclosing not-found response if the
        # membership-to-user referential invariant is unexpectedly broken.
        raise HTTPException(status_code=404, detail="Workspace membership not found.")
    return membership, user


def _require_last_owner_preserved(
    db: Session,
    membership: WorkspaceMembership,
    target_status: str,
) -> None:
    if target_status == "active" or str(membership.role or "").lower() != "owner":
        return
    active_owners = (
        db.query(WorkspaceMembership)
        .filter(
            WorkspaceMembership.workspace_id == membership.workspace_id,
            WorkspaceMembership.role == "owner",
            WorkspaceMembership.membership_status == "active",
        )
        .count()
    )
    if active_owners <= 1:
        raise HTTPException(
            status_code=409,
            detail="The workspace must retain at least one active owner. Assign another owner before suspending or revoking this one.",
        )


@router.get("/workspaces/{workspace_id}/members")
def list_workspace_members_v2(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            MEMBERSHIP_READ,
            "feature.administration.page.members.access",
            "subdomain",
            "administration:members",
        )
    ),
):
    _match_workspace(workspace_id, access)
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise HTTPException(status_code=404, detail="Workspace not found.")
    rows = (
        db.query(WorkspaceMembership, User)
        .join(User, User.id == WorkspaceMembership.user_id)
        .filter(WorkspaceMembership.workspace_id == workspace_id)
        .order_by(WorkspaceMembership.id.asc())
        .all()
    )
    members = [serialize_member(db, membership, user) for membership, user in rows]
    return {
        "workspace_id": workspace_id,
        "members": members,
        "counts": {
            "total": len(members),
            "active": sum(1 for row in members if row["membership_status"] == "active"),
            "suspended": sum(1 for row in members if row["membership_status"] == "suspended"),
            "revoked": sum(1 for row in members if row["membership_status"] == "revoked"),
        },
    }


@router.get("/workspaces/{workspace_id}/authorization/me")
def get_my_workspace_authorization_v2(
    workspace_id: int,
    access: V2WorkspaceAuthorization = Depends(get_v2_workspace_authorization),
):
    """Expose only the caller's effective V2 authority for accurate UI visibility."""
    _match_workspace(workspace_id, access)
    effective = access.effective_access
    return {
        "workspace_id": int(workspace_id),
        "membership_id": int(access.membership.id),
        "membership_status": access.membership.membership_status,
        "assignment_id": int(effective.assignment_id),
        "assignment_version": int(effective.assignment_version),
        "domain_access": dict(effective.domain_access),
        "elevated_actions": [list(item) for item in sorted(effective.elevated_actions)],
        "resource_domain_access": [
            {"domain": key[0], "scope_kind": key[1], "resource_kind": key[2], "resource_id": key[3], "access_level": value}
            for key, value in sorted(effective.resource_domain_access.items())
        ],
        "resource_scoped_actions": [list(item) for item in sorted(effective.resource_scoped_actions)],
        "capabilities": sorted(effective.capabilities),
    }


@router.get("/workspaces/{workspace_id}/members/founder-bootstrap/status")
def get_founder_bootstrap_status_v2(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            MEMBERSHIP_MANAGE,
            "feature.administration.page.members.access",
            "subdomain",
            "administration:members",
        )
    ),
):
    _match_workspace(workspace_id, access)
    return _founder_bootstrap_status(db, access)


@router.post("/workspaces/{workspace_id}/members/founder-bootstrap", status_code=201)
def bootstrap_workspace_founder_authority_v2(
    workspace_id: int,
    payload: FounderAuthorityBootstrapInput,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            MEMBERSHIP_MANAGE,
            "feature.administration.page.members.access",
            "subdomain",
            "administration:members",
        )
    ),
):
    """One-time, workspace-local provisioning for the designated V2 owner.

    This is the only self-provisioning exception. It requires the canonical
    active owner baseline and never retires or rewrites that base assignment.
    Ordinary member elevated requests remain independently approved.
    """
    _match_workspace(workspace_id, access)
    if not founder_bootstrap_schema_ready(db):
        raise HTTPException(
            status_code=503,
            detail={
                "code": "founder_bootstrap_schema_not_ready",
                "message": "Founder authority bootstrap is unavailable until the approved Phase 1A database integration is completed.",
            },
        )
    reason = str(payload.reason or "").strip()
    if len(reason) < 10:
        raise HTTPException(status_code=422, detail="Founder bootstrap requires an auditable reason of at least 10 characters.")

    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).with_for_update().first()
    if workspace is None:
        raise HTTPException(status_code=404, detail="Workspace not found.")
    membership = (
        db.query(WorkspaceMembership)
        .filter(
            WorkspaceMembership.id == access.membership.id,
            WorkspaceMembership.workspace_id == workspace_id,
            WorkspaceMembership.user_id == access.user_id,
        )
        .with_for_update()
        .first()
    )
    if (
        membership is None
        or str(membership.membership_status or "").lower() != "active"
        or str(membership.role or "").strip().lower() != "owner"
    ):
        raise HTTPException(status_code=403, detail="Founder bootstrap is restricted to the active designated owner of this workspace.")

    assignment = (
        db.query(WorkspaceMemberAccessAssignment)
        .filter(
            WorkspaceMemberAccessAssignment.id == access.effective_access.assignment_id,
            WorkspaceMemberAccessAssignment.workspace_id == workspace_id,
            WorkspaceMemberAccessAssignment.membership_id == membership.id,
            WorkspaceMemberAccessAssignment.status == "active",
        )
        .with_for_update()
        .first()
    )
    if (
        assignment is None
        or str(assignment.baseline_code or "").strip().lower() != WORKSPACE_OWNER_BASELINE_CODE
        or int(assignment.assignment_version) != int(access.effective_access.assignment_version)
    ):
        raise HTTPException(status_code=409, detail="The canonical Workspace Owner V2 assignment could not be verified; no bootstrap was performed.")

    existing = db.query(WorkspaceFounderBootstrap).filter(
        WorkspaceFounderBootstrap.workspace_id == workspace_id
    ).first()
    if existing is not None:
        raise HTTPException(status_code=409, detail="Founder authority has already been bootstrapped for this workspace.")

    # Keep application timestamps aligned with PostgreSQL RLS predicates.
    # PostgreSQL now() is transaction_timestamp(), fixed when this request's
    # transaction began in the V2 authorization dependency. A later Python
    # wall-clock timestamp can compare greater than that value and fail the
    # founder-grant INSERT WITH CHECK.
    now = db.execute(text("SELECT transaction_timestamp()")).scalar_one()
    if assignment.starts_at and (assignment.starts_at.replace(tzinfo=assignment.starts_at.tzinfo or timezone.utc) > now):
        raise HTTPException(status_code=409, detail="The owner baseline assignment is not yet effective.")
    if assignment.expires_at and (assignment.expires_at.replace(tzinfo=assignment.expires_at.tzinfo or timezone.utc) <= now):
        raise HTTPException(status_code=409, detail="The owner baseline assignment has expired.")

    # Require an intact full 9-domain Operating owner matrix with domain-bound workspace scopes.
    scopes = (
        db.query(WorkspaceAccessScopeAssignment)
        .filter(
            WorkspaceAccessScopeAssignment.assignment_id == assignment.id,
            WorkspaceAccessScopeAssignment.workspace_id == workspace_id,
            WorkspaceAccessScopeAssignment.scope_kind == "workspace",
        )
        .all()
    )
    scope_by_domain = {str(row.domain_key): row for row in scopes if row.domain_key}
    base_grants = (
        db.query(WorkspaceDomainAccessGrant)
        .filter(
            WorkspaceDomainAccessGrant.assignment_id == assignment.id,
            WorkspaceDomainAccessGrant.workspace_id == workspace_id,
            WorkspaceDomainAccessGrant.status == "active",
        )
        .all()
    )
    by_domain = {str(row.domain_key): row for row in base_grants}
    domains = set(ELEVATED_PERMISSION_DOMAIN_ACTIONS.keys())
    if (
        len(scopes) != 9 or len(base_grants) != 9
        or len(scope_by_domain) != 9 or len(by_domain) != 9
        or set(scope_by_domain) != domains or set(by_domain) != domains
    ):
        raise HTTPException(status_code=409, detail="The owner baseline must contain exactly one workspace scope and one active base grant for each of the nine domains, with no duplicate or resource-only rows.")
    for domain in sorted(domains):
        scope = scope_by_domain[domain]
        grant = by_domain[domain]
        if (
            int(grant.scope_assignment_id) != int(scope.id)
            or str(grant.access_level).lower() != "operating"
            or not (grant.expires_at is None or grant.expires_at.replace(tzinfo=grant.expires_at.tzinfo or timezone.utc) > now)
            or not (scope.effective_at is None or scope.effective_at.replace(tzinfo=scope.effective_at.tzinfo or timezone.utc) <= now)
            or not (scope.expires_at is None or scope.expires_at.replace(tzinfo=scope.expires_at.tzinfo or timezone.utc) > now)
        ):
            raise HTTPException(status_code=409, detail=f"Owner baseline invariant failed for domain '{domain}'.")

    manifest = [
        {"domain": domain, "action": action}
        for domain in sorted(ELEVATED_PERMISSION_DOMAIN_ACTIONS)
        for action in sorted(ELEVATED_PERMISSION_DOMAIN_ACTIONS[domain])
    ]
    manifest_json = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
    manifest_digest = sha256(manifest_json.encode("utf-8")).hexdigest()
    bootstrap_key = token_hex(32)
    row = WorkspaceFounderBootstrap(
        bootstrap_key=bootstrap_key,
        workspace_id=workspace_id,
        membership_id=membership.id,
        founder_user_id=access.user_id,
        assignment_id=assignment.id,
        assignment_version=assignment.assignment_version,
        permission_manifest_json=manifest_json,
        permission_manifest_sha256=manifest_digest,
        reason=reason,
        created_by_user_id=access.user_id,
    )
    try:
        db.add(row)
        db.flush()
        created_grants = []
        for item in manifest:
            domain, action = item["domain"], item["action"]
            created = WorkspaceElevatedPermissionGrant(
                grant_key=token_hex(24),
                assignment_id=assignment.id,
                workspace_id=workspace_id,
                domain_key=domain,
                action_key=action,
                scope_assignment_id=scope_by_domain[domain].id,
                founder_bootstrap_id=row.id,
                status="active",
                requested_by_user_id=access.user_id,
                granted_by_user_id=access.user_id,
                approved_by_user_id=None,
                decided_by_user_id=access.user_id,
                decided_at=now,
                effective_at=now,
                reason=reason,
                decision_reason=f"founder_bootstrap_v1:{bootstrap_key}:one-time founder authority bootstrap",
                expires_at=None,
            )
            db.add(created)
            created_grants.append(created)
        log_audit_event(
            db,
            event_type="workspace_founder_authority_bootstrapped",
            entity_type="workspace_founder_bootstrap",
            entity_id=str(row.id),
            actor_id=str(access.user_id),
            workspace_id=str(workspace_id),
            new_state={
                "bootstrap_id": int(row.id),
                "bootstrap_key": bootstrap_key,
                "membership_id": int(membership.id),
                "founder_user_id": int(access.user_id),
                "assignment_id": int(assignment.id),
                "assignment_version": int(assignment.assignment_version),
                "baseline_code": assignment.baseline_code,
                "permission_manifest_sha256": manifest_digest,
                "permission_count": len(manifest),
            },
            metadata={"source": "founder_bootstrap_v1", "reason": reason},
            commit=False,
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Founder bootstrap already exists or conflicts with the current workspace state.") from exc
    except Exception:
        db.rollback()
        raise

    return {
        "workspace_id": workspace_id,
        "bootstrap_id": int(row.id),
        "founder_user_id": int(access.user_id),
        "membership_id": int(membership.id),
        "assignment_id": int(assignment.id),
        "assignment_version": int(assignment.assignment_version),
        "baseline_code": assignment.baseline_code,
        "permissions_granted": manifest,
        "permission_count": len(manifest),
        "permission_manifest_sha256": manifest_digest,
        "created_at": row.created_at.isoformat() if row.created_at else now.isoformat(),
        "assignment_preserved": True,
        "independent_approval_policy_unchanged": True,
    }


@router.patch("/workspaces/{workspace_id}/members/{user_id}")
def update_workspace_member_identity_v2(
    workspace_id: int,
    user_id: int,
    payload: WorkspaceMemberIdentityUpdate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            MEMBERSHIP_MANAGE,
            "feature.administration.page.members.access",
            "subdomain",
            "administration:members",
        )
    ),
    _administer: V2WorkspaceAuthorization = Depends(_ADMINISTER_MEMBERS),
    _commercial_operation: V2WorkspaceAuthorization = Depends(_MEMBERS_MANAGE_ENTITLEMENT),
):
    _match_workspace(workspace_id, access)
    membership, user = _get_member_or_404(db, workspace_id, user_id)
    ensure_membership_active(membership)
    changes = payload.dict(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=400, detail="No member identity fields were supplied.")
    for field, value in changes.items():
        setattr(membership, field, value.strip() if isinstance(value, str) else value)
    membership.updated_by_user_id = access.user_id
    membership.membership_version = max(1, int(membership.membership_version or 1)) + 1
    db.flush()
    db.commit()
    db.refresh(membership)
    return serialize_member(db, membership, user)


@router.patch("/workspaces/{workspace_id}/members/{user_id}/lifecycle")
def update_workspace_member_lifecycle_v2(
    workspace_id: int,
    user_id: int,
    payload: WorkspaceMemberLifecycleUpdate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            MEMBERSHIP_MANAGE,
            "feature.administration.page.members.access",
            "subdomain",
            "administration:members",
        )
    ),
    _administer: V2WorkspaceAuthorization = Depends(_ADMINISTER_MEMBERS),
    _commercial_operation: V2WorkspaceAuthorization = Depends(_MEMBERS_MANAGE_ENTITLEMENT),
):
    _match_workspace(workspace_id, access)
    membership, user = _get_member_or_404(db, workspace_id, user_id)
    if payload.membership_status != "active":
        _protect_owner_baseline(db, membership, operation="lifecycle changes")
    if membership.user_id == access.user_id and payload.membership_status != "active":
        raise HTTPException(status_code=409, detail="You cannot suspend or revoke your own workspace membership.")
    _require_last_owner_preserved(db, membership, payload.membership_status)

    current_status = str(membership.membership_status or "active").strip().lower()
    next_version = max(1, int(membership.membership_version or 1)) + 1
    seat_reservation = None
    try:
        # Only a suspended -> active transition adds an active seat. Repeating
        # an already-active request, or suspending/revoking a member, does not.
        if current_status == "suspended" and payload.membership_status == "active":
            seat_reservation = reserve_active_seat(
                db,
                workspace_id=workspace_id,
                operation_key="workspace_membership.reactivate",
                operation_reference=f"{membership.id}:{next_version}",
                idempotency_key=f"workspace-membership-reactivate:{membership.id}:v{next_version}",
                actor_user_id=access.user_id,
            )

        lifecycle_audit = transition_membership(
            db,
            membership=membership,
            target_status=payload.membership_status,
            actor_user_id=access.user_id,
            reason=payload.reason,
        )
        # Flush the ORM lifecycle mutation before the capacity adapter runs
        # SQL against workspace_memberships. The reservation and mutation
        # still remain inside the same uncommitted transaction.
        db.flush()
        # The source membership is now active in this same transaction. The
        # capacity adapter recounts it before the reservation is finalized.
        commit_active_seat(
            db,
            workspace_id=workspace_id,
            reservation=seat_reservation,
            actor_user_id=access.user_id,
        )
        db.commit()
    except EntitlementError as exc:
        db.rollback()
        raise HTTPException(
            status_code=exc.http_status,
            detail={
                "code": exc.code,
                "message": "The workspace active-seat quota could not be satisfied.",
            },
        ) from exc
    except Exception:
        db.rollback()
        raise

    if lifecycle_audit is not None:
        publish_workspace_member_lifecycle_changed_after_commit(
            db,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
            audit_event_id=int(lifecycle_audit.id),
        )
    db.refresh(membership)
    return serialize_member(db, membership, user)


@router.delete("/workspaces/{workspace_id}/members/{user_id}")
def revoke_workspace_member_v2(
    workspace_id: int,
    user_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            MEMBERSHIP_MANAGE,
            "feature.administration.page.members.access",
            "subdomain",
            "administration:members",
        )
    ),
    _administer: V2WorkspaceAuthorization = Depends(_ADMINISTER_MEMBERS),
    _commercial_operation: V2WorkspaceAuthorization = Depends(_MEMBERS_MANAGE_ENTITLEMENT),
):
    _match_workspace(workspace_id, access)
    membership, user = _get_member_or_404(db, workspace_id, user_id)
    _protect_owner_baseline(db, membership, operation="revocation")
    if membership.user_id == access.user_id:
        raise HTTPException(status_code=409, detail="You cannot revoke your own workspace membership.")
    _require_last_owner_preserved(db, membership, "revoked")
    try:
        lifecycle_audit = transition_membership(
            db,
            membership=membership,
            target_status="revoked",
            actor_user_id=access.user_id,
            reason="Membership revoked by a workspace administrator.",
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    if lifecycle_audit is not None:
        publish_workspace_member_lifecycle_changed_after_commit(
            db,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
            audit_event_id=int(lifecycle_audit.id),
        )
    return {
        "revoked": True,
        "workspace_id": workspace_id,
        "user_id": user_id,
        "membership_status": "revoked",
        "email": user.email,
    }


@router.get("/workspaces/{workspace_id}/members/{user_id}/access")
def get_workspace_member_access_v2(
    workspace_id: int,
    user_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            MEMBERSHIP_READ,
            "feature.administration.page.members.access",
            "subdomain",
            "administration:members",
        )
    ),
):
    _match_workspace(workspace_id, access)
    membership, _user = _get_member_or_404(db, workspace_id, user_id)
    return {
        "workspace_id": workspace_id,
        "user_id": user_id,
        "membership_status": membership.membership_status or "active",
        **serialize_assignment(db, get_active_assignment(db, membership.id)),
    }


@router.put("/workspaces/{workspace_id}/members/{user_id}/access")
def replace_workspace_member_access_v2(
    workspace_id: int,
    user_id: int,
    payload: WorkspaceMemberAccessReplace,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            MEMBERSHIP_MANAGE,
            "feature.administration.page.members.access",
            "subdomain",
            "administration:members",
        )
    ),
    _administer: V2WorkspaceAuthorization = Depends(_ADMINISTER_MEMBERS),
    _commercial_operation: V2WorkspaceAuthorization = Depends(_MEMBERS_MANAGE_ENTITLEMENT),
):
    _match_workspace(workspace_id, access)
    membership, user = _get_member_or_404(db, workspace_id, user_id)
    ensure_membership_active(membership)
    previous = get_active_assignment(db, membership.id)
    # Retain the explicit Workspace Owner V2 identity check required by the
    # founder-authority contract, while the shared guard protects every
    # registered immutable system baseline, including customer onboarding.
    replacement_operation = "access replacement through the ordinary Members endpoint"
    if (
        previous is not None
        and str(getattr(previous, "baseline_code", "") or "").strip().lower()
        == WORKSPACE_OWNER_BASELINE_CODE
    ):
        replacement_operation = (
            "access replacement of the canonical Workspace Owner V2 baseline "
            "through the ordinary Members endpoint"
        )
    _reject_system_access_baseline_replacement(
        previous,
        operation=replacement_operation,
    )
    versions = (
        db.query(WorkspaceMemberAccessAssignment)
        .filter(WorkspaceMemberAccessAssignment.membership_id == membership.id)
        .all()
    )
    next_version = max([row.assignment_version for row in versions] or [0]) + 1
    if previous is not None:
        retire_assignment(db, previous, reason=payload.reason)
    assignment = create_access_assignment(
        db,
        workspace_id=workspace_id,
        actor_user_id=access.user_id,
        membership_id=membership.id,
        status="active",
        assignment_version=next_version,
        domain_access=payload.domain_access,
        scopes=payload.scopes,
        elevated_permissions=payload.elevated_permissions,
        reason=payload.reason,
    )
    membership.membership_version = max(1, int(membership.membership_version or 1)) + 1
    membership.updated_by_user_id = access.user_id
    db.commit()
    db.refresh(membership)
    return serialize_member(db, membership, user)


@router.get("/workspaces/{workspace_id}/members/me/elevated-permissions")
def get_self_ptl_approval_status_v2(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_operating_domain_access("public_trust_layer")
    ),
):
    """Read the authenticated member's PTL Approve request state within PTL Operating scope."""
    _match_workspace(workspace_id, access)
    actor_id = int(access.user_id)
    membership, _user = _get_member_or_404(db, workspace_id, actor_id)
    ensure_membership_active(membership)

    assignment = get_active_assignment(db, membership.id)
    if assignment is None or assignment.workspace_id != workspace_id or assignment.status != "active":
        raise HTTPException(status_code=409, detail="An active workspace access assignment is required.")

    operating_grants = (
        db.query(WorkspaceDomainAccessGrant)
        .filter(
            WorkspaceDomainAccessGrant.assignment_id == assignment.id,
            WorkspaceDomainAccessGrant.workspace_id == workspace_id,
            WorkspaceDomainAccessGrant.domain_key == "public_trust_layer",
            WorkspaceDomainAccessGrant.access_level == "operating",
            WorkspaceDomainAccessGrant.status == "active",
        )
        .all()
    )
    if len(operating_grants) != 1:
        raise HTTPException(status_code=409, detail="PTL Operating access must resolve to exactly one active domain grant.")

    base_grant = operating_grants[0]
    scope = (
        db.query(WorkspaceAccessScopeAssignment)
        .filter(
            WorkspaceAccessScopeAssignment.id == base_grant.scope_assignment_id,
            WorkspaceAccessScopeAssignment.assignment_id == assignment.id,
            WorkspaceAccessScopeAssignment.workspace_id == workspace_id,
        )
        .one_or_none()
    )
    if (
        scope is None
        or scope.scope_kind != "workspace"
        or scope.resource_kind is not None
        or scope.resource_id is not None
        or scope.domain_key not in (None, "public_trust_layer")
    ):
        raise HTTPException(status_code=409, detail="PTL Operating does not have one valid workspace-wide scope.")

    now = db.execute(text("SELECT transaction_timestamp()")).scalar_one()
    if base_grant.expires_at is not None and base_grant.expires_at <= now:
        raise HTTPException(status_code=409, detail="PTL Operating access has expired.")
    if scope.expires_at is not None and scope.expires_at <= now:
        raise HTTPException(status_code=409, detail="The PTL workspace scope has expired.")

    grants = (
        db.query(WorkspaceElevatedPermissionGrant)
        .filter(
            WorkspaceElevatedPermissionGrant.assignment_id == assignment.id,
            WorkspaceElevatedPermissionGrant.workspace_id == workspace_id,
            WorkspaceElevatedPermissionGrant.scope_assignment_id == scope.id,
            WorkspaceElevatedPermissionGrant.domain_key == "public_trust_layer",
            WorkspaceElevatedPermissionGrant.action_key == "approve",
        )
        .order_by(WorkspaceElevatedPermissionGrant.created_at.desc(), WorkspaceElevatedPermissionGrant.id.desc())
        .all()
    )
    live = [
        row for row in grants
        if row.status in ("pending_approval", "active")
        and (row.expires_at is None or row.expires_at > now)
    ]
    if len(live) > 1:
        raise HTTPException(status_code=409, detail="Multiple live PTL Approve grants exist for this assignment and scope; review is required.")
    latest = live[0] if live else (grants[0] if grants else None)
    latest_status = latest.status if latest is not None else None
    if latest is not None and latest.expires_at is not None and latest.expires_at <= now and latest_status in ("pending_approval", "active"):
        latest_status = "expired"

    return {
        "eligible": True,
        "can_request": latest_status not in ("pending_approval", "active"),
        "workspace_id": workspace_id,
        "membership_id": int(membership.id),
        "requester_user_id": actor_id,
        "assignment_id": int(assignment.id),
        "assignment_version": int(assignment.assignment_version),
        "domain": "public_trust_layer",
        "action": "approve",
        "grant_id": int(latest.id) if latest is not None else None,
        "requested_by_user_id": int(latest.requested_by_user_id) if latest is not None else None,
        "status": latest_status,
        "expires_at": latest.expires_at.isoformat() if latest is not None and latest.expires_at is not None else None,
    }

@router.post("/workspaces/{workspace_id}/members/me/elevated-permissions")
def request_self_ptl_approval_v2(
    workspace_id: int,
    payload: WorkspaceSelfPtlApprovalRequest,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_operating_domain_access("public_trust_layer")
    ),
):
    """Request PTL Approve for the authenticated member without replacing access."""
    _match_workspace(workspace_id, access)
    reason = payload.reason.strip()
    if len(reason) < 10:
        raise HTTPException(status_code=422, detail="Provide a non-blank justification of at least 10 characters.")
    if "approve" not in ELEVATED_PERMISSION_DOMAIN_ACTIONS.get("public_trust_layer", frozenset()):
        raise HTTPException(status_code=500, detail="PTL Approve is not enabled in the Administration V2 permission catalogue.")
    actor_id = int(access.user_id)
    try:
        membership, _user = _get_member_or_404(db, workspace_id, actor_id)
        membership = (
            db.query(WorkspaceMembership)
            .filter(
                WorkspaceMembership.id == membership.id,
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == actor_id,
            )
            .with_for_update()
            .one_or_none()
        )
        if membership is None:
            raise HTTPException(status_code=404, detail="Authenticated workspace membership was not found.")
        ensure_membership_active(membership)

        active_assignment = get_active_assignment(db, membership.id)
        if active_assignment is None:
            raise HTTPException(status_code=409, detail="An active access assignment is required before requesting PTL Approve.")
        assignment = (
            db.query(WorkspaceMemberAccessAssignment)
            .filter(
                WorkspaceMemberAccessAssignment.id == active_assignment.id,
                WorkspaceMemberAccessAssignment.membership_id == membership.id,
                WorkspaceMemberAccessAssignment.workspace_id == workspace_id,
                WorkspaceMemberAccessAssignment.status == "active",
            )
            .with_for_update()
            .one_or_none()
        )
        if assignment is None:
            raise HTTPException(status_code=409, detail="The member's active assignment changed. Refresh and retry.")

        now = db.execute(text("SELECT transaction_timestamp()")).scalar_one()
        if getattr(assignment, "effective_at", None) is not None and assignment.effective_at > now:
            raise HTTPException(status_code=409, detail="The active assignment is not yet effective.")
        if getattr(assignment, "expires_at", None) is not None and assignment.expires_at <= now:
            raise HTTPException(status_code=409, detail="The active assignment has expired.")

        operating_grants = (
            db.query(WorkspaceDomainAccessGrant)
            .filter(
                WorkspaceDomainAccessGrant.assignment_id == assignment.id,
                WorkspaceDomainAccessGrant.workspace_id == workspace_id,
                WorkspaceDomainAccessGrant.domain_key == "public_trust_layer",
                WorkspaceDomainAccessGrant.access_level == "operating",
                WorkspaceDomainAccessGrant.status == "active",
            )
            .with_for_update()
            .all()
        )
        if len(operating_grants) != 1:
            raise HTTPException(status_code=409, detail="PTL Operating access must resolve to exactly one active domain grant.")
        base_grant = operating_grants[0]
        scope = (
            db.query(WorkspaceAccessScopeAssignment)
            .filter(
                WorkspaceAccessScopeAssignment.id == base_grant.scope_assignment_id,
                WorkspaceAccessScopeAssignment.assignment_id == assignment.id,
                WorkspaceAccessScopeAssignment.workspace_id == workspace_id,
            )
            .with_for_update()
            .one_or_none()
        )
        if (
            scope is None
            or scope.scope_kind != "workspace"
            or scope.resource_kind is not None
            or scope.resource_id is not None
            or scope.domain_key not in (None, "public_trust_layer")
        ):
            raise HTTPException(status_code=409, detail="PTL Operating does not have one valid workspace-wide scope; no request was created.")

        for temporal_row, label in ((base_grant, "PTL Operating grant"), (scope, "PTL scope")):
            effective_at = getattr(temporal_row, "effective_at", None)
            expires_at = getattr(temporal_row, "expires_at", None)
            if effective_at is not None and effective_at > now:
                raise HTTPException(status_code=409, detail=f"The {label} is not yet effective.")
            if expires_at is not None and expires_at <= now:
                raise HTTPException(status_code=409, detail=f"The {label} has expired.")

        existing = (
            db.query(WorkspaceElevatedPermissionGrant)
            .filter(
                WorkspaceElevatedPermissionGrant.assignment_id == assignment.id,
                WorkspaceElevatedPermissionGrant.workspace_id == workspace_id,
                WorkspaceElevatedPermissionGrant.scope_assignment_id == scope.id,
                WorkspaceElevatedPermissionGrant.domain_key == "public_trust_layer",
                WorkspaceElevatedPermissionGrant.action_key == "approve",
                WorkspaceElevatedPermissionGrant.status.in_(["pending_approval", "active"]),
            )
            .with_for_update()
            .all()
        )
        live_existing = [
            row for row in existing
            if row.expires_at is None or row.expires_at > now
        ]
        if live_existing:
            raise HTTPException(status_code=409, detail="A PTL Approve request or active grant already exists for this assignment and scope.")

        expiries = [
            value for value in (
                getattr(assignment, "expires_at", None),
                getattr(base_grant, "expires_at", None),
                getattr(scope, "expires_at", None),
            ) if value is not None
        ]
        bounded_expiry = min(expiries) if expiries else None
        grant = WorkspaceElevatedPermissionGrant(
            grant_key=token_hex(24),
            assignment_id=assignment.id,
            workspace_id=workspace_id,
            domain_key="public_trust_layer",
            action_key="approve",
            scope_assignment_id=scope.id,
            founder_bootstrap_id=None,
            status="pending_approval",
            requested_by_user_id=actor_id,
            granted_by_user_id=None,
            approved_by_user_id=None,
            decided_by_user_id=None,
            decided_at=None,
            decision_reason=None,
            reason=reason,
            effective_at=None,
            expires_at=bounded_expiry,
        )
        db.add(grant)
        db.flush()
        log_audit_event(
            db,
            event_type="workspace_elevated_permission_requested",
            entity_type="workspace_elevated_permission_grant",
            entity_id=str(grant.id),
            actor_id=str(actor_id),
            workspace_id=str(workspace_id),
            provenance_scope="WORKSPACE",
            old_state={"status": None},
            new_state={
                "grant_id": int(grant.id),
                "workspace_id": workspace_id,
                "membership_id": int(membership.id),
                "requester_user_id": actor_id,
                "assignment_id": int(assignment.id),
                "assignment_version": int(assignment.assignment_version),
                "domain": "public_trust_layer",
                "action": "approve",
                "scope_assignment_id": int(scope.id),
                "status": "pending_approval",
                "expires_at": bounded_expiry.isoformat() if bounded_expiry else None,
            },
            metadata={"source": "members_v2_self_service_request", "assignment_replaced": False},
            commit=False,
        )
        db.commit()
        return {
            "grant_id": int(grant.id),
            "workspace_id": workspace_id,
            "requester_user_id": actor_id,
            "assignment_id": int(assignment.id),
            "assignment_version": int(assignment.assignment_version),
            "domain": "public_trust_layer",
            "action": "approve",
            "status": "pending_approval",
            "expires_at": bounded_expiry.isoformat() if bounded_expiry else None,
            "assignment_preserved": True,
            "existing_grants_mutated": False,
        }
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="The PTL Approve request conflicted with a concurrent change. Refresh and retry.")
    except Exception:
        db.rollback()
        raise

@router.get("/workspaces/{workspace_id}/members/{user_id}/history")
def get_workspace_member_access_history_v2(
    workspace_id: int,
    user_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            MEMBERSHIP_READ,
            "feature.administration.page.members.access",
            "subdomain",
            "administration:members",
        )
    ),
):
    """Return immutable access-assignment versions and available lifecycle markers.

    This endpoint deliberately does not query audit_events because the agreed
    audit_events RLS/SELECT privilege work is deferred to the later security
    stage. Full event-log browsing will be enabled in that stage.
    """
    _match_workspace(workspace_id, access)
    membership, _user = _get_member_or_404(db, workspace_id, user_id)
    assignments = (
        db.query(WorkspaceMemberAccessAssignment)
        .filter(WorkspaceMemberAccessAssignment.membership_id == membership.id)
        .order_by(WorkspaceMemberAccessAssignment.assignment_version.desc())
        .all()
    )
    return {
        "workspace_id": workspace_id,
        "user_id": user_id,
        "membership_status": membership.membership_status or "active",
        "lifecycle_markers": {
            "created_at": membership.created_at.isoformat() if membership.created_at else None,
            "activated_at": membership.activated_at.isoformat() if membership.activated_at else None,
            "suspended_at": membership.suspended_at.isoformat() if membership.suspended_at else None,
            "revoked_at": membership.revoked_at.isoformat() if membership.revoked_at else None,
            "updated_at": membership.updated_at.isoformat() if membership.updated_at else None,
            "latest_reason": membership.status_reason,
        },
        "access_assignment_versions": [serialize_assignment(db, item) for item in assignments],
        "event_log_available": False,
        "event_log_note": "Detailed audit-event retrieval is deferred to the agreed database security stage.",
    }
