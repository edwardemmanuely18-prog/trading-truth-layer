from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.user import User
from app.models.workspace_membership import WorkspaceMembership

from app.services.authorization_v2 import AuthorizationService
from app.services.authorization_v2.authorization_context import AuthorizationContext
from app.services.authorization_v2.sqlalchemy_grant_store import (
    SQLAlchemyAuthorizationGrantStore,
)
from app.services.authorization_v2.errors import AuthorizationV2Error
from app.services.authorization_v2.legacy_adapter import build_internal_context


@dataclass(frozen=True, slots=True)
class V2WorkspaceAuthorization:
    """Request-scoped V2 authorization context for an internal workspace user."""

    workspace_id: int
    user_id: int
    membership: WorkspaceMembership
    context: AuthorizationContext
    service: AuthorizationService


def get_v2_workspace_authorization(
    workspace_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> V2WorkspaceAuthorization:
    """Resolve authenticated workspace membership into the canonical V2 context.

    This dependency is intentionally separate from the legacy V1 dependency
    layer. V1 routes may continue using ``app.api.deps`` while V2 routes
    converge here.
    """
    membership = (
        db.query(WorkspaceMembership)
        .filter(
            WorkspaceMembership.workspace_id == workspace_id,
            WorkspaceMembership.user_id == current_user.id,
        )
        .first()
    )

    candidate_memberships = (
        db.query(WorkspaceMembership)
        .filter(
            WorkspaceMembership.user_id == current_user.id,
        )
        .all()
    )

    print(
        "[AUTH V2 DEBUG]",
        {
            "workspace_id": workspace_id,
            "current_user_id": current_user.id,
            "current_user_email": current_user.email,
            "workspace_memberships": [
                {
                    "id": membership.id,
                    "workspace_id": membership.workspace_id,
                    "user_id": membership.user_id,
                    "role": membership.role,
                }
                for membership in candidate_memberships
            ],
        },
        flush=True,
    )

    if membership is None:
        raise HTTPException(
            status_code=403,
            detail=(
                "V2 workspace access denied: authenticated principal is not "
                "a member of this workspace."
            ),
        )

    context = build_internal_context(
        user_id=current_user.id,
        workspace_id=workspace_id,
        membership_role=membership.role,
        attributes={
            "email": current_user.email,
            "user_role": current_user.role,
            "workspace_membership_id": getattr(membership, "id", None),
        },
    )

    authorization = AuthorizationService(
        grant_store=SQLAlchemyAuthorizationGrantStore(db),
    )

    return V2WorkspaceAuthorization(
        workspace_id=workspace_id,
        user_id=current_user.id,
        membership=membership,
        context=context,
        service=authorization,
    )


def require_v2_workspace_access(
    access: V2WorkspaceAuthorization = Depends(
        get_v2_workspace_authorization,
    ),
) -> V2WorkspaceAuthorization:
    """Require authenticated V2 workspace membership."""
    return access


def require_v2_capability(capability: str):
    """FastAPI dependency factory for canonical V2 capability authorization."""

    def dependency(
        access: V2WorkspaceAuthorization = Depends(
            get_v2_workspace_authorization,
        ),
    ) -> V2WorkspaceAuthorization:
        try:
            access.service.require_capability(
                access.context,
                capability,
            )
        except (AuthorizationV2Error, PermissionError, ValueError) as exc:
            raise HTTPException(
                status_code=403,
                detail=str(exc),
            ) from exc

        return access

    return dependency


# Canonical read authorization for Trust Intelligence V2 surfaces.
# The capability is assigned through the legacy V1 -> V2 role bridge for
# internal roles that receive a read-oriented Trust Intelligence responsibility.
def require_v2_intelligence_access(
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability("intelligence.read"),
    ),
) -> V2WorkspaceAuthorization:
    return access
