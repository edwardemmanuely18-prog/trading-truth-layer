"""Compatibility wrappers for manual integrity alert actions.

All state changes are delegated to the Batch 1B database transition function;
all state changes are delegated to the database transition function; original alert rows are not modified here.
"""

from app.services.integrity.alert_transition_service import transition_alert_status


def acknowledge_alert(db, alert, user_id):
    return transition_alert_status(
        db,
        workspace_id=int(alert.workspace_id),
        alert_id=int(alert.id),
        to_status="acknowledged",
        actor_kind="internal_user",
        actor_id=str(user_id),
        reason="Integrity alert acknowledged by an authorized workspace user",
        source="integrity_alerts.acknowledge",
    )


def start_investigation(db, alert, user_id, notes):
    return transition_alert_status(
        db,
        workspace_id=int(alert.workspace_id),
        alert_id=int(alert.id),
        to_status="investigating",
        actor_kind="internal_user",
        actor_id=str(user_id),
        reason="Investigation started by an authorized workspace user",
        notes=notes,
        source="integrity_alerts.investigate",
    )


def resolve_alert(db, alert, user_id, notes):
    return transition_alert_status(
        db,
        workspace_id=int(alert.workspace_id),
        alert_id=int(alert.id),
        to_status="resolved",
        actor_kind="internal_user",
        actor_id=str(user_id),
        reason="Integrity alert resolved by an authorized workspace user",
        notes=notes,
        source="integrity_alerts.resolve",
    )


def close_alert(db, alert, user_id, notes="Integrity alert closed"):
    return transition_alert_status(
        db,
        workspace_id=int(alert.workspace_id),
        alert_id=int(alert.id),
        to_status="closed",
        actor_kind="internal_user",
        actor_id=str(user_id),
        reason=str(notes),
        notes=str(notes),
        source="integrity_alerts.close",
    )
