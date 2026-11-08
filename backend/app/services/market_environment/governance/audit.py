from app.services.market_environment.models import MarketEnvironmentAuditEvent

def write_audit_event(db, *, workspace_id, actor_user_id, event_type, entity_type, entity_id, payload):
    event=MarketEnvironmentAuditEvent(workspace_id=workspace_id,actor_user_id=actor_user_id,event_type=event_type,entity_type=entity_type,entity_id=str(entity_id),event_payload=payload or {})
    db.add(event); return event
