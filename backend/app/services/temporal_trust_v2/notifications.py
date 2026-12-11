"""Temporal Trust V2 source-event adapter for Notifications V2."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.services.notifications_v2.source_publisher import (
    PublishedSourceNotification,
    publish_source_event_notification,
)

SOURCE_DOMAIN = "temporal_trust"
SOURCE_ENTITY_TYPE = "temporal_change_event"
_TI_SOURCE_TYPES = {"TRUST_INTELLIGENCE", "TRUST_INTELLIGENCE_V2", "TI"}
_DEFERRED_SOURCE_PREFIXES = ("IEC", "INSTITUTIONAL_EVIDENCE_CONNECTIVITY", "IIS", "INVESTIGATION_INFORMATION_SYSTEM", "IEAN")
_TI_EVENT_PREFIXES = ("TI_PILLAR_", "TI_STATE_")


@dataclass(frozen=True, slots=True)
class TemporalTrustNotification:
    publication: PublishedSourceNotification
    affected_claim_version_count: int
    revalidation_request_count: int


def _read(value: Any, name: str, default: Any = None) -> Any:
    if isinstance(value, dict):
        return value.get(name, default)
    return getattr(value, name, default)


def _positive_int(value: Any, field: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"TEMPORAL_NOTIFICATION_{field}_INVALID")
    try:
        normalized = int(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"TEMPORAL_NOTIFICATION_{field}_INVALID") from exc
    if normalized <= 0:
        raise ValueError(f"TEMPORAL_NOTIFICATION_{field}_INVALID")
    return normalized


def publish_temporal_revalidation_notification(db: Session, *, workspace_id: int, result: Any, actor_user_id: int) -> TemporalTrustNotification | None:
    """Publish one actor-only notice for a material event with affected claim versions.

    Call only from the authenticated Temporal Trust API route. Do not attach this
    to TemporalTrustService.record_event because IEC also uses that service directly
    under its separately deferred outbound-delivery contract.
    """
    workspace = _positive_int(workspace_id, "WORKSPACE_ID")
    actor = _positive_int(actor_user_id, "ACTOR_ID")
    event = _read(result, "event")
    if event is None:
        raise ValueError("TEMPORAL_NOTIFICATION_EVENT_REQUIRED")
    if not bool(_read(result, "materiality_requires_revalidation", False)):
        return None
    event_workspace = _positive_int(_read(event, "workspace_id"), "EVENT_WORKSPACE_ID")
    if event_workspace != workspace:
        raise ValueError("TEMPORAL_NOTIFICATION_EVENT_WORKSPACE_MISMATCH")
    source_type = str(_read(event, "source_type") or "").strip().upper()
    event_type = str(_read(event, "event_type") or "").strip().upper()
    if source_type in _TI_SOURCE_TYPES or source_type.startswith(_DEFERRED_SOURCE_PREFIXES) or event_type.startswith(_TI_EVENT_PREFIXES):
        return None
    requests = tuple(_read(result, "affected_claims", ()) or ())
    if not requests:
        return None
    unique_claim_versions: set[tuple[int, int]] = set()
    for request in requests:
        request_workspace = _positive_int(_read(request, "workspace_id"), "REQUEST_WORKSPACE_ID")
        if request_workspace != workspace:
            raise ValueError("TEMPORAL_NOTIFICATION_REQUEST_WORKSPACE_MISMATCH")
        claim_id = _positive_int(_read(request, "claim_id"), "CLAIM_ID")
        version = _positive_int(_read(request, "version_number"), "VERSION_NUMBER")
        unique_claim_versions.add((claim_id, version))
    if not unique_claim_versions:
        return None
    event_id = str(_read(event, "event_id") or "").strip()
    if not event_id:
        raise ValueError("TEMPORAL_NOTIFICATION_EVENT_ID_REQUIRED")
    materiality = str(_read(event, "materiality") or "UNKNOWN").strip().upper()
    severity = "HIGH" if materiality == "MATERIAL" else "MEDIUM"
    count = len(unique_claim_versions)
    request_count = len(requests)
    publication = publish_source_event_notification(
        db, workspace_id=workspace, source_domain=SOURCE_DOMAIN,
        source_event_id=event_id, source_event_type="TEMPORAL_REVALIDATION_REQUIRED",
        source_entity_type=SOURCE_ENTITY_TYPE, source_entity_id=event_id,
        severity=severity,
        safe_context_json={
            "materiality": materiality,
            "affected_claim_version_count": count,
            "revalidation_request_count": request_count,
        },
        title_text="Claim revalidation required",
        summary_text=(
            f"A {materiality.lower()} temporal change triggered revalidation "
            f"for {count} claim version(s). Review the Temporal Trust revalidation queue."
        ),
        actor_user_id=actor, correlation_id=event_id,
    )
    return TemporalTrustNotification(
        publication=publication,
        affected_claim_version_count=count,
        revalidation_request_count=request_count,
    )


__all__ = ["TemporalTrustNotification", "publish_temporal_revalidation_notification"]
