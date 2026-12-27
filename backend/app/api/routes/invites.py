from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from app.api.authorization_v2_deps import (
    require_v2_elevated_permission,
    V2WorkspaceAuthorization,
    require_v2_capability_and_optional_mapped_entitlement,
    require_v2_optional_mapped_entitlement,
)
from app.api.deps import get_current_user
from app.core.db import get_db
from app.core.rls_context import set_rls_context, set_rls_user_context, set_rls_workspace_context
from app.core.security import generate_secure_token, hash_token
from app.models.user import User
from app.models.workspace import Workspace
from app.models.workspace_invite import WorkspaceInvite
from app.models.workspace_membership import WorkspaceMembership
from app.models.workspace_member_access_assignment import WorkspaceMemberAccessAssignment
from app.models.workspace_domain_access_grant import WorkspaceDomainAccessGrant
from app.models.workspace_elevated_permission_grant import WorkspaceElevatedPermissionGrant
from app.schemas.administration_v2_members import WorkspaceMemberInviteV2
from app.services.administration_v2.access_profiles import create_invitation_profile_assignment
from app.services.administration_v2.commercial_entitlements import require_profile_version_entitlement
from app.services.administration_v2.membership_lifecycle import (
    active_assignment_override_domains,
    activate_invitation_access,
    create_access_assignment,
    retire_assignment,
    serialize_assignment,
    serialize_invitation_access,
)
from app.services.entitlements import enforce_member_invite_allowed
from app.services.entitlements_v2.contracts import EntitlementError
from app.services.entitlements_v2.membership_capacity import (
    commit_active_seat,
    reserve_active_seat,
    seat_metering_enabled,
)
from app.services.notifications_v2.administration_membership_publisher import (
    publish_workspace_invitation_accepted_after_commit,
)
from app.services.authorization_v2.capabilities import MEMBERSHIP_MANAGE, MEMBERSHIP_READ
from app.services.administration_v2.access_catalog import DOMAIN_KEYS

router = APIRouter(prefix="/invites", tags=["invites"])
workspace_invites_router = APIRouter(tags=["administration-v2-members"])

_INVITE_ADMINISTER = require_v2_elevated_permission("administration", "administer")


class WorkspaceInviteAccept(BaseModel):
    token: str


# Backward-compatible import symbol used by older tests/extensions.
WorkspaceInviteCreate = WorkspaceMemberInviteV2


def normalize_email(value: str | None) -> str:
    return str(value or "").strip().lower()


def invitation_status(invite: WorkspaceInvite) -> str:
    if invite.status == "pending":
        return "invitation_sent" if invite.sent_at else "pending_invitation"
    if invite.status == "accepted":
        return "accepted"
    if invite.status == "expired":
        return "expired"
    if invite.status == "revoked":
        return "revoked"
    return str(invite.status or "pending_invitation")


def serialize_invite(invite: WorkspaceInvite, *, issued_token: str | None = None) -> dict[str, Any]:
    result = {
        "id": invite.id,
        "workspace_id": invite.workspace_id,
        "email": invite.email,
        "role": "member",  # Legacy compatibility only; not an authorization grant.
        "status": invite.status,
        "invitation_status": invitation_status(invite),
        "full_name": invite.full_name,
        "organizational_designation": invite.organizational_designation,
        "department": invite.department,
        "membership_description": invite.membership_description,
        "configuration_version": invite.configuration_version,
        "invited_by_user_id": invite.invited_by_user_id,
        "accepted_by_user_id": invite.accepted_by_user_id,
        "created_at": invite.created_at.isoformat() if invite.created_at else None,
        "sent_at": invite.sent_at.isoformat() if invite.sent_at else None,
        "expires_at": invite.expires_at.isoformat() if invite.expires_at else None,
        "accepted_at": invite.accepted_at.isoformat() if invite.accepted_at else None,
        "revoked_at": invite.revoked_at.isoformat() if invite.revoked_at else None,
    }
    # A raw one-time token is returned only in the immediate create/renew response.
    if issued_token:
        result["token"] = issued_token
    return result


def get_workspace_or_404(workspace_id: int, db: Session) -> Workspace:
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise HTTPException(status_code=404, detail="Workspace not found.")
    return workspace


def get_workspace_member_count(workspace_id: int, db: Session) -> int:
    # Legacy member_limit remains a retained-row guard while V2 metering is
    # disabled. The canonical V2 quota adapter independently counts active
    # memberships only when all V2 metering gates are enabled.
    return db.query(WorkspaceMembership).filter(
        WorkspaceMembership.workspace_id == workspace_id
    ).count()


