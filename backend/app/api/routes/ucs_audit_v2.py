from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.routes.claim_operations_v2 import require_ucs_workspace_access
from app.core.db import get_db
from app.services.claim_operations_v2.audit_service import UCSSAuditService

router = APIRouter(tags=["UCS V2 Audit"])


@router.get("/workspaces/{workspace_id}/ucs/audit-events")
def list_ucs_v2_audit_events(
    workspace_id: int,
    claim_id: int | None = Query(default=None, ge=1),
    version_number: int | None = Query(default=None, ge=1),
    event_category: str | None = Query(default=None),
    event_type: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    before_id: int | None = Query(default=None, ge=1),
    _: Any = Depends(require_ucs_workspace_access),
    db: Session = Depends(get_db),
):
    return UCSSAuditService(db).list_events(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        event_category=event_category,
        event_type=event_type,
        limit=limit,
        before_id=before_id,
    )


@router.get("/workspaces/{workspace_id}/ucs/audit-events/{event_id}")
def get_ucs_v2_audit_event(
    workspace_id: int,
    event_id: int,
    _: Any = Depends(require_ucs_workspace_access),
    db: Session = Depends(get_db),
):
    event = UCSSAuditService(db).get_event(
        workspace_id=workspace_id,
        event_id=event_id,
    )
    if event is None:
        raise HTTPException(status_code=404, detail="V2 audit event not found")
    return event


__all__ = ["router", "list_ucs_v2_audit_events", "get_ucs_v2_audit_event"]
