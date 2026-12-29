"""Platform Owner Control Centre authorization."""
from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.core.rls_context import (
    set_rls_platform_owner_directory_context,
    set_rls_platform_user_directory_context,
    set_rls_workspace_context,
)
from app.models.user import User
from app.models.workspace import Workspace
from app.models.workspace_founder_bootstrap import WorkspaceFounderBootstrap
from app.models.workspace_member_access_assignment import WorkspaceMemberAccessAssignment
from app.models.workspace_membership import WorkspaceMembership

PLATFORM_OWNER_WORKSPACE_ID = 1
OWNER_BASELINE_CODE = "workspace_owner_v2"


def _deny() -> HTTPException:
    return HTTPException(
        status_code=403,
        detail={
            "code": "platform_owner_access_required",
            "message": "A verified platform-owner browser session with MFA is required.",
        },
    )


def require_ttl_platform_owner(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    """Require the active founder of workspace 1, an MFA browser session and V2 owner baseline."""
    if (
        getattr(request.state, "ttl_auth_type", None) != "browser_session"
        or getattr(request.state, "ttl_session_mfa_verified", None) is not True
        or getattr(current_user, "email_verified", None) is not True
    ):
        raise _deny()

    membership = (
        db.query(WorkspaceMembership)
        .filter(
            WorkspaceMembership.workspace_id == PLATFORM_OWNER_WORKSPACE_ID,
            WorkspaceMembership.user_id == current_user.id,
            WorkspaceMembership.membership_status == "active",
        )
        .first()
    )
    if membership is None:
        raise _deny()

    set_rls_workspace_context(db, int(current_user.id), PLATFORM_OWNER_WORKSPACE_ID)

    workspace = (
        db.query(Workspace)
        .filter(
            Workspace.id == PLATFORM_OWNER_WORKSPACE_ID,
            Workspace.is_internal_workspace == 1,
        )
        .first()
    )
    if workspace is None:
        raise _deny()

    founder = (
        db.query(WorkspaceFounderBootstrap)
        .filter(
            WorkspaceFounderBootstrap.workspace_id == PLATFORM_OWNER_WORKSPACE_ID,
            WorkspaceFounderBootstrap.membership_id == membership.id,
            WorkspaceFounderBootstrap.founder_user_id == current_user.id,
        )
        .first()
    )
    if founder is None:
        raise _deny()

    now = func.now()
    assignment = (
        db.query(WorkspaceMemberAccessAssignment)
        .filter(
            WorkspaceMemberAccessAssignment.id == founder.assignment_id,
            WorkspaceMemberAccessAssignment.assignment_version == founder.assignment_version,
            WorkspaceMemberAccessAssignment.workspace_id == PLATFORM_OWNER_WORKSPACE_ID,
            WorkspaceMemberAccessAssignment.membership_id == membership.id,
            WorkspaceMemberAccessAssignment.status == "active",
            WorkspaceMemberAccessAssignment.baseline_code == OWNER_BASELINE_CODE,
            or_(WorkspaceMemberAccessAssignment.starts_at.is_(None), WorkspaceMemberAccessAssignment.starts_at <= now),
            or_(WorkspaceMemberAccessAssignment.expires_at.is_(None), WorkspaceMemberAccessAssignment.expires_at > now),
        )
        .first()
    )
    if assignment is None:
        raise _deny()

    # Existing platform_user_directory grants SELECT on users; the additional
    # transaction-local flag is used by this console's narrow SELECT policies.
    set_rls_platform_user_directory_context(db)
    set_rls_platform_owner_directory_context(db)
    return current_user
