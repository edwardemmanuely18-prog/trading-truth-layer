from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.authorization_v2_deps import (
    get_v2_workspace_authorization,
    require_v2_domain_access,
)
from app.core.db import get_db
from app.models.integrity_alert_effective_state import IntegrityAlertEffectiveState
from app.models.user import User
from app.services.integrity.alert_transition_service import (
    AlertNotFoundError,
    AlertTransitionConflict,
    InvalidAlertTransition,
    transition_alert_status,
)

router = APIRouter(
    prefix="/integrity-alerts",
    tags=["integrity-alerts"],
)


def _authorized_alert_context(
    alert_id: int,
    workspace_id: int,
    request: Request,
    db: Session,
    current_user: User,
):
    # The established alert-id URL is retained. workspace_id is supplied as a
    # required query parameter so Authorization V2 can establish tenant scope
    # before any alert row is read.
    workspace_id = int(workspace_id)
    access = get_v2_workspace_authorization(
        workspace_id=workspace_id,
        request=request,
        db=db,
        current_user=current_user,
    )
    require_v2_domain_access("evidence_registry", "operating")(access)

    alert = (
        db.query(IntegrityAlertEffectiveState)
        .filter(
            IntegrityAlertEffectiveState.id == alert_id,
            IntegrityAlertEffectiveState.workspace_id == workspace_id,
        )
        .first()
    )
    if alert is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    return workspace_id, alert


def _apply_manual_transition(
    *,
    alert_id: int,
    workspace_id: int,
    target_status: str,
    reason: str,
    notes: str | None,
    source: str,
    request: Request,
    db: Session,
    current_user: User,
):
    workspace_id, alert = _authorized_alert_context(
        alert_id, workspace_id, request, db, current_user
    )
    try:
        result = transition_alert_status(
            db,
            workspace_id=workspace_id,
            alert_id=alert_id,
            to_status=target_status,
            actor_kind="internal_user",
            actor_id=str(current_user.id),
            reason=reason,
            notes=notes,
            source=source,
            expected_status=str(alert.status),
        )
        db.commit()
        return {"status": result["status"]}
    except AlertNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail="Alert not found") from exc
    except AlertTransitionConflict as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except InvalidAlertTransition as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception:
        db.rollback()
        raise


@router.post("/{alert_id}/acknowledge")
def acknowledge(
    alert_id: int,
    workspace_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return _apply_manual_transition(
        alert_id=alert_id,
        workspace_id=workspace_id,
        target_status="acknowledged",
        reason="Integrity alert acknowledged by an authorized workspace user",
        notes=None,
        source="integrity_alerts.acknowledge",
        request=request,
        db=db,
        current_user=current_user,
    )


@router.post("/{alert_id}/resolve")
def resolve(
    alert_id: int,
    workspace_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return _apply_manual_transition(
        alert_id=alert_id,
        workspace_id=workspace_id,
        target_status="resolved",
        reason="Integrity alert resolved manually by an authorized workspace user",
        notes="Resolved manually",
        source="integrity_alerts.resolve",
        request=request,
        db=db,
        current_user=current_user,
    )


@router.post("/{alert_id}/investigate")
def investigate(
    alert_id: int,
    workspace_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return _apply_manual_transition(
        alert_id=alert_id,
        workspace_id=workspace_id,
        target_status="investigating",
        reason="Investigation started by an authorized workspace user",
        notes="Investigation started",
        source="integrity_alerts.investigate",
        request=request,
        db=db,
        current_user=current_user,
    )
