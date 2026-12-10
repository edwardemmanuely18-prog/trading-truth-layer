from app.services.market_environment.models import MarketEnvironmentAuditEvent


def write_audit_event(
    db, *, workspace_id, actor_user_id, event_type, entity_type, entity_id, payload, provenance_scope=None
):
    if provenance_scope is None:
        provenance_scope = "WORKSPACE" if workspace_id is not None else ""
    provenance_scope = str(provenance_scope).strip().upper()
    if provenance_scope not in {"WORKSPACE", "PLATFORM"}:
        raise ValueError("NULL-workspace market-environment audit events require explicit PLATFORM provenance")
    if (provenance_scope == "WORKSPACE") != (workspace_id is not None):
        raise ValueError("Market Environment audit provenance does not match workspace_id")
    event = MarketEnvironmentAuditEvent(
        workspace_id=workspace_id,
        actor_user_id=actor_user_id,
        event_type=event_type,
        entity_type=entity_type,
        entity_id=str(entity_id),
        event_payload=payload or {},
        provenance_scope=provenance_scope,
    )
    db.add(event)
    return event