def enforce_workspace_member_limit(workspace_id: int, db: Session) -> None:
    # V2 reservations are made at acceptance, not at invitation creation.
    # Pending invitations therefore do not reserve active seats, and the
    # legacy member_limit must not override an effective V2 seat grant.
    if seat_metering_enabled():
        return
    disabled = str(os.getenv("DISABLE_WORKSPACE_LIMITS", "")).strip().lower() in {"1", "true", "yes", "on"}
    if disabled:
        return
    workspace = get_workspace_or_404(workspace_id, db)
    member_limit = int(workspace.member_limit or 0)
    current_count = get_workspace_member_count(workspace_id, db)
    if member_limit > 0 and current_count >= member_limit:
        raise HTTPException(
            status_code=403,
            detail="The workspace member limit has been reached. Review the workspace plan before adding another member.",
        )


def expire_stale_pending_invites(workspace_id: int, db: Session) -> None:
    now = datetime.utcnow()
    rows = (
        db.query(WorkspaceInvite)
        .filter(
            WorkspaceInvite.workspace_id == workspace_id,
            WorkspaceInvite.status == "pending",
            WorkspaceInvite.expires_at <= now,
        )
        .all()
    )
    if not rows:
        return
    for row in rows:
        row.status = "expired"
        assignments = db.query(WorkspaceMemberAccessAssignment).filter(
            WorkspaceMemberAccessAssignment.invitation_id == row.id,
            WorkspaceMemberAccessAssignment.status.in_(["proposed", "pending"]),
        ).all()
        for assignment in assignments:
            assignment.status = "expired"
            grants = db.query(WorkspaceDomainAccessGrant).filter(
                WorkspaceDomainAccessGrant.assignment_id == assignment.id,
                WorkspaceDomainAccessGrant.status == "active",
            ).all()
            for grant in grants:
                grant.status = "expired"
            elevated = db.query(WorkspaceElevatedPermissionGrant).filter(
                WorkspaceElevatedPermissionGrant.assignment_id == assignment.id,
                WorkspaceElevatedPermissionGrant.status == "pending_approval",
            ).all()
            for grant in elevated:
                grant.status = "expired"
    db.commit()


def _workspace_access_matches(path_workspace_id: int, access: V2WorkspaceAuthorization) -> None:
    if int(path_workspace_id) != int(access.workspace_id):
        raise HTTPException(status_code=403, detail="Workspace authorization scope mismatch.")


def _normalize_invite_request(payload: WorkspaceMemberInviteV2) -> None:
    if str(payload.role or "member").strip().lower() != "member":
        raise HTTPException(
            status_code=422,
            detail="Legacy workspace roles are not assignable in Members V2. Configure access through a published profile and separately governed elevated permissions.",
        )
    if payload.profile_overrides:
        raise HTTPException(
            status_code=422,
            detail="Member-specific access overrides are disabled. Select one published access profile.",
        )
    if payload.profile_version_id is None:
        raise HTTPException(
            status_code=422,
            detail="A published access profile is required for new member invitations. Manual domain matrices are not accepted.",
        )
    if payload.domain_access:
        raise HTTPException(
            status_code=422,
            detail="Do not submit a manual domain matrix with a published access profile. The profile supplies all nine domains.",
        )


def _retire_invitation_assignments(db: Session, invite_id: int, reason: str) -> None:
    assignments = db.query(WorkspaceMemberAccessAssignment).filter(
        WorkspaceMemberAccessAssignment.invitation_id == invite_id,
        WorkspaceMemberAccessAssignment.status.in_(["proposed", "pending"]),
    ).all()
    for assignment in assignments:
        retire_assignment(db, assignment, reason=reason)


def _decode_jsonb_result(value: Any) -> dict[str, Any] | None:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return None
    return value if isinstance(value, dict) else None


def _raise_seat_entitlement_error(exc: EntitlementError) -> HTTPException:
    return HTTPException(
        status_code=exc.http_status,
        detail={
            "code": exc.code,
            "message": "The workspace active-seat quota could not be satisfied.",
        },
    )


