"""Shared integrity-alert creation and automatic resolution operations."""

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.integrity_alert import IntegrityAlert
from app.models.integrity_alert_effective_state import IntegrityAlertEffectiveState
from app.services.audit_service import log_audit_event
from app.services.integrity.alert_transition_service import (
    set_alert_workspace_context,
    transition_alert_status,
)

SEVERITY_INFO = "INFO"
SEVERITY_WARNING = "WARNING"
SEVERITY_HIGH = "HIGH"
SEVERITY_CRITICAL = "CRITICAL"
SEVERITY_FATAL = "FATAL"


def create_alert(
    db: Session,
    workspace_id,
    severity,
    alert_type,
    entity_type,
    entity_id,
    message,
):
    """Create an alert only when no effective OPEN alert exists in this workspace."""
    workspace_id = int(workspace_id)
    set_alert_workspace_context(db, workspace_id)

    # Serialize concurrent deduplication attempts for this exact workspace/entity.
    # This lock is transaction-scoped and does not affect another tenant.
    dedupe_key = "|".join((
        str(workspace_id),
        str(alert_type),
        str(entity_type),
        str(entity_id),
    ))
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:dedupe_key, 1))"),
        {"dedupe_key": dedupe_key},
    )

    existing = (
        db.query(IntegrityAlertEffectiveState)
        .filter(
            IntegrityAlertEffectiveState.workspace_id == workspace_id,
            IntegrityAlertEffectiveState.alert_type == alert_type,
            IntegrityAlertEffectiveState.entity_type == entity_type,
            IntegrityAlertEffectiveState.entity_id == str(entity_id),
            IntegrityAlertEffectiveState.status == "open",
        )
        .first()
    )
    if existing is not None:
        return

    alert = IntegrityAlert(
        workspace_id=workspace_id,
        severity=severity,
        alert_type=alert_type,
        entity_type=entity_type,
        entity_id=str(entity_id),
        message=message,
    )
    db.add(alert)
    db.flush()

    state = transition_alert_status(
        db,
        workspace_id=workspace_id,
        alert_id=int(alert.id),
        to_status="open",
        actor_kind="service",
        actor_id="integrity_monitor",
        reason="Initial OPEN state recorded for a newly generated integrity alert",
        source="integrity_monitor.create_alert",
        expected_status=None,
        metadata={"alert_type": str(alert_type), "entity_type": str(entity_type)},
    )
    log_audit_event(
        db,
        event_type="integrity_alert.created",
        entity_type="integrity_alert",
        entity_id=str(alert.id),
        actor_id="integrity_monitor",
        workspace_id=str(workspace_id),
        new_state={"status": state["status"], "severity": str(severity), "alert_type": str(alert_type)},
        metadata={"entity_type": str(entity_type), "entity_id": str(entity_id)},
        commit=False,
    )


def resolve_alert(
    db: Session,
    alert_type,
    entity_type,
    entity_id,
    workspace_id=None,
):
    """Automatically resolve matching OPEN alerts in one explicit workspace.

    Scanner callers normally execute under an established ttl.workspace_id RLS
    context. An explicit workspace_id may also be supplied by future callers.
    The old helper's missing workspace predicate is deliberately not retained.
    """
    if workspace_id is None:
        workspace_context = db.execute(
            text("SELECT NULLIF(current_setting('ttl.workspace_id', true), '')")
        ).scalar_one_or_none()
        if workspace_context is None:
            raise PermissionError("Automatic alert resolution requires a workspace-scoped database context")
        workspace_id = int(workspace_context)
    else:
        workspace_id = int(workspace_id)
        set_alert_workspace_context(db, workspace_id)

    alerts = (
        db.query(IntegrityAlertEffectiveState)
        .filter(
            IntegrityAlertEffectiveState.workspace_id == workspace_id,
            IntegrityAlertEffectiveState.alert_type == alert_type,
            IntegrityAlertEffectiveState.entity_type == entity_type,
            IntegrityAlertEffectiveState.entity_id == str(entity_id),
            IntegrityAlertEffectiveState.status == "open",
        )
        .all()
    )

    for alert in alerts:
        transition_alert_status(
            db,
            workspace_id=workspace_id,
            alert_id=int(alert.id),
            to_status="resolved",
            actor_kind="service",
            actor_id="integrity_monitor",
            reason="The integrity scanner no longer observes the condition that created this alert",
            source="integrity_monitor.resolve_alert",
            expected_status=str(alert.status),
            metadata={"alert_type": str(alert_type), "entity_type": str(entity_type)},
        )

