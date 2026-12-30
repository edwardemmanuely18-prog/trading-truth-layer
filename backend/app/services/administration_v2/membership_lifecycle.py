"""Administration V2 member access construction and lifecycle services.

This module owns internal workspace-membership access configuration. It does
not own IEAN external participants and never changes the hardened invitation
acceptance SECURITY DEFINER function.
"""
from __future__ import annotations

from datetime import datetime, timezone
from secrets import token_hex
from typing import Any, Iterable

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.workspace_access_scope_assignment import WorkspaceAccessScopeAssignment
from app.models.workspace_domain_access_grant import WorkspaceDomainAccessGrant
from app.models.workspace_elevated_permission_grant import WorkspaceElevatedPermissionGrant
from app.models.workspace_member_access_assignment import WorkspaceMemberAccessAssignment
from app.models.workspace_membership import WorkspaceMembership
from app.models.workspace_invite import WorkspaceInvite
from app.models.workspace_access_profile import WorkspaceAccessProfile
from app.models.workspace_access_profile_version import WorkspaceAccessProfileVersion
from app.models.user import User
from app.services.audit_service import log_audit_event
from app.services.administration_v2.access_catalog import (
    ACCESS_LEVELS,
    DOMAIN_KEYS,
    ELEVATED_PERMISSION_ACTIONS,
    require_access_level,
    require_domain,
    require_elevated_action,
    require_valid_elevated_permission,
    WORKSPACE_OWNER_BASELINE_CODE,
    WORKSPACE_OWNER_BASELINE_CODES,
    CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE,
    CUSTOMER_PRE_SUBSCRIPTION_BASELINE_DOMAIN_ACCESS,
    SYSTEM_ACCESS_BASELINE_CODES,
    SYSTEM_ACCESS_BASELINE_DOMAIN_ACCESS,
)


