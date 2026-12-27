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
    WorkspaceMemberElevatedPermissionRequest,
)
from app.services.administration_v2.membership_lifecycle import (
    active_assignment_override_domains,
    create_access_assignment,
    ensure_membership_active,
    get_active_assignment,
    retire_assignment,
    serialize_assignment,
    serialize_member,
    transition_membership,
    normalize_domain_access,
)
from app.services.authorization_v2.capabilities import MEMBERSHIP_MANAGE, MEMBERSHIP_READ
from app.services.authorization_v2.member_access_resolver import founder_bootstrap_schema_ready
from app.services.administration_v2.access_catalog import (
    CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE,
    DOMAIN_KEYS,
    require_valid_elevated_permission,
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
    """Create an audited, versioned member-specific nine-domain access revision.

    The linked TTL profile remains immutable and is retained for provenance.
    Existing resource scopes are copied exactly. Elevated grants remain separate:
    retiring the old assignment revokes them with full history retained, and any
    required actions must be requested and independently approved on the new
    assignment.
    """
    _match_workspace(workspace_id, access)
    reason = str(payload.reason or "").strip()
    if len(reason) < 10:
        raise HTTPException(status_code=422, detail="A member access change reason of at least 10 characters is required.")
    if payload.scopes or payload.elevated_permissions:
        raise HTTPException(
            status_code=422,
            detail="This operation changes base domain levels only. Existing scopes are preserved and elevated actions use their separate approval workflow.",
        )

    try:
        access_map = normalize_domain_access(payload.domain_access)
    except HTTPException:
        raise
    if len(payload.domain_access) != len(DOMAIN_KEYS) or {
        str(item.domain) for item in payload.domain_access
    } != set(DOMAIN_KEYS):
        raise HTTPException(
            status_code=422,
            detail="A complete access matrix with exactly one entry for each of the nine domains is required.",
        )

    membership, user = _get_member_or_404(db, workspace_id, user_id)
    ensure_membership_active(membership)
    previous_assignment = get_active_assignment(db, membership.id)
    if previous_assignment is None:
        raise HTTPException(status_code=409, detail="An active access assignment is required before editing member domain access.")
    _reject_system_access_baseline_replacement(
        previous_assignment,
        operation="member-specific domain access changes",
    )
    previous_assignment = (
        db.query(WorkspaceMemberAccessAssignment)
        .filter(
            WorkspaceMemberAccessAssignment.id == previous_assignment.id,
            WorkspaceMemberAccessAssignment.workspace_id == workspace_id,
            WorkspaceMemberAccessAssignment.membership_id == membership.id,
            WorkspaceMemberAccessAssignment.status == "active",
        )
        .with_for_update()
        .one_or_none()
    )
    if previous_assignment is None:
        raise HTTPException(status_code=409, detail="The member's access assignment changed. Refresh and retry.")
    if (
        int(previous_assignment.id) != int(payload.expected_assignment_id)
        or int(previous_assignment.assignment_version) != int(payload.expected_assignment_version)
    ):
        raise HTTPException(
            status_code=409,
            detail="The member's access assignment was updated by another administrator. Refresh the member and retry.",
        )

    previous_access = serialize_assignment(db, previous_assignment)
    previous_matrix = previous_access.get("configured_domain_access") or previous_access.get("domain_access") or {}
    if all(previous_matrix.get(domain, "no_access") == access_map[domain] for domain in DOMAIN_KEYS):
        return {
            **serialize_member(db, membership, user),
            "access_change": {
                "changed": False,
                "previous_assignment_id": int(previous_assignment.id),
                "new_assignment_id": int(previous_assignment.id),
                "assignment_version": int(previous_assignment.assignment_version),
                "revoked_elevated_permissions": 0,
                "elevated_permissions_require_fresh_approval": False,
            },
        }

    now = db.execute(text("SELECT transaction_timestamp()")).scalar_one()
    assignment_expires = previous_assignment.expires_at
    if assignment_expires is not None:
        expiry = assignment_expires if assignment_expires.tzinfo else assignment_expires.replace(tzinfo=timezone.utc)
        now_utc = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
        if expiry <= now_utc:
            raise HTTPException(status_code=409, detail="The member's current access assignment has expired and cannot be revised.")

    existing_base_grants = (
        db.query(WorkspaceDomainAccessGrant)
        .filter(
            WorkspaceDomainAccessGrant.assignment_id == previous_assignment.id,
            WorkspaceDomainAccessGrant.workspace_id == workspace_id,
            WorkspaceDomainAccessGrant.status == "active",
        )
        .with_for_update()
        .all()
    )
    grant_by_scope_id: dict[int, WorkspaceDomainAccessGrant] = {}
    for grant in existing_base_grants:
        scope_id = int(grant.scope_assignment_id)
        if scope_id in grant_by_scope_id:
            raise HTTPException(status_code=409, detail="The member's access assignment contains duplicate active base grants for one scope. Reconcile it before editing.")
        grant_by_scope_id[scope_id] = grant

    active_scope_ids = list(grant_by_scope_id)
    existing_scopes = (
        db.query(WorkspaceAccessScopeAssignment)
        .filter(
            WorkspaceAccessScopeAssignment.assignment_id == previous_assignment.id,
            WorkspaceAccessScopeAssignment.id.in_(active_scope_ids),
        )
        .order_by(WorkspaceAccessScopeAssignment.id.asc())
        .all()
        if active_scope_ids else []
    )
    scope_by_id = {int(row.id): row for row in existing_scopes}
    if set(scope_by_id) != set(active_scope_ids):
        raise HTTPException(status_code=409, detail="An active base grant references a missing resource scope. Reconcile the assignment before editing.")
    mismatched_scope_domains = [
        int(grant.id) for scope_id, grant in grant_by_scope_id.items()
        if str(scope_by_id[scope_id].domain_key or "").strip().lower() != str(grant.domain_key or "").strip().lower()
    ]
    if mismatched_scope_domains:
        raise HTTPException(status_code=409, detail="An active base grant is linked to a scope for a different domain. Reconcile the assignment before editing.")

    scope_domains = {str(row.domain_key) for row in existing_scopes if row.domain_key}
    unscoped_domains = [
        domain for domain in DOMAIN_KEYS
        if access_map[domain] != "no_access" and domain not in scope_domains
    ]
    if unscoped_domains:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "member_access_scope_missing",
                "message": "Access cannot be enabled for a domain without an existing active resource scope. Configure its scope through the governed assignment workflow first.",
                "domains": unscoped_domains,
            },
        )

    now_utc = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    expired_domains: set[str] = set()
    for scope_id, grant in grant_by_scope_id.items():
        row = scope_by_id[scope_id]
        domain = str(row.domain_key or "").strip().lower()
        if domain not in DOMAIN_KEYS or access_map[domain] == "no_access":
            continue
        scope_expiry = row.expires_at
        if scope_expiry is not None and (scope_expiry if scope_expiry.tzinfo else scope_expiry.replace(tzinfo=timezone.utc)) <= now_utc:
            expired_domains.add(domain)
        grant_expiry = grant.expires_at
        if grant_expiry is not None and (grant_expiry if grant_expiry.tzinfo else grant_expiry.replace(tzinfo=timezone.utc)) <= now_utc:
            expired_domains.add(domain)
    if expired_domains:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "member_access_scope_expired",
                "message": "Expired resource scopes or base grants cannot be re-enabled by changing domain access. Re-establish a valid scope through the governed assignment workflow.",
                "domains": sorted(expired_domains),
            },
        )

    preserved_scopes = [
        {
            "scope_kind": row.scope_kind,
            "resource_kind": row.resource_kind,
            "resource_id": row.resource_id,
            "domain": row.domain_key,
            "effective_at": row.effective_at,
            "expires_at": row.expires_at,
            "domain_grant_expires_at": grant_by_scope_id[row.id].expires_at,
        }
        for row in existing_scopes
    ]

    live_elevated = (
        db.query(WorkspaceElevatedPermissionGrant)
        .filter(
            WorkspaceElevatedPermissionGrant.assignment_id == previous_assignment.id,
            WorkspaceElevatedPermissionGrant.status.in_(["pending_approval", "active", "suspended"]),
        )
        .with_for_update()
        .all()
    )
    elevated_history = [
        {
            "grant_id": int(row.id),
            "domain": row.domain_key,
            "action": row.action_key,
            "previous_status": row.status,
        }
        for row in live_elevated
    ]

    prior_versions = (
        db.query(WorkspaceMemberAccessAssignment)
        .filter(
            WorkspaceMemberAccessAssignment.workspace_id == workspace_id,
            WorkspaceMemberAccessAssignment.membership_id == membership.id,
        )
        .all()
    )
    next_version = max((int(row.assignment_version or 0) for row in prior_versions), default=0) + 1
    next_reason = f"Member-specific domain access revision: {reason}"

    try:
        retire_assignment(
            db,
            previous_assignment,
            reason=f"Superseded by access assignment version {next_version}: {reason}",
        )
        new_assignment = create_access_assignment(
            db,
            workspace_id=workspace_id,
            actor_user_id=int(access.user_id),
            membership_id=int(membership.id),
            status="active",
            assignment_version=next_version,
            domain_access=[
                {"domain": domain, "access_level": access_map[domain]}
                for domain in DOMAIN_KEYS
            ],
            scopes=preserved_scopes,
            reason=next_reason,
            expires_at=previous_assignment.expires_at,
            profile_version_id=previous_assignment.profile_version_id,
            default_missing_domain_scopes=False,
        )
        membership.membership_version = max(1, int(membership.membership_version or 1)) + 1
        membership.updated_by_user_id = access.user_id
        membership.updated_at = datetime.now(timezone.utc)
        db.flush()

        log_audit_event(
            db,
            event_type="workspace_member_access_matrix_changed",
            entity_type="workspace_member_access_assignment",
            entity_id=str(new_assignment.id),
            actor_id=str(access.user_id),
            workspace_id=str(workspace_id),
            provenance_scope="WORKSPACE",
            old_state={
                "assignment_id": int(previous_assignment.id),
                "assignment_version": int(previous_assignment.assignment_version),
                "profile_version_id": int(previous_assignment.profile_version_id) if previous_assignment.profile_version_id else None,
                "domain_access": previous_matrix,
            },
            new_state={
                "assignment_id": int(new_assignment.id),
                "assignment_version": int(new_assignment.assignment_version),
                "profile_version_id": int(new_assignment.profile_version_id) if new_assignment.profile_version_id else None,
                "domain_access": access_map,
            },
            metadata={
                "transition_source": "members_v2_member_specific_domain_access",
                "reason": reason,
                "preserved_scope_count": len(preserved_scopes),
                "revoked_elevated_permissions": elevated_history,
                "elevated_permissions_require_fresh_approval": bool(elevated_history),
                "system_access_profile_modified": False,
            },
            commit=False,
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="The member access revision conflicted with another access change. Refresh and retry.") from exc
    except Exception:
        db.rollback()
        raise

    db.refresh(membership)
    return {
        **serialize_member(db, membership, user),
        "access_change": {
            "changed": True,
            "previous_assignment_id": int(previous_assignment.id),
            "new_assignment_id": int(new_assignment.id),
            "assignment_version": int(new_assignment.assignment_version),
            "revoked_elevated_permissions": len(elevated_history),
            "elevated_permissions_require_fresh_approval": bool(elevated_history),
        },
    }


