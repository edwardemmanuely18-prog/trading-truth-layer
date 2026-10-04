from __future__ import annotations

"""FastAPI-safe V2 workspace authorization dependencies.

The legacy workspace authorization helpers accept ``User`` and ``Session`` as
plain parameters. Passing those helpers directly to ``Depends(...)`` causes
FastAPI to interpret the SQLAlchemy ``User`` model as a request field and can
fail application startup with ``Invalid args for response field``.

These wrappers preserve the existing authorization rules while exposing
proper FastAPI dependency annotations.
"""

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_workspace_membership
from app.core.db import get_db
from app.models.user import User


def require_v2_workspace_operator_or_owner(
    workspace_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    """Authenticate the caller and require owner/operator workspace access.

    Returns the authenticated SQLAlchemy ``User`` instance so route handlers
    can use it for actor attribution. The legacy membership lookup remains
    authoritative; this wrapper only adapts it to FastAPI's dependency model.
    """

    membership = get_workspace_membership(
        workspace_id,
        current_user,
        db,
    )

    if membership.role not in {"owner", "operator"}:
        raise HTTPException(
            status_code=403,
            detail="Operator or owner role required for this workspace",
        )

    return current_user