def accept_invite_by_token(token: str, current_user: User, db: Session) -> dict:
    """Accept through the hashed-token SECURITY DEFINER function.

    When all V2 commercial/metering flags are enabled, a narrow SECURITY
    DEFINER preparation function locks the invite and workspace before the
    canonical usage engine reserves one seat. The existing acceptance function
    then creates the membership and the reservation is committed in the same
    database transaction. If any step fails, both reservation and membership
    changes roll back together.
    """
    normalized_token = str(token or "").strip()
    if not normalized_token or len(normalized_token) > 512:
        raise HTTPException(status_code=400, detail="Invite token is required")
    if current_user.email_verified is not True:
        raise HTTPException(status_code=403, detail="Email verification is required before accepting an invitation")

    token_hash = hash_token(normalized_token)
    reservation: dict[str, Any] | None = None
    set_rls_user_context(db, current_user.id)
    try:
        if seat_metering_enabled():
            preparation = _decode_jsonb_result(
                db.execute(
                    text("SELECT public.ttl_prepare_workspace_invite_acceptance(:token_hash)"),
                    {"token_hash": token_hash},
                ).scalar_one()
            )
            if preparation is None:
                raise HTTPException(status_code=503, detail="Invitation capacity preparation returned an invalid result")

            preparation_code = str(preparation.get("result_code") or "")
            if preparation_code == "membership_inactive_requires_reactivation":
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "membership_inactive_requires_reactivation",
                        "message": "This identity already has a suspended or revoked membership. Use the membership lifecycle workflow instead of accepting an invitation.",
                    },
                )
            if preparation_code == "ready":
                workspace_id = int(preparation.get("workspace_id") or 0)
                invite_id = int(preparation.get("invite_id") or 0)
                if workspace_id <= 0 or invite_id <= 0 or not isinstance(preparation.get("seat_required"), bool):
                    raise HTTPException(status_code=503, detail="Invitation capacity preparation is incomplete")

                # A verified, email-bound invite is the authorization proof for
                # this pre-membership workspace-scoped usage reservation.
                set_rls_context(db, user_id=current_user.id, workspace_id=workspace_id)
                if preparation["seat_required"]:
                    reservation = reserve_active_seat(
                        db,
                        workspace_id=workspace_id,
                        operation_key="workspace_invite.accept",
                        operation_reference=str(invite_id),
                        idempotency_key=f"workspace-invite-accept:{invite_id}",
                        actor_user_id=current_user.id,
                    )
            elif preparation_code not in {
                "not_found",
                "email_mismatch",
                "email_unverified",
                "already_used",
                "already_accepted",
                "expired",
                "not_pending",
                "workspace_not_found",
                "auth_context_missing",
                "user_not_found",
            }:
                raise HTTPException(status_code=503, detail="Invitation capacity preparation could not be verified")

        result = _decode_jsonb_result(
            db.execute(
                text("SELECT public.ttl_accept_workspace_invite(:token_hash, :dry_run)"),
                {"token_hash": token_hash, "dry_run": False},
            ).scalar_one()
        )
        if result is None:
            raise HTTPException(status_code=500, detail="Invitation acceptance returned an invalid result")

        result_code = str(result.get("result_code") or "")
        if result_code in {"accepted", "already_accepted"}:
            response = result.get("response")
            if not isinstance(response, dict):
                raise HTTPException(status_code=500, detail="Invitation acceptance response is incomplete")
            if reservation is not None:
                # A new seat must correspond to a newly inserted membership.
                # An already-accepted replay must never consume another seat.
                if result_code != "accepted":
                    raise HTTPException(status_code=409, detail="Invitation acceptance replay conflicts with its seat reservation")
                invite_data = response.get("invite") if isinstance(response.get("invite"), dict) else {}
                workspace_id = int(invite_data.get("workspace_id") or 0)
                if workspace_id <= 0:
                    raise HTTPException(status_code=500, detail="Accepted invitation omitted its workspace identifier")
                commit_active_seat(
                    db,
                    workspace_id=workspace_id,
                    reservation=reservation,
                    actor_user_id=current_user.id,
                )
            db.commit()
            return response

        # The canonical function may persist the expired state and its audit
        # event. If a reservation exists but acceptance did not succeed, roll
        # back the entire transaction so no capacity remains reserved.
        if reservation is not None:
            db.rollback()
        else:
            db.commit()
    except EntitlementError as exc:
        db.rollback()
        raise _raise_seat_entitlement_error(exc) from exc
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    result_code = str(result.get("result_code") or "")
    if result_code == "not_found":
        raise HTTPException(status_code=404, detail="Invite not found")
    if result_code == "email_mismatch":
        raise HTTPException(status_code=403, detail="Invite email does not match authenticated user")
    if result_code == "email_unverified":
        raise HTTPException(status_code=403, detail="Email verification is required before accepting an invitation")
    if result_code == "already_used":
        raise HTTPException(status_code=409, detail="Invitation has already been used")
    if result_code == "expired":
        raise HTTPException(status_code=400, detail="Invite has expired")
    if result_code == "not_pending":
        invite_status = str(result.get("invite_status") or "unavailable")
        raise HTTPException(status_code=400, detail=f"Invite is {invite_status}")
    if result_code == "workspace_not_found":
        raise HTTPException(status_code=404, detail="Workspace not found")
    if result_code == "member_limit_reached":
        raise HTTPException(
            status_code=403,
            detail="The workspace member limit has been reached. Review the workspace plan before adding another member.",
        )
    if result_code == "membership_inactive_requires_reactivation":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "membership_inactive_requires_reactivation",
                "message": "This identity already has a suspended or revoked membership. Use the membership lifecycle workflow instead of accepting an invitation.",
            },
        )
    if result_code in {"auth_context_missing", "user_not_found"}:
        raise HTTPException(status_code=401, detail="Authenticated user context is unavailable")
    raise HTTPException(status_code=500, detail="Invitation acceptance could not be completed")


