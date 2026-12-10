from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_workspace_member
from app.core.db import get_db
from app.models.user import User
from app.services.evidence_coverage_v2.service import evidence_coverage_service

router = APIRouter(
    prefix="/workspaces/{workspace_id}/evidence-coverage/v2",
    tags=["V2 Evidence Coverage"],
)


def _authorize(workspace_id: int, db: Session, current_user: User) -> None:
    require_workspace_member(workspace_id, current_user, db)


@router.get("")
def get_coverage_matrix(
    workspace_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _authorize(workspace_id, db, current_user)
    return evidence_coverage_service.snapshot(workspace_id=workspace_id).as_dict()


@router.get("/{psc_id}")
def get_psc_coverage(
    workspace_id: int,
    psc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _authorize(workspace_id, db, current_user)
    try:
        return evidence_coverage_service.snapshot(
            workspace_id=workspace_id,
            psc_id=psc_id,
        ).as_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


__all__ = ["router"]
