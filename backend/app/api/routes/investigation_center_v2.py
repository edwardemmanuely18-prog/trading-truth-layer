from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.v2_workspace_access import require_v2_workspace_operator_or_owner
from app.core.db import get_db
from app.services.investigation_center_v2.service import InvestigationCenterService

router = APIRouter(tags=["Investigation Center V2"])


class StatusRequest(BaseModel):
    status: str = Field(min_length=1, max_length=32)


@router.get("/workspaces/{workspace_id}/investigations/v2")
def list_investigations(
    workspace_id: int,
    status: str | None = None,
    claim_id: int | None = None,
    limit: int = 50,
    _: Any = Depends(require_v2_workspace_operator_or_owner),
    db: Session = Depends(get_db),
):
    return {
        "workspace_id": workspace_id,
        "investigations": InvestigationCenterService(db).list(
            workspace_id=workspace_id,
            status=status,
            claim_id=claim_id,
            limit=limit,
        ),
    }


@router.get("/workspaces/{workspace_id}/investigations/v2/{investigation_id}")
def get_investigation(
    workspace_id: int,
    investigation_id: str,
    _: Any = Depends(require_v2_workspace_operator_or_owner),
    db: Session = Depends(get_db),
):
    service = InvestigationCenterService(db)
    try:
        case = service.get(workspace_id=workspace_id, investigation_id=investigation_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    findings = db.execute(
        text(
            "SELECT * FROM ttl_investigation_findings_v2 "
            "WHERE investigation_id=:id ORDER BY detected_at"
        ),
        {"id": investigation_id},
    ).mappings().all()
    remediations = db.execute(
        text(
            "SELECT * FROM ttl_investigation_remediations_v2 "
            "WHERE investigation_id=:id ORDER BY due_at NULLS LAST"
        ),
        {"id": investigation_id},
    ).mappings().all()
    events = db.execute(
        text(
            "SELECT * FROM ttl_investigation_events_v2 "
            "WHERE investigation_id=:id ORDER BY occurred_at"
        ),
        {"id": investigation_id},
    ).mappings().all()

    return {
        "case": {
            "investigation_id": case.investigation_id,
            "workspace_id": case.workspace_id,
            "claim_id": case.claim_id,
            "version_number": case.version_number,
            "calculation_run_id": case.calculation_run_id,
            "case_type": case.case_type,
            "status": case.status,
            "materiality": case.materiality,
            "trigger_source": case.trigger_source,
            "trigger_key": case.trigger_key,
            "title": case.title,
            "summary": case.summary,
            "detected_at": case.detected_at,
            "actor_id": case.actor_id,
            "metadata": dict(case.metadata),
        },
        "findings": [dict(row) for row in findings],
        "remediations": [dict(row) for row in remediations],
        "events": [dict(row) for row in events],
    }


@router.post("/workspaces/{workspace_id}/investigations/v2/{investigation_id}/status")
def set_investigation_status(
    workspace_id: int,
    investigation_id: str,
    payload: StatusRequest,
    current_user: Any = Depends(require_v2_workspace_operator_or_owner),
    db: Session = Depends(get_db),
):
    try:
        return InvestigationCenterService(db).set_status(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            status=payload.status,
            actor_id=str(getattr(current_user, "id", None)) if current_user is not None else None,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