@workspace_invites_router.post("/workspaces/{workspace_id}/invites")
def create_workspace_invite_v2(
    workspace_id: int,
    payload: WorkspaceMemberInviteV2,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            MEMBERSHIP_MANAGE,
            "feature.administration.page.members.access",
            "subdomain",
            "administration:members",
        )
    ),
    _invite_entitlement: V2WorkspaceAuthorization = Depends(
        require_v2_optional_mapped_entitlement(
            "feature.administration.members.invite",
            "operation",
            "feature.administration.members.invite",
        )
    ),
    _administer: V2WorkspaceAuthorization = Depends(_INVITE_ADMINISTER),
):
    _workspace_access_matches(workspace_id, access)
    _normalize_invite_request(payload)
    workspace = get_workspace_or_404(workspace_id, db)
    expire_stale_pending_invites(workspace_id, db)
    # Preserve the isolated V1 compatibility gate while V2 is disabled.
    # With all V2 gates enabled, invitation capability is governed by the
    # V2 route dependency and seat capacity is reserved on acceptance; the
    # V1 entitlement helper must not become a second V2 quota authority.
    if not seat_metering_enabled():
        enforce_member_invite_allowed(workspace_id, db)
    enforce_workspace_member_limit(workspace_id, db)

    normalized_email = normalize_email(str(payload.email))
    # Lock every matching membership row, including revoked rows. This serializes
    # concurrent reinvitation attempts for an existing identity before the
    # corresponding pending invitation is checked or replaced.
    existing_membership = (
        db.query(WorkspaceMembership)
        .join(User, User.id == WorkspaceMembership.user_id)
        .filter(
            WorkspaceMembership.workspace_id == workspace_id,
            func.lower(User.email) == normalized_email,
        )
        .with_for_update()
        .first()
    )
    if existing_membership:
        existing_status = str(existing_membership.membership_status or "active").strip().lower()
        if existing_status == "active":
            detail = "This identity already has an active workspace membership. No additional invitation is needed."
        elif existing_status == "suspended":
            detail = "This identity has a suspended workspace membership. Reactivate it through the membership lifecycle workflow before issuing another invitation."
        elif existing_status != "revoked":
            detail = "This identity has an unsupported workspace membership status. Resolve it through the membership lifecycle workflow before issuing another invitation."
        else:
            detail = None
        if detail is not None:
            raise HTTPException(status_code=409, detail=detail)

    now = datetime.utcnow()
    expires_at = now + timedelta(days=payload.expires_in_days)
    raw_token = generate_secure_token()
    existing_pending = (
        db.query(WorkspaceInvite)
        .filter(
            WorkspaceInvite.workspace_id == workspace_id,
            func.lower(WorkspaceInvite.email) == normalized_email,
            WorkspaceInvite.status == "pending",
        )
        .order_by(WorkspaceInvite.id.desc())
        .with_for_update()
        .first()
    )

    if existing_pending:
        existing_proposals = db.query(WorkspaceMemberAccessAssignment).filter(
            WorkspaceMemberAccessAssignment.invitation_id == existing_pending.id,
            WorkspaceMemberAccessAssignment.status.in_(["proposed", "pending"]),
        ).all()
        for proposal in existing_proposals:
            live_override_domains = active_assignment_override_domains(db, proposal)
            if live_override_domains:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "This pending invitation contains legacy override grants that must be reconciled before the invitation can be replaced. "
                        f"Affected domains: {', '.join(live_override_domains)}. "
                        "The existing invitation and grants have been preserved."
                    ),
                )
            live_elevated = db.query(WorkspaceElevatedPermissionGrant.id).filter(
                WorkspaceElevatedPermissionGrant.assignment_id == proposal.id,
                WorkspaceElevatedPermissionGrant.status.in_(["pending_approval", "active", "suspended"]),
            ).count()
            if live_elevated:
                raise HTTPException(
                    status_code=409,
                    detail="This pending invitation has live elevated permission requests or grants that must be reconciled before replacement. The invitation and grants have been preserved.",
                )
        _retire_invitation_assignments(
            db,
            existing_pending.id,
            "Invitation configuration replaced by a newer proposal.",
        )
        existing_pending.role = "member"
        existing_pending.token = None
        existing_pending.token_hash = hash_token(raw_token)
        existing_pending.expires_at = expires_at
        existing_pending.invited_by_user_id = access.user_id
        existing_pending.full_name = payload.full_name.strip() if payload.full_name else None
        existing_pending.organizational_designation = payload.organizational_designation.strip() if payload.organizational_designation else None
        existing_pending.department = payload.department.strip() if payload.department else None
        existing_pending.membership_description = payload.membership_description.strip() if payload.membership_description else None
        existing_pending.configuration_version = max(1, int(existing_pending.configuration_version or 1)) + 1
        existing_pending.updated_at = now
        # A replacement token has not been delivered; do not retain the old
        # invitation's delivery marker.
        existing_pending.sent_at = None
        invite = existing_pending
    else:
        invite = WorkspaceInvite(
            workspace_id=workspace_id,
            email=normalized_email,
            role="member",
            token=None,
            token_hash=hash_token(raw_token),
            status="pending",
            invited_by_user_id=access.user_id,
            created_at=now,
            expires_at=expires_at,
            full_name=payload.full_name.strip() if payload.full_name else None,
            organizational_designation=payload.organizational_designation.strip() if payload.organizational_designation else None,
            department=payload.department.strip() if payload.department else None,
            membership_description=payload.membership_description.strip() if payload.membership_description else None,
            configuration_version=1,
        )
        db.add(invite)

    db.flush()
    previous_assignments = (
        db.query(WorkspaceMemberAccessAssignment)
        .filter(WorkspaceMemberAccessAssignment.invitation_id == invite.id)
        .all()
    )
    assignment_version = max([row.assignment_version for row in previous_assignments] or [0]) + 1
    if payload.profile_version_id is not None:
        require_profile_version_entitlement(
            db,
            workspace_id=workspace_id,
            profile_version_id=payload.profile_version_id,
        )
        if payload.domain_access:
            raise HTTPException(
                status_code=422,
                detail="Choose either a published access profile with explicit overrides or a manual domain matrix, not both.",
            )
        assignment = create_invitation_profile_assignment(
            db,
            workspace_id=workspace_id,
            invitation_id=invite.id,
            profile_version_id=payload.profile_version_id,
            actor_user_id=access.user_id,
            overrides=payload.profile_overrides,
            scopes=payload.scopes,
            elevated_permissions=payload.elevated_permissions,
            reason="Proposed published access profile attached to invitation; not active until authenticated acceptance.",
        )
    else:
        if payload.profile_overrides:
            raise HTTPException(status_code=422, detail="Profile overrides require a selected published profile version.")
        assignment = create_access_assignment(
            db,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
            invitation_id=invite.id,
            status="proposed",
            assignment_version=assignment_version,
            domain_access=payload.domain_access,
            scopes=payload.scopes,
            elevated_permissions=payload.elevated_permissions,
            reason="Proposed manual access configuration attached to invitation; not active until authenticated acceptance.",
        )
    db.commit()
    db.refresh(invite)
    result = serialize_invite(invite, issued_token=raw_token)
    result["proposed_access"] = serialize_assignment(db, assignment)
    result["invite_link_path"] = f"/invites/accept#token={raw_token}"
    # No email delivery is claimed here: this route creates a secure invitation
    # and returns a one-time sharing link. sent_at stays NULL until a mail adapter
    # confirms delivery in a later integration stage.
    return result


