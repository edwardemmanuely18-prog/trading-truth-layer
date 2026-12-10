from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_workspace_member
from app.api.authorization_v2_deps import require_optional_mapped_entitlement
from app.core.db import get_db
from app.models import WorkspaceMembership, User, Workspace

router = APIRouter()


@router.get("/workspace/{workspace_id}/members")
def get_workspace_members(
    workspace_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _commercial_entitlement: None = Depends(
        require_optional_mapped_entitlement(
            "feature.administration.page.members.access",
            "subdomain",
            "administration:members",
        )
    ),
):
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise HTTPException(status_code=404, detail="Workspace not found")

    membership = require_workspace_member(workspace_id, current_user, db)
    if getattr(workspace, "is_internal_workspace", False) and membership.role not in {"owner", "auditor"}:
        raise HTTPException(status_code=403, detail="Internal workspace restricted to owners and auditors")

    members = (
        db.query(WorkspaceMembership, User)
        .join(User, WorkspaceMembership.user_id == User.id)
        .filter(WorkspaceMembership.workspace_id == workspace_id)
        .order_by(WorkspaceMembership.id.asc())
        .all()
    )

    return [
        {
            "id": row.WorkspaceMembership.id,
            "user_id": row.User.id,
            "email": row.User.email,
            "name": row.User.name,
            "role": row.WorkspaceMembership.role,
        }
        for row in members
    ]
