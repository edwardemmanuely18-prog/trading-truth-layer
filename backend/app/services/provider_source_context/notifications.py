"""Provider Source Context lifecycle adapter for Notifications V2."""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Iterable

from sqlalchemy.orm import Session

from app.core.rls_context import context_values
from app.models.notifications_v2 import NotificationEventReceiptV2
from app.services.notifications_v2.source_publisher import (
    PublishedSourceNotification,
    publish_source_event_notification,
)
from app.services.provider_source_context.models.persistence import ProviderSourceContextEventModel
from app.services.provider_source_context.provenance import context_snapshot_hash

SOURCE_DOMAIN = "provider_source_context"
SOURCE_ENTITY_TYPE = "provider_source_context"


def _safe_label(value: object, fallback: str, maximum: int = 64) -> str:
    normalized = re.sub(r"[\x00-\x1f\x7f]", "", str(value or ""))
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized[:maximum] or fallback


@dataclass(frozen=True, slots=True)
class ProviderSourceContextNotification:
    source_event_id: str
    source_event_type: str
    publication: PublishedSourceNotification


def publish_provider_source_context_event_notification(
    db: Session,
    *,
    workspace_id: int,
    context,
    allowed_event_types: Iterable[str],
) -> ProviderSourceContextNotification | None:
    """Publish only the exact persisted PSC event matching the returned snapshot.

    The PSC repository writes its lifecycle event before this function runs.
    Matching the returned snapshot hash and source event type prevents selecting
    an unrelated/newer event from another PSC operation.
    """
    scope = context_values(db)
    if scope.get("workspace_id") != str(int(workspace_id)) or not scope.get("user_id"):
        raise RuntimeError("PROVIDER_SOURCE_CONTEXT_NOTIFICATION_VERIFIED_SCOPE_REQUIRED")
    actor_user_id = int(scope["user_id"])
    snapshot_hash = context_snapshot_hash(context)
    event_types = tuple(sorted({str(x).strip().upper() for x in allowed_event_types if str(x).strip()}))
    if not event_types:
        return None

    event = (
        db.query(ProviderSourceContextEventModel)
        .filter(
            ProviderSourceContextEventModel.workspace_id == int(workspace_id),
            ProviderSourceContextEventModel.psc_id == str(context.psc_id),
            ProviderSourceContextEventModel.after_hash == snapshot_hash,
            ProviderSourceContextEventModel.event_type.in_(event_types),
        )
        .order_by(
            ProviderSourceContextEventModel.occurred_at.desc(),
            ProviderSourceContextEventModel.id.desc(),
        )
        .first()
    )
    if event is None:
        return None
    if str(event.actor_id or "") != str(actor_user_id):
        raise RuntimeError("PROVIDER_SOURCE_CONTEXT_NOTIFICATION_ACTOR_MISMATCH")

    provider_name = _safe_label(
        context.source_identity.provider_name or context.source_identity.provider_id,
        "provider source",
    )
    state = str(context.state.value if hasattr(context.state, "value") else context.state).upper()
    old_state = str(event.old_state or "UNKNOWN").upper()
    event_type = str(event.event_type).upper()

    if event_type == "PSC_CREATED":
        notification_type = "PROVIDER_SOURCE_CONTEXT_CREATED"
        severity = "INFO"
        title = "Provider source context created"
        summary = f"A Provider Source Context for {provider_name} was created. Its current state is {state}."
    elif event_type == "PSC_DISCOVERY_CONTEXT_UPDATED":
        notification_type = "PROVIDER_SOURCE_CONTEXT_DISCOVERY_UPDATED"
        severity = "INFO"
        title = "Provider source discovery context updated"
        summary = f"Discovery context for {provider_name} was updated. Its current state is {state}."
    elif event_type == "PSC_STATE_CHANGED":
        notification_type = "PROVIDER_SOURCE_CONTEXT_STATE_CHANGED"
        severity = {
            "DEGRADED": "HIGH",
            "SUSPENDED": "HIGH",
            "REVOKED": "CRITICAL",
            "ARCHIVED": "MEDIUM",
        }.get(state, "INFO")
        title = "Provider source context state changed"
        summary = f"Provider source context {provider_name} changed state from {old_state} to {state}."
    else:
        return None

    publication = publish_source_event_notification(
        db,
        workspace_id=workspace_id,
        source_domain=SOURCE_DOMAIN,
        source_event_id=str(event.event_id),
        source_event_type=notification_type,
        source_entity_type=SOURCE_ENTITY_TYPE,
        source_entity_id=str(context.psc_id),
        severity=severity,
        safe_context_json={
            "provider_name": provider_name,
            "state": state,
            "old_state": old_state,
            "source_event_type": event_type,
        },
        title_text=title,
        summary_text=summary,
        occurred_at=event.occurred_at,
        actor_user_id=actor_user_id,
        correlation_id=str(event.event_id),
    )
    return ProviderSourceContextNotification(
        source_event_id=str(event.event_id),
        source_event_type=notification_type,
        publication=publication,
    )


__all__ = ["ProviderSourceContextNotification", "publish_provider_source_context_event_notification"]