@workspace_invites_router.get("/workspaces/{workspace_id}/invites")
def list_workspace_invites_v2(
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
    _workspace_access_matches(workspace_id, access)
    expire_stale_pending_invites(workspace_id, db)
    rows = (
        db.query(WorkspaceInvite)
        .filter(WorkspaceInvite.workspace_id == workspace_id)
        .order_by(WorkspaceInvite.id.desc())
        .all()
    )
    result = []
    for invite in rows:
        item = serialize_invite(invite)
        item["proposed_access"] = serialize_invitation_access(db, invite)
        result.append(item)
    return result


@workspace_invites_router.post("/workspaces/{workspace_id}/invites/{invite_id}/revoke")
def revoke_workspace_invite_v2(
    workspace_id: int,
    invite_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            MEMBERSHIP_MANAGE,
            "feature.administration.page.members.access",
            "subdomain",
            "administration:members",
        )
    ),
    _administer: V2WorkspaceAuthorization = Depends(_INVITE_ADMINISTER),
):
    _workspace_access_matches(workspace_id, access)
    invite = (
        db.query(WorkspaceInvite)
        .filter(WorkspaceInvite.workspace_id == workspace_id, WorkspaceInvite.id == invite_id)
        .with_for_update()
        .first()
    )
    if invite is None:
        raise HTTPException(status_code=404, detail="Invite not found.")
    if invite.status == "pending":
        invite.status = "revoked"
        invite.revoked_at = datetime.utcnow()
        invite.revoked_by_user_id = access.user_id
        invite.revocation_reason = "Invitation revoked by a workspace administrator."
        _retire_invitation_assignments(db, invite.id, invite.revocation_reason)
        db.commit()
        db.refresh(invite)
    return serialize_invite(invite)


