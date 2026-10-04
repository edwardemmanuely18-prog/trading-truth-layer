"""
TTL V2 Institutional Account Topology API.

The route exposes canonical workspace account identities used by Claim Builder.
It deliberately does not expose credentials or replace Provider Connections,
PSC, Evidence Registry, or TVS.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_workspace_member
from app.core.db import get_db
from app.models.user import User
from app.services.institutional_source_topology.service import (
    institutional_account_topology_service,
)


router = APIRouter(
    prefix="/workspaces/{workspace_id}/institutional-accounts",
    tags=["Institutional Account Topology"],
)


def _authorize_workspace(
    workspace_id: int,
    db: Session,
    current_user: User,
) -> None:
    """
    Perform workspace authorization while the request-scoped DB session
    is still available.

    No topology work is performed here.
    """
    require_workspace_member(
        workspace_id,
        current_user,
        db,
    )


def _release_request_db(db: Session) -> None:
    """
    Release the authorization/request DB session before entering the
    institutional topology service.

    The topology service owns its own persistence sessions, so keeping
    this request-scoped session open during reconciliation is unnecessary
    and can leave an idle PostgreSQL connection alive long enough for the
    remote database/provider to terminate it.
    """
    try:
        db.close()
    except SQLAlchemyError:
        try:
            db.invalidate()
        except Exception:
            pass

        try:
            db.close()
        except Exception:
            pass


@router.get(
    "",
    summary="List canonical institutional workspace accounts",
)
def list_institutional_accounts(
    workspace_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Return the canonical institutional account inventory.

    Authorization is performed first. The request DB session is then
    released before the topology persistence layer is queried.
    """
    _authorize_workspace(
        workspace_id,
        db,
        current_user,
    )

    _release_request_db(db)

    return institutional_account_topology_service.list_workspace_accounts(
        workspace_id,
    )


@router.post(
    "/reconcile",
    summary="Reconcile workspace account topology",
)
def reconcile_institutional_accounts(
    workspace_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Reconcile the workspace institutional account topology.

    Authorization uses the request-scoped DB session. Once authorization
    is complete, that session is explicitly released so the topology
    service can perform its own persistence work without retaining an
    unrelated request transaction.
    """
    _authorize_workspace(
        workspace_id,
        db,
        current_user,
    )

    _release_request_db(db)

    return institutional_account_topology_service.reconcile_workspace(
        workspace_id,
    )


__all__ = ["router"]