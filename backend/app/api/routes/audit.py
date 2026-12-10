from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.models.audit_event import AuditEvent
from app.api.v2_workspace_access import require_v2_workspace_auditor_operator_or_owner

router = APIRouter()


def serialize_audit_event(event: AuditEvent):
    return {
        "id": event.id,
        "event_type": event.event_type,
        "entity_type": event.entity_type,
        "entity_id": event.entity_id,
        "actor_id": event.actor_id,
        "workspace_id": event.workspace_id,
        "provenance_scope": event.provenance_scope,
        "old_state": event.old_state,
        "new_state": event.new_state,
        "metadata_json": event.metadata_json,
        "created_at": event.created_at.isoformat() if event.created_at else None,
    }


def _workspace_events(db: Session, workspace_id: int):
    # Explicit filters remain in place even though the RLS policy supplies a
    # second boundary for the restricted runtime role. Table-owner sessions
    # bypass non-FORCE RLS and therefore must never rely on RLS alone.
    return db.query(AuditEvent).filter(
        AuditEvent.provenance_scope == "WORKSPACE",
        AuditEvent.workspace_id == str(workspace_id),
    )


@router.get("/workspaces/{workspace_id}/audit-events/latest")
def get_latest_audit_events(
    workspace_id: int,
    limit: int = Query(20, ge=1, le=200),
    user=Depends(require_v2_workspace_auditor_operator_or_owner),
    db: Session = Depends(get_db),
):
    events = _workspace_events(db, workspace_id).order_by(AuditEvent.id.desc()).limit(limit).all()
    return [serialize_audit_event(event) for event in events]


@router.get("/workspaces/{workspace_id}/audit-events/entity/{entity_type}/{entity_id}")
def get_audit_events_for_entity(
    workspace_id: int,
    entity_type: str,
    entity_id: str,
    user=Depends(require_v2_workspace_auditor_operator_or_owner),
    db: Session = Depends(get_db),
):
    events = _workspace_events(db, workspace_id).filter(
        AuditEvent.entity_type == entity_type,
        AuditEvent.entity_id == str(entity_id),
    ).order_by(AuditEvent.id.desc()).all()
    return [serialize_audit_event(event) for event in events]


@router.get("/workspaces/{workspace_id}/audit-events")
def get_audit_events_for_workspace(
    workspace_id: int,
    limit: int = Query(50, ge=1, le=500),
    user=Depends(require_v2_workspace_auditor_operator_or_owner),
    db: Session = Depends(get_db),
):
    events = _workspace_events(db, workspace_id).order_by(AuditEvent.id.desc()).limit(limit).all()
    return [serialize_audit_event(event) for event in events]


@router.get("/workspaces/{workspace_id}/audit-events/{audit_event_id}")
def get_audit_event_by_id(
    workspace_id: int,
    audit_event_id: int,
    user=Depends(require_v2_workspace_auditor_operator_or_owner),
    db: Session = Depends(get_db),
):
    event = _workspace_events(db, workspace_id).filter(AuditEvent.id == audit_event_id).first()
    if not event:
        raise HTTPException(status_code=404, detail="Audit event not found")
    return serialize_audit_event(event)
