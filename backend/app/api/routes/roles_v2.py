"""Canonical Roles & Permissions V2 endpoints.

Profiles define immutable nine-domain base-access templates. They are not a
replacement for Members V2 identity/lifecycle and do not embed elevated grants.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.authorization_v2_deps import (
    V2WorkspaceAuthorization,
    require_v2_capability_and_optional_mapped_entitlement,
    require_v2_optional_mapped_entitlement,
    require_v2_elevated_permission,
)
from app.core.db import get_db
from app.core.rls_context import set_rls_workspace_context
from app.services.audit_service import log_audit_event
from app.services.notifications_v2.administration_membership_publisher import (
    publish_workspace_access_profile_assigned_after_commit,
    publish_elevated_permission_decision_after_commit,
)
from app.schemas.administration_v2_roles import (
    AccessProfileArchiveInput,
    AccessProfileAssignmentInput,
    AccessProfileCreateInput,
    AccessProfileVersionCreateInput,
    AccessProfileVersionRetireInput,
    AccessElevatedDecisionInput,
)
from app.services.administration_v2.commercial_entitlements import (
    get_administration_role_model,
    require_custom_role_governance,
    require_profile_type_entitlement,
    require_profile_version_entitlement,
    require_standard_role_profiles,
)
from app.services.administration_v2.access_profiles import (
    archive_custom_profile,
    assign_profile_to_member,
    create_custom_profile,
    create_profile_version,
    get_access_profile,
    list_access_profiles,
    list_member_access_assignments,
    permission_architecture,
    publish_profile_version,
    retire_profile_version,
)
from app.services.authorization_v2.errors import AuthorizationV2Error
from app.services.authorization_v2.capabilities import (
    MEMBERSHIP_MANAGE,
    MEMBERSHIP_READ,
    ROLE_MANAGE,
    ROLE_READ,
)
from app.models.workspace_elevated_permission_grant import WorkspaceElevatedPermissionGrant
from app.models.workspace_access_profile import WorkspaceAccessProfile
from app.models.workspace_access_profile_version import WorkspaceAccessProfileVersion
from app.models.workspace_access_profile_domain_grant import WorkspaceAccessProfileDomainGrant
from app.models.workspace_member_access_assignment import WorkspaceMemberAccessAssignment
from app.models.workspace_membership import WorkspaceMembership
from app.models.workspace_access_scope_assignment import WorkspaceAccessScopeAssignment
from app.models.workspace_domain_access_grant import WorkspaceDomainAccessGrant
from app.services.administration_v2.access_catalog import ELEVATED_PERMISSION_DOMAIN_ACTIONS, SYSTEM_ACCESS_BASELINE_CODES, require_valid_elevated_permission, require_supported_stored_elevated_permission

router = APIRouter(tags=["administration-v2-roles"])

_ADMINISTER_ROLES = require_v2_elevated_permission("administration", "administer")
_ROLES_CONFIGURE_ENTITLEMENT = require_v2_optional_mapped_entitlement(
    "feature.administration.roles.configure",
    "operation",
    "feature.administration.roles.configure",
)


def _match_workspace(workspace_id: int, access: V2WorkspaceAuthorization) -> None:
    if int(workspace_id) != int(access.workspace_id):
        raise HTTPException(status_code=403, detail="Workspace authorization scope mismatch.")


def _require_extra_capability(access: V2WorkspaceAuthorization, capability: str) -> None:
    from app.api.authorization_v2_deps import _workspace_authorization_request
    try:
        access.service.require(access.context, _workspace_authorization_request(access, capability))
    except (AuthorizationV2Error, PermissionError, ValueError) as exc:
        raise HTTPException(status_code=403, detail="The authenticated principal is not authorized for this V2 capability.") from exc


def _workspace_administrator_has_decision_authority(
    db: Session, *, workspace_id: int, user_id: int,
) -> bool:
    """Verify the canonical Workspace Administrator baseline for this workspace.

    This is a narrow delegated role for deciding other members' elevated
    permission requests. It does not create an Administration:approve grant
    or confer any other elevated action.
    """
    now = datetime.now(timezone.utc)
    rows = (
        db.query(WorkspaceMembership, WorkspaceMemberAccessAssignment)
        .join(WorkspaceMemberAccessAssignment, WorkspaceMemberAccessAssignment.membership_id == WorkspaceMembership.id)
        .filter(
            WorkspaceMembership.workspace_id == workspace_id,
            WorkspaceMembership.user_id == user_id,
            WorkspaceMembership.membership_status == "active",
            WorkspaceMemberAccessAssignment.workspace_id == workspace_id,
            WorkspaceMemberAccessAssignment.status == "active",
        )
        .order_by(WorkspaceMemberAccessAssignment.assignment_version.desc(), WorkspaceMemberAccessAssignment.id.desc())
        .all()
    )
    # Multiple active assignments are an invalid/ambiguous state; fail closed.
    if len(rows) != 1:
        return False
    membership, assignment = rows[0]
    # The sole active assignment must be a published-profile assignment.
    # A parallel legacy/manual assignment makes the identity ambiguous.
    if assignment.profile_version_id is None:
        return False

    assignment_start = _normalize_datetime(assignment.starts_at)
    assignment_expiry = _normalize_datetime(assignment.expires_at)
    if (assignment_start and assignment_start > now) or (assignment_expiry and assignment_expiry <= now):
        return False

    profile_row = (
        db.query(WorkspaceAccessProfileVersion, WorkspaceAccessProfile)
        .join(WorkspaceAccessProfile, WorkspaceAccessProfile.id == WorkspaceAccessProfileVersion.profile_id)
        .filter(
            WorkspaceAccessProfileVersion.id == assignment.profile_version_id,
            WorkspaceAccessProfileVersion.status.in_(["published", "retired"]),
            WorkspaceAccessProfile.profile_type == "system",
            WorkspaceAccessProfile.profile_code == "workspace_administrator",
            WorkspaceAccessProfile.workspace_id.is_(None),
            WorkspaceAccessProfile.status == "active",
        )
        .first()
    )
    if profile_row is None:
        return False
    profile_version, _profile = profile_row

    # The canonical profile itself must grant Administration: Operating.
    baseline_grant = db.query(WorkspaceAccessProfileDomainGrant.id).filter(
        WorkspaceAccessProfileDomainGrant.profile_version_id == profile_version.id,
        WorkspaceAccessProfileDomainGrant.domain_key == "administration",
        WorkspaceAccessProfileDomainGrant.access_level == "operating",
    ).first()
    if baseline_grant is None:
        return False

    # Eligibility is determined by the canonical profile baseline and the
    # member's currently effective workspace-wide Operating grant below.
    # Do not reject solely because a legacy grant is labelled "override":
    # equivalent Operating grants can be present on older profile assignments.
    # Require the member's currently effective grant to remain workspace-wide
    # Administration: Operating. A restricted, expired, suspended or changed
    # assignment cannot retain delegated decision authority.
    effective_rows = (
        db.query(WorkspaceDomainAccessGrant, WorkspaceAccessScopeAssignment)
        .join(WorkspaceAccessScopeAssignment, WorkspaceAccessScopeAssignment.id == WorkspaceDomainAccessGrant.scope_assignment_id)
        .filter(
            WorkspaceDomainAccessGrant.assignment_id == assignment.id,
            WorkspaceDomainAccessGrant.workspace_id == workspace_id,
            WorkspaceDomainAccessGrant.domain_key == "administration",
            WorkspaceDomainAccessGrant.status == "active",
            WorkspaceAccessScopeAssignment.assignment_id == assignment.id,
            WorkspaceAccessScopeAssignment.workspace_id == workspace_id,
            WorkspaceAccessScopeAssignment.scope_kind == "workspace",
            WorkspaceAccessScopeAssignment.domain_key == "administration",
        )
        .all()
    )
    effective_levels: set[str] = set()
    for grant, scope in effective_rows:
        grant_expiry = _normalize_datetime(grant.expires_at)
        scope_start = _normalize_datetime(scope.effective_at)
        scope_expiry = _normalize_datetime(scope.expires_at)
        if grant_expiry and grant_expiry <= now:
            continue
        if scope_start and scope_start > now:
            continue
        if scope_expiry and scope_expiry <= now:
            continue
        level = str(grant.access_level or "").strip().lower()
        if level in {"no_access", "read_only", "operating"}:
            effective_levels.add(level)

    # Match the canonical resolver: conflicting workspace-wide levels fail
    # closed instead of allowing an Operating grant to win by precedence.
    return effective_levels == {"operating"}


def _require_workspace_administrator_decision_authority(
    db: Session, *, workspace_id: int, user_id: int,
) -> None:
    if not _workspace_administrator_has_decision_authority(
        db, workspace_id=workspace_id, user_id=user_id,
    ):
        raise HTTPException(
            status_code=403,
            detail="Only an active Workspace Administrator with workspace-wide Administration Operating access may decide elevated permission requests.",
        )


def _reject_self_or_beneficiary_decision(
    *, actor_user_id: int, requester_user_id: int | None, beneficiary_user_id: int, decision: str,
) -> None:
    if requester_user_id is not None and int(requester_user_id) == int(actor_user_id):
        raise HTTPException(
            status_code=409,
            detail=f"Separation of duties prohibits {decision} an elevated permission request you submitted.",
        )
    if int(beneficiary_user_id) == int(actor_user_id):
        raise HTTPException(
            status_code=409,
            detail=f"Separation of duties prohibits {decision} an elevated permission request for your own membership.",
        )


def _commit_or_conflict(db: Session, detail: str = "The requested profile operation conflicts with existing data.") -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=detail) from exc


def _reject_system_access_baseline_profile_replacement(active_assignment) -> None:
    """Prevent Roles & Permissions from replacing a canonical system baseline."""
    baseline_code = str(getattr(active_assignment, "baseline_code", "") or "").strip().lower()
    if active_assignment is not None and baseline_code in SYSTEM_ACCESS_BASELINE_CODES:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Roles & Permissions cannot replace canonical system access baseline '{baseline_code}'. "
                "The assignment and its grant history are preserved; use the governed baseline-transition workflow."
            ),
        )


def _decision_reason(value: str) -> str:
    reason = str(value or "").strip()
    if len(reason) < 10:
        raise HTTPException(status_code=422, detail="Elevated permission decisions require a reason of at least 10 non-whitespace characters.")
    return reason


def _record_elevated_permission_decision_audit(
    db: Session,
    *,
    grant: WorkspaceElevatedPermissionGrant,
    actor_user_id: int,
    previous_status: str,
    decision: str,
):
    """Append immutable decision evidence in the source grant transaction.

    Free-form decision/revocation reasons are deliberately excluded from this
    audit payload and from the subsequent notification envelope.
    """
    return log_audit_event(
        db,
        event_type="workspace_elevated_permission_decision_recorded",
        entity_type="workspace_elevated_permission_grant",
        entity_id=str(grant.id),
        actor_id=str(actor_user_id),
        workspace_id=str(grant.workspace_id),
        provenance_scope="WORKSPACE",
        old_state={"status": previous_status},
        new_state={
            "status": str(grant.status),
            "decision": decision,
            "decided_by_user_id": int(actor_user_id),
            "decided_at": grant.decided_at.isoformat() if grant.decided_at else None,
        },
        metadata={"transition_source": "administration_v2_roles"},
        commit=False,
    )


def _publish_committed_decision(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    audit_event,
) -> None:
    if audit_event is None or audit_event.id is None:
        raise RuntimeError("ADMINISTRATION_DECISION_AUDIT_ID_MISSING")
    publish_elevated_permission_decision_after_commit(
        db,
        workspace_id=workspace_id,
        actor_user_id=actor_user_id,
        audit_event_id=int(audit_event.id),
    )


def _normalize_datetime(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _database_transaction_timestamp(db: Session) -> datetime:
    """Return PostgreSQL's transaction timestamp for trigger-consistent decisions.

    PostgreSQL NOW()/transaction_timestamp() is fixed at transaction start.
    Application wall-clock timestamps generated later in the request can be
    slightly ahead of it and are rejected by the governed transition trigger.
    Use the database's own transaction clock for every timestamp participating
    in the same lifecycle update.
    """
    value = db.execute(text("SELECT transaction_timestamp()")).scalar_one()
    normalized = _normalize_datetime(value)
    if normalized is None:
        raise RuntimeError("ELEVATED_PERMISSION_TRANSACTION_TIMESTAMP_UNAVAILABLE")
    return normalized


def _bind_verified_decision_actor_context(
    db: Session,
    *,
    workspace_id: int,
    access: V2WorkspaceAuthorization,
) -> None:
    """Re-establish and verify the authenticated actor's transaction-local RLS identity.

    The decision endpoint performs the independent Workspace Administrator
    check first. Before changing a grant, bind the same verified actor and
    workspace to the exact database transaction used by the SECURITY DEFINER
    lifecycle trigger. This prevents stale or rolled-over transaction context
    from being mistaken for the requester/beneficiary by the trigger.
    """
    set_rls_workspace_context(db, access.user_id, workspace_id)
    actor_id, scoped_workspace_id = db.execute(
        text(
            "SELECT "
            "NULLIF(current_setting('ttl.user_id', true), '')::integer, "
            "NULLIF(current_setting('ttl.workspace_id', true), '')::integer"
        )
    ).one()
    if int(actor_id or 0) != int(access.user_id) or int(scoped_workspace_id or 0) != int(workspace_id):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "elevated_decision_actor_context_mismatch",
                "message": "The authenticated decision-maker context could not be confirmed for this workspace transaction. No permission change was applied.",
            },
        )


def _elevated_grant_for_decision(db: Session, workspace_id: int, grant_id: int):
    row = (
        db.query(WorkspaceElevatedPermissionGrant, WorkspaceMemberAccessAssignment, WorkspaceMembership)
        .join(WorkspaceMemberAccessAssignment, WorkspaceMemberAccessAssignment.id == WorkspaceElevatedPermissionGrant.assignment_id)
        .join(WorkspaceMembership, WorkspaceMembership.id == WorkspaceMemberAccessAssignment.membership_id)
        .filter(
            WorkspaceElevatedPermissionGrant.id == grant_id,
            WorkspaceElevatedPermissionGrant.workspace_id == workspace_id,
            WorkspaceMemberAccessAssignment.workspace_id == workspace_id,
            WorkspaceMembership.workspace_id == workspace_id,
        )
        .with_for_update()
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Elevated permission request not found for an active workspace member.")
    grant, assignment, membership = row
    try:
        require_supported_stored_elevated_permission(grant.domain_key, grant.action_key)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail="The stored elevated permission domain/action pair is not supported by the current V2 catalogue.") from exc
    if membership.membership_status != "active" or assignment.status != "active":
        raise HTTPException(status_code=409, detail="Elevated permission decisions require an active member and active access assignment.")
    now = datetime.now(timezone.utc)
    starts_at = _normalize_datetime(assignment.starts_at)
    assignment_expiry = _normalize_datetime(assignment.expires_at)
    if starts_at and starts_at > now:
        raise HTTPException(status_code=409, detail="The member access assignment is not yet effective.")
    if assignment_expiry and assignment_expiry <= now:
        raise HTTPException(status_code=409, detail="The member access assignment has expired.")
    scope = db.query(WorkspaceAccessScopeAssignment).filter(
        WorkspaceAccessScopeAssignment.id == grant.scope_assignment_id,
        WorkspaceAccessScopeAssignment.assignment_id == assignment.id,
        WorkspaceAccessScopeAssignment.workspace_id == workspace_id,
        WorkspaceAccessScopeAssignment.domain_key == grant.domain_key,
    ).first()
    if scope is None:
        raise HTTPException(status_code=409, detail="Elevated permission scope could not be verified.")
    scope_start = _normalize_datetime(scope.effective_at)
    scope_expiry = _normalize_datetime(scope.expires_at)
    grant_expiry = _normalize_datetime(grant.expires_at)
    if scope_start and scope_start > now:
        raise HTTPException(status_code=409, detail="Elevated permission scope is not yet effective.")
    if scope_expiry and scope_expiry <= now:
        raise HTTPException(status_code=409, detail="Elevated permission scope has expired.")
    if grant_expiry and grant_expiry <= now:
        raise HTTPException(status_code=409, detail="Elevated permission request has expired.")
    return grant, assignment, membership, scope


def _elevated_decision_response(grant: WorkspaceElevatedPermissionGrant) -> dict:
    return {
        "grant_id": int(grant.id),
        "workspace_id": int(grant.workspace_id),
        "assignment_id": int(grant.assignment_id),
        "domain": grant.domain_key,
        "action": grant.action_key,
        "status": grant.status,
        "requested_by_user_id": int(grant.requested_by_user_id),
        "approved_by_user_id": int(grant.approved_by_user_id) if grant.approved_by_user_id else None,
        "granted_by_user_id": int(grant.granted_by_user_id) if grant.granted_by_user_id else None,
        "decided_by_user_id": int(grant.decided_by_user_id) if grant.decided_by_user_id else None,
        "decided_at": grant.decided_at.isoformat() if grant.decided_at else None,
        "decision_reason": grant.decision_reason,
        "revoked_at": grant.revoked_at.isoformat() if grant.revoked_at else None,
        "revocation_reason": grant.revocation_reason,
    }


@router.get("/workspaces/{workspace_id}/roles/permission-architecture")
def get_roles_permission_architecture(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        ROLE_READ,
        "feature.administration.page.roles_permissions.access",
        "subdomain",
        "administration:roles_permissions",
    )),
):
    _match_workspace(workspace_id, access)
    return {
        "workspace_id": workspace_id,
        "commercial_role_model": get_administration_role_model(db, workspace_id=workspace_id)
        if db is not None else None,
        **permission_architecture(),
        "can_approve_elevated_permissions": _workspace_administrator_has_decision_authority(
            db, workspace_id=workspace_id, user_id=access.user_id,
        ),
        "elevated_permission_domain_actions": {key: sorted(value) for key, value in ELEVATED_PERMISSION_DOMAIN_ACTIONS.items()},
    }


@router.get("/workspaces/{workspace_id}/roles/profiles")
def get_workspace_access_profiles(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        ROLE_READ,
        "feature.administration.page.roles_permissions.access",
        "subdomain",
        "administration:roles_permissions",
    )),
):
    _match_workspace(workspace_id, access)
    require_standard_role_profiles(db, workspace_id=workspace_id)
    role_model = get_administration_role_model(db, workspace_id=workspace_id)
    profiles = list_access_profiles(db, workspace_id)
    if role_model == "standard_profiles":
        profiles = [item for item in profiles if item["profile_type"] == "system"]
    return {
        "workspace_id": workspace_id,
        "profiles": profiles,
        "counts": {
            "system": sum(1 for item in profiles if item["profile_type"] == "system"),
            "custom": sum(1 for item in profiles if item["profile_type"] == "custom"),
            "active": sum(1 for item in profiles if item["status"] == "active"),
            "archived": sum(1 for item in profiles if item["status"] == "archived"),
        },
        "system_templates_seeded": sum(1 for item in profiles if item["profile_type"] == "system" and item["status"] == "active") == 8 and sum(1 for item in profiles if item["profile_type"] == "system" and item["status"] == "archived") == 1,
    }


@router.get("/workspaces/{workspace_id}/roles/profiles/{profile_id}")
def get_workspace_access_profile(
    workspace_id: int,
    profile_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        ROLE_READ,
        "feature.administration.page.roles_permissions.access",
        "subdomain",
        "administration:roles_permissions",
    )),
):
    _match_workspace(workspace_id, access)
    profile = get_access_profile(db, workspace_id, profile_id)
    require_profile_type_entitlement(
        db, workspace_id=workspace_id, profile_type=profile["profile_type"]
    )
    return profile


@router.post("/workspaces/{workspace_id}/roles/profiles", status_code=201)
def create_workspace_access_profile(
    workspace_id: int,
    payload: AccessProfileCreateInput,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        ROLE_MANAGE,
        "feature.administration.page.roles_permissions.access",
        "subdomain",
        "administration:roles_permissions",
    )),
    _administer: V2WorkspaceAuthorization = Depends(_ADMINISTER_ROLES),
    _commercial_operation: V2WorkspaceAuthorization = Depends(_ROLES_CONFIGURE_ENTITLEMENT),
):
    _match_workspace(workspace_id, access)
    require_custom_role_governance(db, workspace_id=workspace_id)
    profile = create_custom_profile(
        db,
        workspace_id=workspace_id,
        actor_user_id=access.user_id,
        profile_code=payload.profile_code,
        name=payload.name,
        description=payload.description,
        change_reason=payload.change_reason,
        domain_access=payload.domain_access,
    )
    _commit_or_conflict(db, "A custom access profile with this code already exists.")
    return get_access_profile(db, workspace_id, int(profile.id))


@router.post("/workspaces/{workspace_id}/roles/profiles/{profile_id}/versions", status_code=201)
def create_workspace_access_profile_version(
    workspace_id: int,
    profile_id: int,
    payload: AccessProfileVersionCreateInput,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        ROLE_MANAGE,
        "feature.administration.page.roles_permissions.access",
        "subdomain",
        "administration:roles_permissions",
    )),
    _administer: V2WorkspaceAuthorization = Depends(_ADMINISTER_ROLES),
    _commercial_operation: V2WorkspaceAuthorization = Depends(_ROLES_CONFIGURE_ENTITLEMENT),
):
    _match_workspace(workspace_id, access)
    require_custom_role_governance(db, workspace_id=workspace_id)
    version = create_profile_version(
        db,
        workspace_id=workspace_id,
        profile_id=profile_id,
        actor_user_id=access.user_id,
        change_reason=payload.change_reason,
        domain_access=payload.domain_access,
    )
    _commit_or_conflict(db, "A profile version could not be created because of a concurrent profile update.")
    return get_access_profile(db, workspace_id, profile_id)


@router.post("/workspaces/{workspace_id}/roles/profiles/{profile_id}/versions/{version_id}/publish")
def publish_workspace_access_profile_version(
    workspace_id: int,
    profile_id: int,
    version_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        ROLE_MANAGE,
        "feature.administration.page.roles_permissions.access",
        "subdomain",
        "administration:roles_permissions",
    )),
    _administer: V2WorkspaceAuthorization = Depends(_ADMINISTER_ROLES),
    _commercial_operation: V2WorkspaceAuthorization = Depends(_ROLES_CONFIGURE_ENTITLEMENT),
):
    _match_workspace(workspace_id, access)
    require_custom_role_governance(db, workspace_id=workspace_id)
    publish_profile_version(db, workspace_id=workspace_id, profile_id=profile_id, version_id=version_id, actor_user_id=access.user_id)
    _commit_or_conflict(db)
    return get_access_profile(db, workspace_id, profile_id)


@router.post("/workspaces/{workspace_id}/roles/profiles/{profile_id}/versions/{version_id}/retire")
def retire_workspace_access_profile_version(
    workspace_id: int,
    profile_id: int,
    version_id: int,
    payload: AccessProfileVersionRetireInput,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        ROLE_MANAGE,
        "feature.administration.page.roles_permissions.access",
        "subdomain",
        "administration:roles_permissions",
    )),
    _administer: V2WorkspaceAuthorization = Depends(_ADMINISTER_ROLES),
    _commercial_operation: V2WorkspaceAuthorization = Depends(_ROLES_CONFIGURE_ENTITLEMENT),
):
    _match_workspace(workspace_id, access)
    require_custom_role_governance(db, workspace_id=workspace_id)
    retire_profile_version(db, workspace_id=workspace_id, profile_id=profile_id, version_id=version_id, actor_user_id=access.user_id, reason=payload.reason)
    _commit_or_conflict(db)
    return get_access_profile(db, workspace_id, profile_id)


@router.post("/workspaces/{workspace_id}/roles/profiles/{profile_id}/archive")
def archive_workspace_access_profile(
    workspace_id: int,
    profile_id: int,
    payload: AccessProfileArchiveInput,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        ROLE_MANAGE,
        "feature.administration.page.roles_permissions.access",
        "subdomain",
        "administration:roles_permissions",
    )),
    _administer: V2WorkspaceAuthorization = Depends(_ADMINISTER_ROLES),
    _commercial_operation: V2WorkspaceAuthorization = Depends(_ROLES_CONFIGURE_ENTITLEMENT),
):
    _match_workspace(workspace_id, access)
    require_custom_role_governance(db, workspace_id=workspace_id)
    profile = archive_custom_profile(db, workspace_id=workspace_id, profile_id=profile_id, actor_user_id=access.user_id, reason=payload.reason)
    _commit_or_conflict(db)
    return get_access_profile(db, workspace_id, int(profile.id))


@router.get("/workspaces/{workspace_id}/roles/member-assignments")
def get_workspace_member_access_assignments(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        ROLE_READ,
        "feature.administration.page.roles_permissions.access",
        "subdomain",
        "administration:roles_permissions",
    )),
):
    _match_workspace(workspace_id, access)
    _require_extra_capability(access, MEMBERSHIP_READ)
    return {
        "workspace_id": workspace_id,
        "assignments": list_member_access_assignments(db, workspace_id),
        "note": "This is the current assignment projection. Profile assignments and elevated-permission decisions are also recorded as workspace-scoped audit evidence.",
    }


@router.post("/workspaces/{workspace_id}/roles/members/{user_id}/profile-assignments", status_code=201)
def apply_access_profile_to_member(
    workspace_id: int,
    user_id: int,
    payload: AccessProfileAssignmentInput,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        ROLE_MANAGE,
        "feature.administration.page.roles_permissions.access",
        "subdomain",
        "administration:roles_permissions",
    )),
    _administer: V2WorkspaceAuthorization = Depends(_ADMINISTER_ROLES),
    _commercial_operation: V2WorkspaceAuthorization = Depends(_ROLES_CONFIGURE_ENTITLEMENT),
):
    _match_workspace(workspace_id, access)
    _require_extra_capability(access, MEMBERSHIP_MANAGE)
    target_membership = db.query(WorkspaceMembership).filter(
        WorkspaceMembership.workspace_id == workspace_id,
        WorkspaceMembership.user_id == user_id,
    ).first()
    previous_assignment = None
    if target_membership is not None:
        previous_assignment = db.query(WorkspaceMemberAccessAssignment).filter(
            WorkspaceMemberAccessAssignment.workspace_id == workspace_id,
            WorkspaceMemberAccessAssignment.membership_id == target_membership.id,
            WorkspaceMemberAccessAssignment.status == "active",
        ).first()
        _reject_system_access_baseline_profile_replacement(previous_assignment)
    require_profile_version_entitlement(
        db,
        workspace_id=workspace_id,
        profile_version_id=payload.profile_version_id,
    )
    assignment = assign_profile_to_member(
        db,
        workspace_id=workspace_id,
        user_id=user_id,
        profile_version_id=payload.profile_version_id,
        actor_user_id=access.user_id,
        reason=payload.reason,
        overrides=payload.overrides,
        scopes=payload.scopes,
    )
    profile_audit = log_audit_event(
        db,
        event_type="workspace_access_profile_assigned",
        entity_type="workspace_member_access_assignment",
        entity_id=str(assignment.id),
        actor_id=str(access.user_id),
        workspace_id=str(workspace_id),
        provenance_scope="WORKSPACE",
        old_state={
            "assignment_id": int(previous_assignment.id) if previous_assignment is not None else None,
            "assignment_version": int(previous_assignment.assignment_version) if previous_assignment is not None else None,
        },
        new_state={
            "assignment_id": int(assignment.id),
            "assignment_version": int(assignment.assignment_version),
            "profile_version_id": int(assignment.profile_version_id),
            "membership_id": int(assignment.membership_id),
            "membership_version": int(target_membership.membership_version) if target_membership is not None else None,
            "assignment_status": str(assignment.status),
        },
        metadata={"transition_source": "administration_v2_roles"},
        commit=False,
    )
    _commit_or_conflict(db, "The profile assignment conflicts with an existing active member assignment.")
    publish_workspace_access_profile_assigned_after_commit(
        db,
        workspace_id=workspace_id,
        actor_user_id=access.user_id,
        audit_event_id=int(profile_audit.id),
    )
    return {
        "workspace_id": workspace_id,
        "user_id": user_id,
        "assignment_id": int(assignment.id),
        "assignment_version": int(assignment.assignment_version),
        "profile_version_id": int(assignment.profile_version_id),
        "assignment_source": assignment.assignment_source,
        "assignment_status": assignment.status,
        "elevated_permissions_inherited": False,
        "note": "Applying a profile replaces the prior base-access assignment. Elevated privileges are not included in profile versions and must be governed separately through Members.",
    }


@router.post("/workspaces/{workspace_id}/roles/elevated-permissions/{grant_id}/approve")
def approve_workspace_elevated_permission(
    workspace_id: int,
    grant_id: int,
    payload: AccessElevatedDecisionInput,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        ROLE_MANAGE,
        "feature.administration.page.roles_permissions.access",
        "subdomain",
        "administration:roles_permissions",
    )),
):
    _match_workspace(workspace_id, access)
    _require_extra_capability(access, MEMBERSHIP_MANAGE)
    _require_workspace_administrator_decision_authority(db, workspace_id=workspace_id, user_id=access.user_id)
    _bind_verified_decision_actor_context(db, workspace_id=workspace_id, access=access)
    decision_at = _database_transaction_timestamp(db)
    grant, assignment, membership, _scope = _elevated_grant_for_decision(db, workspace_id, grant_id)
    if grant.status != "pending_approval":
        raise HTTPException(status_code=409, detail="Only pending elevated permission requests can be approved.")
    previous_status = str(grant.status)
    base_grant = db.query(WorkspaceDomainAccessGrant).filter(
        WorkspaceDomainAccessGrant.assignment_id == assignment.id,
        WorkspaceDomainAccessGrant.workspace_id == workspace_id,
        WorkspaceDomainAccessGrant.domain_key == grant.domain_key,
        WorkspaceDomainAccessGrant.scope_assignment_id == _scope.id,
        WorkspaceDomainAccessGrant.status == "active",
        WorkspaceDomainAccessGrant.access_level.in_(["read_only", "operating"]),
    ).first()
    if base_grant is None:
        raise HTTPException(status_code=409, detail="An elevated permission cannot be approved without a matching active Read-only or Operating base grant in the same domain and scope.")
    base_expiry = _normalize_datetime(base_grant.expires_at)
    if base_expiry and base_expiry <= decision_at:
        raise HTTPException(status_code=409, detail="The underlying base domain grant has expired.")
    _reject_self_or_beneficiary_decision(
        actor_user_id=access.user_id,
        requester_user_id=grant.requested_by_user_id,
        beneficiary_user_id=membership.user_id,
        decision="approving",
    )
    grant.status = "active"
    grant.approved_by_user_id = access.user_id
    grant.granted_by_user_id = access.user_id
    grant.effective_at = decision_at
    grant.decided_by_user_id = access.user_id
    grant.decided_at = decision_at
    grant.decision_reason = _decision_reason(payload.reason)
    decision_audit = _record_elevated_permission_decision_audit(
        db,
        grant=grant,
        actor_user_id=access.user_id,
        previous_status=previous_status,
        decision="APPROVED",
    )
    _commit_or_conflict(db, "The elevated permission approval conflicted with another decision.")
    _publish_committed_decision(
        db, workspace_id=workspace_id, actor_user_id=access.user_id,
        audit_event=decision_audit,
    )
    return _elevated_decision_response(grant)


@router.post("/workspaces/{workspace_id}/roles/elevated-permissions/{grant_id}/reject")
def reject_workspace_elevated_permission(
    workspace_id: int,
    grant_id: int,
    payload: AccessElevatedDecisionInput,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        ROLE_MANAGE,
        "feature.administration.page.roles_permissions.access",
        "subdomain",
        "administration:roles_permissions",
    )),
):
    _match_workspace(workspace_id, access)
    _require_extra_capability(access, MEMBERSHIP_MANAGE)
    _require_workspace_administrator_decision_authority(db, workspace_id=workspace_id, user_id=access.user_id)
    _bind_verified_decision_actor_context(db, workspace_id=workspace_id, access=access)
    decision_at = _database_transaction_timestamp(db)
    grant, _assignment, membership, _scope = _elevated_grant_for_decision(db, workspace_id, grant_id)
    if grant.status != "pending_approval":
        raise HTTPException(status_code=409, detail="Only pending elevated permission requests can be rejected.")
    previous_status = str(grant.status)
    _reject_self_or_beneficiary_decision(
        actor_user_id=access.user_id,
        requester_user_id=grant.requested_by_user_id,
        beneficiary_user_id=membership.user_id,
        decision="rejecting",
    )
    grant.status = "rejected"
    grant.decided_by_user_id = access.user_id
    grant.decided_at = decision_at
    grant.decision_reason = _decision_reason(payload.reason)
    decision_audit = _record_elevated_permission_decision_audit(
        db,
        grant=grant,
        actor_user_id=access.user_id,
        previous_status=previous_status,
        decision="REJECTED",
    )
    _commit_or_conflict(db, "The elevated permission rejection conflicted with another decision.")
    _publish_committed_decision(
        db, workspace_id=workspace_id, actor_user_id=access.user_id,
        audit_event=decision_audit,
    )
    return _elevated_decision_response(grant)


@router.post("/workspaces/{workspace_id}/roles/elevated-permissions/{grant_id}/revoke")
def revoke_workspace_elevated_permission(
    workspace_id: int,
    grant_id: int,
    payload: AccessElevatedDecisionInput,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability_and_optional_mapped_entitlement(
        ROLE_MANAGE,
        "feature.administration.page.roles_permissions.access",
        "subdomain",
        "administration:roles_permissions",
    )),
    _administer: V2WorkspaceAuthorization = Depends(_ADMINISTER_ROLES),
    _commercial_operation: V2WorkspaceAuthorization = Depends(_ROLES_CONFIGURE_ENTITLEMENT),
):
    _match_workspace(workspace_id, access)
    _require_extra_capability(access, MEMBERSHIP_MANAGE)
    _bind_verified_decision_actor_context(db, workspace_id=workspace_id, access=access)
    decision_at = _database_transaction_timestamp(db)
    grant, _assignment, _membership, _scope = _elevated_grant_for_decision(db, workspace_id, grant_id)
    if grant.status != "active":
        raise HTTPException(status_code=409, detail="Only active elevated permission grants can be revoked.")
    previous_status = str(grant.status)
    grant.status = "revoked"
    grant.revoked_at = decision_at
    grant.revocation_reason = _decision_reason(payload.reason)
    grant.decided_by_user_id = access.user_id
    grant.decided_at = decision_at
    grant.decision_reason = _decision_reason(payload.reason)
    decision_audit = _record_elevated_permission_decision_audit(
        db,
        grant=grant,
        actor_user_id=access.user_id,
        previous_status=previous_status,
        decision="REVOKED",
    )
    _commit_or_conflict(db, "The elevated permission revocation conflicted with another decision.")
    _publish_committed_decision(
        db, workspace_id=workspace_id, actor_user_id=access.user_id,
        audit_event=decision_audit,
    )
    return _elevated_decision_response(grant)