@router.post("/workspaces/{workspace_id}/members/{user_id}/elevated-permissions", status_code=201)
def request_workspace_member_elevated_permission_v2(
    workspace_id: int,
    user_id: int,
    payload: WorkspaceMemberElevatedPermissionRequest,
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
    """Create one pending elevated grant without replacing the member assignment."""
    _match_workspace(workspace_id, access)
    reason = payload.reason.strip()
    if len(reason) < 10:
        raise HTTPException(status_code=422, detail="Elevated permission requests require a reason of at least 10 non-whitespace characters.")
    try:
        domain, action = require_valid_elevated_permission(payload.domain, payload.action)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    # IIS permissions are governed by its case-level reviewer/approver assignment
    # model; the generic member editor must never create or change IIS grants.
    if domain == "iis":
        raise HTTPException(
            status_code=409,
            detail="IIS permissions are managed through investigation-specific authority and case assignments.",
        )

    try:
        membership, _user = _get_member_or_404(db, workspace_id, user_id)
        ensure_membership_active(membership)

        active_assignment = get_active_assignment(db, membership.id)
        if active_assignment is None:
            raise HTTPException(status_code=409, detail="An active access assignment is required before requesting an elevated permission.")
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

        def as_utc(value):
            if value is not None and value.tzinfo is None:
                return value.replace(tzinfo=timezone.utc)
            return value

        now = as_utc(now)
        assignment_starts = as_utc(getattr(assignment, "starts_at", None))
        assignment_expires = as_utc(getattr(assignment, "expires_at", None))
        if assignment_starts is not None and assignment_starts > now:
            raise HTTPException(status_code=409, detail="The active access assignment is not yet effective.")
        if assignment_expires is not None and assignment_expires <= now:
            raise HTTPException(status_code=409, detail="The active access assignment has expired.")

        scope = (
            db.query(WorkspaceAccessScopeAssignment)
            .filter(
                WorkspaceAccessScopeAssignment.id == payload.scope_assignment_id,
                WorkspaceAccessScopeAssignment.assignment_id == assignment.id,
                WorkspaceAccessScopeAssignment.workspace_id == workspace_id,
                WorkspaceAccessScopeAssignment.domain_key == domain,
            )
            .with_for_update()
            .one_or_none()
        )
        if scope is None:
            raise HTTPException(status_code=409, detail="Select a resource scope belonging to this member's active grant in the selected domain.")

        scope_starts = as_utc(getattr(scope, "effective_at", None))
        scope_expires = as_utc(getattr(scope, "expires_at", None))
        if scope_starts is not None and scope_starts > now:
            raise HTTPException(status_code=409, detail="The selected domain scope is not yet effective.")
        if scope_expires is not None and scope_expires <= now:
            raise HTTPException(status_code=409, detail="The selected domain scope has expired.")

        base_grants = (
            db.query(WorkspaceDomainAccessGrant)
            .filter(
                WorkspaceDomainAccessGrant.assignment_id == assignment.id,
                WorkspaceDomainAccessGrant.workspace_id == workspace_id,
                WorkspaceDomainAccessGrant.domain_key == domain,
                WorkspaceDomainAccessGrant.scope_assignment_id == scope.id,
                WorkspaceDomainAccessGrant.access_level == "operating",
                WorkspaceDomainAccessGrant.status == "active",
            )
            .with_for_update()
            .all()
        )
        if len(base_grants) != 1:
            raise HTTPException(status_code=409, detail="A matching active Operating grant is required for the selected domain and scope.")
        base_grant = base_grants[0]
        base_expires = as_utc(getattr(base_grant, "expires_at", None))
        if base_expires is not None and base_expires <= now:
            raise HTTPException(status_code=409, detail="The matching base domain grant has expired.")

        requested_expiry = as_utc(payload.expires_at)
        expiry_bounds = [
            value for value in (assignment_expires, scope_expires, base_expires)
            if value is not None
        ]
        maximum_expiry = min(expiry_bounds) if expiry_bounds else None
        if requested_expiry is not None and requested_expiry <= now:
            raise HTTPException(status_code=422, detail="The requested elevated permission expiry must be in the future.")
        if requested_expiry is not None and maximum_expiry is not None and requested_expiry > maximum_expiry:
            raise HTTPException(status_code=422, detail="The elevated permission cannot outlive its member assignment, domain grant or selected scope.")
        bounded_expiry = requested_expiry or maximum_expiry

        existing = (
            db.query(WorkspaceElevatedPermissionGrant)
            .filter(
                WorkspaceElevatedPermissionGrant.assignment_id == assignment.id,
                WorkspaceElevatedPermissionGrant.workspace_id == workspace_id,
                WorkspaceElevatedPermissionGrant.scope_assignment_id == scope.id,
                WorkspaceElevatedPermissionGrant.domain_key == domain,
                WorkspaceElevatedPermissionGrant.action_key == action,
                WorkspaceElevatedPermissionGrant.status.in_(["pending_approval", "active", "suspended"]),
            )
            .with_for_update()
            .all()
        )
        live_existing = [
            row for row in existing
            if row.expires_at is None or as_utc(row.expires_at) > now
        ]
        if live_existing:
            raise HTTPException(status_code=409, detail="A pending request or live elevated grant already exists for this domain, action and scope.")

        grant = WorkspaceElevatedPermissionGrant(
            grant_key=token_hex(24),
            assignment_id=assignment.id,
            workspace_id=workspace_id,
            domain_key=domain,
            action_key=action,
            scope_assignment_id=scope.id,
            founder_bootstrap_id=None,
            status="pending_approval",
            requested_by_user_id=int(access.user_id),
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
            actor_id=str(access.user_id),
            workspace_id=str(workspace_id),
            provenance_scope="WORKSPACE",
            old_state={"status": None},
            new_state={
                "grant_id": int(grant.id),
                "workspace_id": workspace_id,
                "membership_id": int(membership.id),
                "member_user_id": user_id,
                "requester_user_id": int(access.user_id),
                "assignment_id": int(assignment.id),
                "assignment_version": int(assignment.assignment_version),
                "domain": domain,
                "action": action,
                "scope_assignment_id": int(scope.id),
                "status": "pending_approval",
                "expires_at": bounded_expiry.isoformat() if bounded_expiry else None,
            },
            metadata={"source": "members_v2_edit_identity_access", "assignment_preserved": True},
            commit=False,
        )
        db.commit()
        return {
            "grant_id": int(grant.id),
            "workspace_id": workspace_id,
            "member_user_id": user_id,
            "requested_by_user_id": int(access.user_id),
            "assignment_id": int(assignment.id),
            "assignment_version": int(assignment.assignment_version),
            "domain": domain,
            "action": action,
            "scope_assignment_id": int(scope.id),
            "status": "pending_approval",
            "expires_at": bounded_expiry.isoformat() if bounded_expiry else None,
            "assignment_preserved": True,
            "existing_grants_mutated": False,
        }
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="The elevated permission request conflicted with another change. Refresh and retry.") from exc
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