def _activate_v2_access_after_acceptance(
    response: dict[str, Any],
    *,
    current_user: User,
    db: Session,
) -> dict[str, Any]:
    invite_data = response.get("invite") if isinstance(response, dict) else None
    if not isinstance(invite_data, dict) or not invite_data.get("id") or not invite_data.get("workspace_id"):
        raise HTTPException(status_code=500, detail="Accepted invitation response did not include its canonical identifiers.")
    invite_id = int(invite_data["id"])
    workspace_id = int(invite_data["workspace_id"])
    # The SECURITY DEFINER function has confirmed acceptance. Only now bind
    # this authenticated principal to the workspace context for V2 activation.
    set_rls_workspace_context(db, current_user.id, workspace_id)
    invite = (
        db.query(WorkspaceInvite)
        .filter(WorkspaceInvite.id == invite_id, WorkspaceInvite.workspace_id == workspace_id)
        .first()
    )
    membership = (
        db.query(WorkspaceMembership)
        .filter(
            WorkspaceMembership.workspace_id == workspace_id,
            WorkspaceMembership.user_id == current_user.id,
        )
        .first()
    )
    if invite is None or membership is None:
        raise HTTPException(status_code=500, detail="Accepted invitation or resulting membership could not be resolved for V2 activation.")
    assignment = activate_invitation_access(
        db,
        invite=invite,
        membership=membership,
        actor_user_id=current_user.id,
    )
    db.commit()
    db.refresh(membership)
    response["membership"].update({
        "membership_id": membership.id,
        "membership_status": membership.membership_status,
        "membership_version": membership.membership_version,
        "access_assignment_id": assignment.id,
        "access_assignment_version": assignment.assignment_version,
    })
    response["access"] = serialize_assignment(db, assignment)
    response["v2_access_activation"] = "active"
    return response


@router.post("/accept")
def accept_workspace_invite_via_body(
    payload: WorkspaceInviteAccept,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    response = accept_invite_by_token(payload.token, current_user, db)
    try:
        activated = _activate_v2_access_after_acceptance(
            response, current_user=current_user, db=db
        )
    except Exception:
        # Acceptance was already committed by the protected DB function.
        # A subsequent retry receives already_accepted and safely retries this
        # idempotent access activation without reusing the raw invitation token.
        db.rollback()
        raise

    # The canonical invitation transition and V2 access activation have both
    # committed. The SQL publisher validates those committed rows and resolves
    # the original inviter/active-admin recipient policy itself.
    invite_data = activated.get("invite") if isinstance(activated, dict) else {}
    if isinstance(invite_data, dict):
        try:
            publish_workspace_invitation_accepted_after_commit(
                db,
                workspace_id=int(invite_data["workspace_id"]),
                actor_user_id=int(current_user.id),
                invite_id=int(invite_data["id"]),
            )
        except (KeyError, TypeError, ValueError):
            # A malformed response must not turn a committed acceptance into an
            # apparent failure; the source can be recovered by reconciliation.
            pass
    return activated
