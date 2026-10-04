from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.api.v2_workspace_access import require_v2_workspace_operator_or_owner
from app.core.db import get_db
from app.services.import_center_v2.service import ImportCenterError, ImportCenterService

router = APIRouter(tags=["Import Center V2"])


@router.post("/workspaces/{workspace_id}/import-center/v2/acquire")
async def acquire_imported_artifact(
    workspace_id: int,
    psc_id: str = Form(...),
    report_family: str = Form(...),
    profile_id: str | None = Form(default=None),
    claim_id: int | None = Form(default=None),
    file: UploadFile = File(...),
    current_user: Any = Depends(require_v2_workspace_operator_or_owner),
    db: Session = Depends(get_db),
):
    try:
        data = await file.read()
        artifact = ImportCenterService(db).acquire(
            workspace_id=workspace_id,
            psc_id=psc_id,
            report_family=report_family,
            profile_id=profile_id,
            claim_id=claim_id,
            filename=file.filename or "upload",
            content_type=file.content_type,
            data=data,
            actor_id=str(getattr(current_user, "id", None)) if current_user is not None else None,
        )
        return {"artifact": artifact}
    except ImportCenterError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/workspaces/{workspace_id}/import-center/v2/artifacts")
def list_imported_artifacts(
    workspace_id: int,
    limit: int = 50,
    _: Any = Depends(require_v2_workspace_operator_or_owner),
    db: Session = Depends(get_db),
):
    return {
        "workspace_id": workspace_id,
        "artifacts": ImportCenterService(db).list(
            workspace_id=workspace_id,
            limit=limit,
        ),
    }


@router.get("/workspaces/{workspace_id}/import-center/v2/artifacts/{artifact_id}")
def get_imported_artifact(
    workspace_id: int,
    artifact_id: str,
    _: Any = Depends(require_v2_workspace_operator_or_owner),
    db: Session = Depends(get_db),
):
    try:
        return {
            "artifact": ImportCenterService(db).get(
                workspace_id=workspace_id,
                artifact_id=artifact_id,
            )
        }
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