_SCOPE_KINDS = {
    "workspace", "institution", "fund", "strategy", "account",
    "claim", "investigation", "record",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _value(item: Any, key: str, default: Any = None) -> Any:
    if isinstance(item, dict):
        return item.get(key, default)
    return getattr(item, key, default)


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None and hasattr(value, "isoformat") else None


def normalize_domain_access(items: Iterable[Any] | None) -> dict[str, str]:
    """Return a complete nine-domain access map; unspecified domains deny."""
    result = {key: "no_access" for key in DOMAIN_KEYS}
    seen: set[str] = set()
    for item in items or ():
        try:
            domain = require_domain(_value(item, "domain", "" )).value
            level = require_access_level(_value(item, "access_level", "no_access")).value
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if domain in seen:
            raise HTTPException(status_code=422, detail=f"Duplicate domain access entry: {domain}")
        seen.add(domain)
        result[domain] = level
    return result


def normalize_scopes(
    items: Iterable[Any] | None,
    *,
    default_to_workspace: bool = True,
) -> list[dict[str, Any]]:
    """Validate and de-duplicate resource scopes before persistence.

    Existing provisioning/invitation flows default an omitted scope to the
    workspace. A member-specific access revision can opt out so an empty
    preserved scope set never creates a new, broader workspace grant.
    """
    source = list(items or ())
    if not source and default_to_workspace:
        source = [{"scope_kind": "workspace"}]
    normalized: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    for item in source:
        scope_kind = str(_value(item, "scope_kind", "workspace") or "workspace").strip().lower()
        if scope_kind not in _SCOPE_KINDS:
            raise HTTPException(status_code=422, detail=f"Unsupported access scope: {scope_kind}")
        resource_kind = _value(item, "resource_kind")
        resource_id = _value(item, "resource_id")
        if scope_kind == "workspace":
            resource_kind = None
            resource_id = None
        elif not str(resource_kind or "").strip() or not str(resource_id or "").strip():
            raise HTTPException(
                status_code=422,
                detail=f"{scope_kind} scope requires both resource_kind and resource_id.",
            )
        domain_value = _value(item, "domain")
        try:
            domain = require_domain(domain_value).value if domain_value else None
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        effective_at = _value(item, "effective_at")
        expires_at = _value(item, "expires_at")
        if effective_at and expires_at:
            left = effective_at if effective_at.tzinfo else effective_at.replace(tzinfo=timezone.utc)
            right = expires_at if expires_at.tzinfo else expires_at.replace(tzinfo=timezone.utc)
            if right <= left:
                raise HTTPException(status_code=422, detail="Scope expiry must be later than its effective time.")
        record = {
            "scope_kind": scope_kind,
            "resource_kind": str(resource_kind).strip() if resource_kind else None,
            "resource_id": str(resource_id).strip() if resource_id else None,
            "domain": domain,
            "effective_at": effective_at,
            "expires_at": expires_at,
        }
        # The grant expiry is an internal preservation field used only by the
        # member-specific revision flow. Keep the public/default normalizer
        # shape backwards-compatible for invitation and provisioning callers.
        grant_expiry_supplied = (
            isinstance(item, dict) and "domain_grant_expires_at" in item
        ) or hasattr(item, "domain_grant_expires_at")
        if grant_expiry_supplied:
            record["domain_grant_expires_at"] = _value(item, "domain_grant_expires_at")
        key = (
            record["scope_kind"], record["resource_kind"], record["resource_id"],
            record["domain"], record["effective_at"], record["expires_at"],
            record.get("domain_grant_expires_at"),
        )
        if key not in seen:
            normalized.append(record)
            seen.add(key)
    return normalized


def _make_scope(
    db: Session,
    *,
    assignment: WorkspaceMemberAccessAssignment,
    workspace_id: int,
    domain: str,
    scope: dict[str, Any],
) -> WorkspaceAccessScopeAssignment:
    row = WorkspaceAccessScopeAssignment(
        scope_key=token_hex(24),
        assignment_id=assignment.id,
        workspace_id=workspace_id,
        scope_kind=scope["scope_kind"],
        resource_kind=scope["resource_kind"],
        resource_id=scope["resource_id"],
        domain_key=domain,
        effective_at=scope["effective_at"],
        expires_at=scope["expires_at"],
    )
    db.add(row)
    db.flush()
    return row


def create_access_assignment(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    status: str,
    membership_id: int | None = None,
    invitation_id: int | None = None,
    assignment_version: int = 1,
    domain_access: Iterable[Any] | None = None,
    scopes: Iterable[Any] | None = None,
    elevated_permissions: Iterable[Any] | None = None,
    reason: str | None = None,
    expires_at: datetime | None = None,
    baseline_code: str | None = None,
    profile_version_id: int | None = None,
    default_missing_domain_scopes: bool = True,
) -> WorkspaceMemberAccessAssignment:
    """Persist a versioned assignment and its separate base/elevated grants."""
    if (membership_id is None) == (invitation_id is None):
        raise HTTPException(status_code=422, detail="An assignment must target exactly one member or invitation.")
    if status not in {"proposed", "pending", "active", "suspended", "revoked", "expired"}:
        raise HTTPException(status_code=422, detail="Unsupported access assignment status.")

    access_map = normalize_domain_access(domain_access)
    scope_items = normalize_scopes(
        scopes,
        default_to_workspace=default_missing_domain_scopes,
    )
    normalized_baseline_code = str(baseline_code or "").strip().lower() or None
    if normalized_baseline_code is not None and normalized_baseline_code not in SYSTEM_ACCESS_BASELINE_CODES:
        raise HTTPException(status_code=422, detail="Unsupported system access baseline marker.")
    if normalized_baseline_code is not None:
        if membership_id is None or invitation_id is not None or status != "active":
            raise HTTPException(status_code=422, detail="A canonical system access baseline is valid only on an active member assignment.")
        expected_matrix = SYSTEM_ACCESS_BASELINE_DOMAIN_ACCESS[normalized_baseline_code]
        if access_map != expected_matrix:
            raise HTTPException(status_code=422, detail="A canonical system access baseline requires its exact registered domain matrix.")
        if any(item["scope_kind"] != "workspace" or item["domain"] is not None for item in scope_items):
            raise HTTPException(status_code=422, detail="A canonical system access baseline requires workspace-wide scopes for every domain.")
        designated_owner = (
            db.query(WorkspaceMembership)
            .filter(
                WorkspaceMembership.id == membership_id,
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.membership_status == "active",
            )
            .first()
        )
        if designated_owner is None or str(getattr(designated_owner, "role", "") or "").strip().lower() != "owner":
            if normalized_baseline_code in WORKSPACE_OWNER_BASELINE_CODES:
                detail = "A Workspace Owner baseline can only be issued to an active membership designated as the workspace owner."
            else:
                detail = "A customer pre-subscription baseline can only be issued to the active workspace owner during workspace creation."
            raise HTTPException(status_code=409, detail=detail)
    now = _now()
    assignment = WorkspaceMemberAccessAssignment(
        assignment_key=token_hex(24),
        workspace_id=workspace_id,
        membership_id=membership_id,
        invitation_id=invitation_id,
        profile_version_id=profile_version_id,
        assignment_version=assignment_version,
        assignment_source="manual",
        baseline_code=normalized_baseline_code,
        status=status,
        starts_at=now if status == "active" else None,
        expires_at=expires_at,
        created_by_user_id=actor_user_id,
        reason=reason,
    )
    db.add(assignment)
    db.flush()

    scope_rows: dict[str, list[WorkspaceAccessScopeAssignment]] = {key: [] for key in DOMAIN_KEYS}
    for domain in DOMAIN_KEYS:
        selected = [scope for scope in scope_items if scope["domain"] in (None, domain)]
        if not selected and default_missing_domain_scopes:
            selected = [{
                "scope_kind": "workspace", "resource_kind": None,
                "resource_id": None, "domain": domain,
                "effective_at": None, "expires_at": None,
            }]
        # Member-specific revisions may only copy pre-existing scopes. In that
        # mode an omitted domain stays without a grant instead of silently
        # receiving a workspace-wide scope.
        for scope in selected:
            scope_rows[domain].append(
                _make_scope(
                    db,
                    assignment=assignment,
                    workspace_id=workspace_id,
                    domain=domain,
                    scope=scope,
                )
            )
            grant = WorkspaceDomainAccessGrant(
                grant_key=token_hex(24),
                assignment_id=assignment.id,
                workspace_id=workspace_id,
                domain_key=domain,
                access_level=access_map[domain],
                grant_source="manual",
                profile_domain_grant_id=None,
                scope_assignment_id=scope_rows[domain][-1].id,
                status="active",
                reason=reason,
                issued_by_user_id=actor_user_id,
                expires_at=scope.get("domain_grant_expires_at", scope.get("expires_at")),
            )
            db.add(grant)

    for item in elevated_permissions or ():
        try:
            domain, action = require_valid_elevated_permission(
                _value(item, "domain", ""),
                _value(item, "action", ""),
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        elevated_reason = str(_value(item, "reason", "") or "").strip()
        if len(elevated_reason) < 10:
            raise HTTPException(status_code=422, detail="Elevated permission requests require a reason of at least 10 characters.")
        raw_scope = _value(item, "scope", {"scope_kind": "workspace"})
        elevated_scope = normalize_scopes([raw_scope])[0]
        elevated_scope["domain"] = domain
        # Reuse an equivalent scope where possible; otherwise create one.
        scope_row = next(
            (
                row for row in scope_rows[domain]
                if row.scope_kind == elevated_scope["scope_kind"]
                and row.resource_kind == elevated_scope["resource_kind"]
                and row.resource_id == elevated_scope["resource_id"]
            ),
            None,
        )
        if scope_row is None:
            scope_row = _make_scope(
                db,
                assignment=assignment,
                workspace_id=workspace_id,
                domain=domain,
                scope=elevated_scope,
            )
        elevated = WorkspaceElevatedPermissionGrant(
            grant_key=token_hex(24),
            assignment_id=assignment.id,
            workspace_id=workspace_id,
            domain_key=domain,
            action_key=action,
            scope_assignment_id=scope_row.id,
            status="pending_approval",
            requested_by_user_id=actor_user_id,
            reason=elevated_reason,
            expires_at=_value(item, "expires_at"),
        )
        db.add(elevated)

    db.flush()
    return assignment


def ensure_initial_membership_assignment(
    db: Session,
    *,
    membership: WorkspaceMembership,
    actor_user_id: int,
    owner_baseline: bool = False,
    customer_pre_subscription_baseline: bool = False,
    reason: str = "Initial canonical workspace access assignment.",
) -> WorkspaceMemberAccessAssignment:
    """Create an explicit V2 baseline for a newly-created active membership.

    ``owner_baseline`` is reserved for the full all-Operating Workspace Owner
    profile. ``customer_pre_subscription_baseline`` is a separate onboarding
    assignment: Administration Operating and the other eight domains Read-only.
    The two modes are mutually exclusive and both require the membership to be
    explicitly designated as the active workspace owner. This is provisioning
    validation only; legacy role labels never calculate runtime domain access.
    Existing active assignments are returned unchanged. Ordinary memberships
    remain complete deny-by-default until separately assigned.
    """
    membership_status = str(getattr(membership, "membership_status", "") or "").strip().lower()
    if membership_status != "active":
        raise HTTPException(
            status_code=409,
            detail="An initial V2 access assignment can only be created for an active membership.",
        )

    if owner_baseline and customer_pre_subscription_baseline:
        raise HTTPException(
            status_code=422,
            detail="Workspace Owner and customer pre-subscription baselines are mutually exclusive.",
        )

    requests_system_baseline = owner_baseline or customer_pre_subscription_baseline
    if requests_system_baseline and str(getattr(membership, "role", "") or "").strip().lower() != "owner":
        if owner_baseline:
            detail = "A Workspace Owner baseline can only be issued to a membership designated as the workspace owner."
        else:
            detail = "A customer pre-subscription baseline can only be issued to a membership designated as the workspace owner."
        raise HTTPException(status_code=409, detail=detail)

    active = (
        db.query(WorkspaceMemberAccessAssignment)
        .filter(
            WorkspaceMemberAccessAssignment.workspace_id == membership.workspace_id,
            WorkspaceMemberAccessAssignment.membership_id == membership.id,
            WorkspaceMemberAccessAssignment.status == "active",
        )
        .order_by(WorkspaceMemberAccessAssignment.assignment_version.desc())
        .first()
    )
    if active is not None:
        return active

    versions = (
        db.query(WorkspaceMemberAccessAssignment)
        .filter(WorkspaceMemberAccessAssignment.membership_id == membership.id)
        .all()
    )
    next_version = max((int(row.assignment_version or 0) for row in versions), default=0) + 1
    if owner_baseline:
        baseline_code = WORKSPACE_OWNER_BASELINE_CODE
        domain_access = SYSTEM_ACCESS_BASELINE_DOMAIN_ACCESS[baseline_code]
    elif customer_pre_subscription_baseline:
        baseline_code = CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE
        domain_access = CUSTOMER_PRE_SUBSCRIPTION_BASELINE_DOMAIN_ACCESS
    else:
        baseline_code = None
        domain_access = {domain: "no_access" for domain in DOMAIN_KEYS}

    return create_access_assignment(
        db,
        workspace_id=int(membership.workspace_id),
        actor_user_id=int(actor_user_id),
        membership_id=int(membership.id),
        status="active",
        assignment_version=next_version,
        domain_access=[
            {"domain": domain, "access_level": level}
            for domain, level in domain_access.items()
        ],
        scopes=[{"scope_kind": "workspace"}],
        reason=str(reason or "Initial canonical workspace access assignment."),
        baseline_code=baseline_code,
    )


def active_assignment_override_domains(
    db: Session, assignment: WorkspaceMemberAccessAssignment,
) -> list[str]:
    """List domains with live or suspended legacy non-profile grants.

    Call before replacing an assignment: retirement revokes all base grants,
    so override/manual grants must be explicitly reconciled before the old
    assignment is superseded. The grant rows themselves remain retained for
    audit history.
    """
    rows = db.query(WorkspaceDomainAccessGrant.domain_key).filter(
        WorkspaceDomainAccessGrant.assignment_id == assignment.id,
        WorkspaceDomainAccessGrant.status.in_(["active", "suspended"]),
        WorkspaceDomainAccessGrant.grant_source.in_(["override", "manual"]),
    ).distinct().order_by(WorkspaceDomainAccessGrant.domain_key.asc()).all()
    return [str(row[0]) for row in rows]


def retire_assignment(db: Session, assignment: WorkspaceMemberAccessAssignment, *, reason: str | None = None) -> None:
    """Make a prior assignment permanently non-effective while retaining its record."""
    now = _now()
    assignment.status = "revoked"
    assignment.updated_at = now
    grants = db.query(WorkspaceDomainAccessGrant).filter(
        WorkspaceDomainAccessGrant.assignment_id == assignment.id,
        WorkspaceDomainAccessGrant.status.in_(["active", "suspended"]),
    ).all()
    for grant in grants:
        grant.status = "revoked"
        grant.revoked_at = now
        if reason:
            grant.reason = reason
    elevated_rows = db.query(WorkspaceElevatedPermissionGrant).filter(
        WorkspaceElevatedPermissionGrant.assignment_id == assignment.id,
        WorkspaceElevatedPermissionGrant.status.in_(["pending_approval", "active", "suspended"]),
    ).all()
    for row in elevated_rows:
        row.status = "revoked"
        row.revoked_at = now
        row.revocation_reason = reason or "Underlying access assignment was replaced or revoked."


def activate_invitation_access(
    db: Session,
    *,
    invite: WorkspaceInvite,
    membership: WorkspaceMembership,
    actor_user_id: int,
) -> WorkspaceMemberAccessAssignment:
    """Promote proposed invite access to an active member assignment idempotently."""
    active = (
        db.query(WorkspaceMemberAccessAssignment)
        .filter(
            WorkspaceMemberAccessAssignment.workspace_id == invite.workspace_id,
            WorkspaceMemberAccessAssignment.membership_id == membership.id,
            WorkspaceMemberAccessAssignment.status == "active",
        )
        .order_by(WorkspaceMemberAccessAssignment.assignment_version.desc())
        .first()
    )
    if active is not None:
        return active

    proposed = (
        db.query(WorkspaceMemberAccessAssignment)
        .filter(
            WorkspaceMemberAccessAssignment.workspace_id == invite.workspace_id,
            WorkspaceMemberAccessAssignment.invitation_id == invite.id,
            WorkspaceMemberAccessAssignment.status.in_(["proposed", "pending"]),
        )
        .order_by(WorkspaceMemberAccessAssignment.assignment_version.desc())
        .first()
    )
    existing_versions = (
        db.query(WorkspaceMemberAccessAssignment)
        .filter(WorkspaceMemberAccessAssignment.membership_id == membership.id)
        .all()
    )
    next_version = max([row.assignment_version for row in existing_versions] or [0]) + 1

    if proposed is None:
        assignment = create_access_assignment(
            db,
            workspace_id=invite.workspace_id,
            actor_user_id=invite.invited_by_user_id,
            status="active",
            membership_id=membership.id,
            assignment_version=next_version,
            domain_access=[],
            scopes=[{"scope_kind": "workspace"}],
            reason="Default deny-by-default assignment created after accepting a legacy invitation.",
        )
    else:
        proposed_baseline_code = getattr(proposed, "baseline_code", None)
        if proposed_baseline_code == CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE:
            raise HTTPException(
                status_code=409,
                detail="The customer pre-subscription baseline is issued only during initial workspace creation, not through invitation activation.",
            )
        if (
            proposed_baseline_code in WORKSPACE_OWNER_BASELINE_CODES
            and str(getattr(membership, "role", "") or "").strip().lower() != "owner"
        ):
            raise HTTPException(
                status_code=409,
                detail="A Workspace Owner invitation cannot be activated for a membership that is not designated as the workspace owner.",
            )
        old_scopes = db.query(WorkspaceAccessScopeAssignment).filter(
            WorkspaceAccessScopeAssignment.assignment_id == proposed.id
        ).all()
        old_grants = db.query(WorkspaceDomainAccessGrant).filter(
            WorkspaceDomainAccessGrant.assignment_id == proposed.id
        ).all()
        old_elevated = db.query(WorkspaceElevatedPermissionGrant).filter(
            WorkspaceElevatedPermissionGrant.assignment_id == proposed.id
        ).all()
        assignment = WorkspaceMemberAccessAssignment(
            assignment_key=token_hex(24),
            workspace_id=invite.workspace_id,
            membership_id=membership.id,
            invitation_id=None,
            profile_version_id=proposed.profile_version_id,
            assignment_version=next_version,
            baseline_code=getattr(proposed, "baseline_code", None),
            assignment_source=proposed.assignment_source,
            status="active",
            starts_at=_now(),
            expires_at=proposed.expires_at,
            created_by_user_id=proposed.created_by_user_id,
            reason=proposed.reason or "Activated from accepted invitation configuration.",
        )
        db.add(assignment)
        db.flush()

        scope_map: dict[int, WorkspaceAccessScopeAssignment] = {}
        for old_scope in old_scopes:
            cloned = WorkspaceAccessScopeAssignment(
                scope_key=token_hex(24),
                assignment_id=assignment.id,
                workspace_id=old_scope.workspace_id,
                scope_kind=old_scope.scope_kind,
                resource_kind=old_scope.resource_kind,
                resource_id=old_scope.resource_id,
                domain_key=old_scope.domain_key,
                effective_at=old_scope.effective_at,
                expires_at=old_scope.expires_at,
            )
            db.add(cloned)
            db.flush()
            scope_map[old_scope.id] = cloned

        for old_grant in old_grants:
            cloned_scope = scope_map.get(old_grant.scope_assignment_id)
            if cloned_scope is None:
                continue
            db.add(WorkspaceDomainAccessGrant(
                grant_key=token_hex(24),
                assignment_id=assignment.id,
                workspace_id=old_grant.workspace_id,
                domain_key=old_grant.domain_key,
                access_level=old_grant.access_level,
                grant_source=old_grant.grant_source,
                profile_domain_grant_id=old_grant.profile_domain_grant_id,
                scope_assignment_id=cloned_scope.id,
                status="active",
                reason=old_grant.reason,
                issued_by_user_id=old_grant.issued_by_user_id,
                expires_at=old_grant.expires_at,
            ))

        for old_elevated in old_elevated:
            cloned_scope = scope_map.get(old_elevated.scope_assignment_id)
            if cloned_scope is None:
                continue
            # Approval is never inherited from an invitation configuration.
            db.add(WorkspaceElevatedPermissionGrant(
                grant_key=token_hex(24),
                assignment_id=assignment.id,
                workspace_id=old_elevated.workspace_id,
                domain_key=old_elevated.domain_key,
                action_key=old_elevated.action_key,
                scope_assignment_id=cloned_scope.id,
                status="pending_approval",
                requested_by_user_id=old_elevated.requested_by_user_id,
                reason=old_elevated.reason,
                expires_at=old_elevated.expires_at,
            ))
        retire_assignment(db, proposed, reason="Invitation accepted; proposed assignment superseded by member assignment.")

    if invite.organizational_designation is not None:
        membership.organizational_designation = invite.organizational_designation
    if invite.department is not None:
        membership.department = invite.department
    if invite.membership_description is not None:
        membership.membership_description = invite.membership_description
    membership.membership_status = "active"
    membership.activated_at = membership.activated_at or _now()
    membership.membership_version = max(1, int(membership.membership_version or 1)) + 1
    # The hardened invite-acceptance SECURITY DEFINER function already writes
    # its canonical acceptance event. Detailed audit_events privileges remain
    # deferred; do not add direct runtime INSERT dependencies here.
    db.flush()
    return assignment


def _serialize_scope(row: WorkspaceAccessScopeAssignment) -> dict[str, Any]:
    return {
        "id": row.id,
        "scope_kind": row.scope_kind,
        "resource_kind": row.resource_kind,
        "resource_id": row.resource_id,
        "domain": row.domain_key,
        "effective_at": _iso(row.effective_at),
        "expires_at": _iso(row.expires_at),
    }


def serialize_assignment(db: Session, assignment: WorkspaceMemberAccessAssignment | None) -> dict[str, Any]:
    domains = {key: "no_access" for key in DOMAIN_KEYS}
    configured_domains = {key: "no_access" for key in DOMAIN_KEYS}
    if assignment is None:
        return {
            "assignment_id": None,
            "assignment_version": None,
            "assignment_status": None,
            "assignment_source": None,
            "profile_version_id": None,
            "profile": None,
            "created_by_user_id": None,
            "created_at": None,
            "starts_at": None,
            "expires_at": None,
            "reason": None,
            "domain_access": domains,
            "configured_domain_access": configured_domains,
            "domain_grants": [],
            "scopes": [],
            "elevated_permissions": [],
        }
    scopes = db.query(WorkspaceAccessScopeAssignment).filter(
        WorkspaceAccessScopeAssignment.assignment_id == assignment.id
    ).order_by(WorkspaceAccessScopeAssignment.id.asc()).all()
    scope_by_id = {row.id: row for row in scopes}
    grants = db.query(WorkspaceDomainAccessGrant).filter(
        WorkspaceDomainAccessGrant.assignment_id == assignment.id,
    ).all()
    serialized_grants: list[dict[str, Any]] = []
    rank = {"no_access": 0, "read_only": 1, "operating": 2}
    now = _now()
    for grant in grants:
        scope = scope_by_id.get(grant.scope_assignment_id)
        serialized_grants.append({
            "domain": grant.domain_key,
            "access_level": grant.access_level,
            "status": grant.status,
            "issued_at": _iso(grant.issued_at),
            "expires_at": _iso(grant.expires_at),
            "scope": _serialize_scope(scope) if scope is not None else None,
        })
        scope_effective = True
        if scope is not None and scope.effective_at is not None:
            effective_at = scope.effective_at
            if effective_at.tzinfo is None:
                effective_at = effective_at.replace(tzinfo=timezone.utc)
            scope_effective = effective_at <= now
        scope_not_expired = True
        if scope is not None and scope.expires_at is not None:
            scope_expiry = scope.expires_at
            if scope_expiry.tzinfo is None:
                scope_expiry = scope_expiry.replace(tzinfo=timezone.utc)
            scope_not_expired = scope_expiry > now
        grant_not_expired = True
        if grant.expires_at is not None:
            grant_expiry = grant.expires_at
            if grant_expiry.tzinfo is None:
                grant_expiry = grant_expiry.replace(tzinfo=timezone.utc)
            grant_not_expired = grant_expiry > now
        if (
            grant.status == "active" and scope_effective and scope_not_expired and grant_not_expired
        ):
            if grant.domain_key in configured_domains and rank.get(grant.access_level, 0) > rank.get(configured_domains[grant.domain_key], 0):
                configured_domains[grant.domain_key] = grant.access_level
            if (
                grant.domain_key in domains
                and rank.get(grant.access_level, 0) > rank.get(domains[grant.domain_key], 0)
            ):
                domains[grant.domain_key] = grant.access_level
    elevated = db.query(WorkspaceElevatedPermissionGrant).filter(
        WorkspaceElevatedPermissionGrant.assignment_id == assignment.id
    ).order_by(WorkspaceElevatedPermissionGrant.id.asc()).all()
    profile_info = None
    if assignment.profile_version_id is not None:
        profile_pair = (
            db.query(WorkspaceAccessProfileVersion, WorkspaceAccessProfile)
            .join(WorkspaceAccessProfile, WorkspaceAccessProfile.id == WorkspaceAccessProfileVersion.profile_id)
            .filter(WorkspaceAccessProfileVersion.id == assignment.profile_version_id)
            .first()
        )
        if profile_pair is not None:
            profile_version, profile = profile_pair
            profile_info = {
                "profile_id": int(profile.id),
                "profile_name": profile.name,
                "profile_code": profile.profile_code,
                "profile_type": profile.profile_type,
                "profile_version_id": int(profile_version.id),
                "version_number": int(profile_version.version_number),
                "version_status": profile_version.status,
            }
    return {
        "assignment_id": assignment.id,
        "assignment_version": assignment.assignment_version,
        "assignment_status": assignment.status,
        "assignment_source": assignment.assignment_source,
        "baseline_code": getattr(assignment, "baseline_code", None),
        "profile_version_id": int(assignment.profile_version_id) if assignment.profile_version_id else None,
        "profile": profile_info,
        "created_by_user_id": assignment.created_by_user_id,
        "created_at": _iso(assignment.created_at),
        "starts_at": _iso(assignment.starts_at),
        "expires_at": _iso(assignment.expires_at),
        "reason": assignment.reason,
        "domain_access": domains,
        "configured_domain_access": configured_domains,
        "domain_grants": serialized_grants,
        "scopes": [_serialize_scope(row) for row in scopes],
        "elevated_permissions": [
            {
                "id": row.id,
                "domain": row.domain_key,
                "action": row.action_key,
                "status": row.status,
                "reason": row.reason,
                "requested_by_user_id": row.requested_by_user_id,
                "approved_by_user_id": row.approved_by_user_id,
                "granted_by_user_id": row.granted_by_user_id,
                "decided_by_user_id": getattr(row, "decided_by_user_id", None),
                "decided_at": _iso(getattr(row, "decided_at", None)),
                "decision_reason": getattr(row, "decision_reason", None),
                "scope": _serialize_scope(scope_by_id[row.scope_assignment_id]) if row.scope_assignment_id in scope_by_id else None,
                "requested_at": _iso(row.created_at),
                "effective_at": _iso(row.effective_at),
                "expires_at": _iso(row.expires_at),
                "revoked_at": _iso(row.revoked_at),
                "revocation_reason": row.revocation_reason,
            }
            for row in elevated
        ],
    }


def get_active_assignment(db: Session, membership_id: int) -> WorkspaceMemberAccessAssignment | None:
    return (
        db.query(WorkspaceMemberAccessAssignment)
        .filter(
            WorkspaceMemberAccessAssignment.membership_id == membership_id,
            WorkspaceMemberAccessAssignment.status == "active",
        )
        .order_by(WorkspaceMemberAccessAssignment.assignment_version.desc())
        .first()
    )


def serialize_member(db: Session, membership: WorkspaceMembership, user: User) -> dict[str, Any]:
    assignment = get_active_assignment(db, membership.id)
    access = serialize_assignment(db, assignment)
    return {
        "workspace_id": membership.workspace_id,
        "membership_id": membership.id,
        "user_id": user.id,
        "email": user.email,
        "name": user.name,
        "organizational_designation": membership.organizational_designation,
        "department": membership.department,
        "membership_description": membership.membership_description,
        "membership_status": membership.membership_status or "active",
        "status_reason": membership.status_reason,
        "membership_version": membership.membership_version or 1,
        "activated_at": _iso(membership.activated_at),
        "suspended_at": _iso(membership.suspended_at),
        "revoked_at": _iso(membership.revoked_at),
        "created_at": _iso(membership.created_at),
        "updated_at": _iso(membership.updated_at),
        "access": access,
    }


def serialize_invitation_access(db: Session, invite: WorkspaceInvite) -> dict[str, Any]:
    assignment = (
        db.query(WorkspaceMemberAccessAssignment)
        .filter(
            WorkspaceMemberAccessAssignment.invitation_id == invite.id,
            WorkspaceMemberAccessAssignment.status.in_(["proposed", "pending"]),
        )
        .order_by(WorkspaceMemberAccessAssignment.assignment_version.desc())
        .first()
    )
    return serialize_assignment(db, assignment)


def ensure_membership_active(membership: Any) -> None:
    """Fail closed for suspended/revoked memberships at the canonical V2 boundary."""
    status = str(getattr(membership, "membership_status", "active") or "active").strip().lower()
    if status != "active":
        raise HTTPException(
            status_code=403,
            detail={
                "code": "workspace_membership_inactive",
                "membership_status": status,
                "message": "Workspace access is unavailable because this membership is not active.",
            },
        )


def transition_membership(
    db: Session,
    *,
    membership: WorkspaceMembership,
    target_status: str,
    actor_user_id: int,
    reason: str | None,
) -> Any | None:
    current = str(membership.membership_status or "active").lower()
    if target_status not in {"active", "suspended", "revoked"}:
        raise HTTPException(status_code=422, detail="Unsupported membership lifecycle status.")
    if current == "revoked" and target_status != "revoked":
        raise HTTPException(status_code=409, detail="Revoked membership is terminal. Issue a new invitation to restore access.")
    if current == target_status:
        return
    if target_status in {"suspended", "revoked"} and not str(reason or "").strip():
        raise HTTPException(status_code=422, detail="A reason is required when suspending or revoking a membership.")
    now = _now()
    previous_version = max(1, int(membership.membership_version or 1))
    old_state = {
        "membership_status": current,
        "membership_version": previous_version,
    }
    membership.membership_status = target_status
    membership.status_reason = str(reason).strip() if reason else None
    membership.membership_version = previous_version + 1
    membership.updated_by_user_id = actor_user_id
    membership.updated_at = now
    if target_status == "active":
        membership.activated_at = now
        membership.suspended_at = None
    elif target_status == "suspended":
        membership.suspended_at = now
    else:
        membership.revoked_at = now

    assignments = db.query(WorkspaceMemberAccessAssignment).filter(
        WorkspaceMemberAccessAssignment.membership_id == membership.id,
        WorkspaceMemberAccessAssignment.status.in_(["active", "suspended", "pending"]),
    ).all()
    affected_assignment_ids = [int(assignment.id) for assignment in assignments]
    for assignment in assignments:
        if target_status == "suspended":
            assignment.status = "suspended"
            grants = db.query(WorkspaceDomainAccessGrant).filter(
                WorkspaceDomainAccessGrant.assignment_id == assignment.id,
                WorkspaceDomainAccessGrant.status == "active",
            ).all()
            for grant in grants:
                grant.status = "suspended"
            elevated = db.query(WorkspaceElevatedPermissionGrant).filter(
                WorkspaceElevatedPermissionGrant.assignment_id == assignment.id,
                WorkspaceElevatedPermissionGrant.status == "active",
            ).all()
            for grant in elevated:
                grant.status = "suspended"
        elif target_status == "active":
            assignment.status = "active"
            grants = db.query(WorkspaceDomainAccessGrant).filter(
                WorkspaceDomainAccessGrant.assignment_id == assignment.id,
                WorkspaceDomainAccessGrant.status == "suspended",
            ).all()
            for grant in grants:
                grant.status = "active"
            elevated = db.query(WorkspaceElevatedPermissionGrant).filter(
                WorkspaceElevatedPermissionGrant.assignment_id == assignment.id,
                WorkspaceElevatedPermissionGrant.status == "suspended",
            ).all()
            for grant in elevated:
                grant.status = "active" if (getattr(grant, "founder_bootstrap_id", None) is not None or (grant.approved_by_user_id and grant.granted_by_user_id)) else "pending_approval"
        else:
            retire_assignment(db, assignment, reason=reason)

    # Append the lifecycle evidence in the same transaction as the membership,
    # assignment, and grant mutations. The calling route owns commit/rollback.
    # A failed audit flush must therefore abort the entire lifecycle transition.
    audit_event = log_audit_event(
        db,
        event_type="workspace_membership_lifecycle_changed",
        entity_type="workspace_membership",
        entity_id=str(membership.id),
        actor_id=str(actor_user_id),
        workspace_id=str(membership.workspace_id),
        provenance_scope="WORKSPACE",
        old_state=old_state,
        new_state={
            "membership_status": target_status,
            "membership_version": int(membership.membership_version),
        },
        metadata={
            "transition_source": "administration_v2_membership_lifecycle",
            "reason": membership.status_reason,
            "affected_assignment_ids": affected_assignment_ids,
        },
        commit=False,
    )
    return audit_event
