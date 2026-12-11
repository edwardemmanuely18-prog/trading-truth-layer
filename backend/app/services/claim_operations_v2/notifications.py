"""Claim Operations V2 source-event adapters for Notifications V2."""
from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.services.notifications_v2.source_publisher import (
    PublishedSourceNotification,
    publish_source_event_notification,
)

SOURCE_DOMAIN = "claim_operations"
LIFECYCLE_ENTITY_TYPE = "ucs_claim"
GOVERNANCE_ENTITY_TYPE = "ucs_claim_governance"
_LIFECYCLE_EVENTS = {
    "VERIFY": ("CLAIM_VERIFIED", "Claim verification completed", "The claim was successfully verified."),
    "PUBLISH": ("CLAIM_PUBLISHED", "Claim published", "The claim was successfully published."),
    "LOCK": ("CLAIM_LOCKED", "Claim locked", "The claim was successfully locked."),
}
_GOVERNANCE_EVENTS = {
    "REVIEW": ("CLAIM_REVIEW_RECORDED", "Claim review recorded"),
    "DISPUTE": ("CLAIM_DISPUTE_RECORDED", "Claim dispute recorded"),
    "CHALLENGE": ("CLAIM_CHALLENGE_RECORDED", "Claim challenge recorded"),
    "APPROVAL": ("CLAIM_APPROVAL_RECORDED", "Claim approval recorded"),
}


@dataclass(frozen=True, slots=True)
class ClaimOperationsNotification:
    publication: PublishedSourceNotification
    event_type: str


def _read(record: Any, key: str, default: Any = None) -> Any:
    if isinstance(record, Mapping):
        return record.get(key, default)
    return getattr(record, key, default)


def _positive_int(value: Any, field: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"CLAIM_NOTIFICATION_{field}_INVALID")
    try:
        normalized = int(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"CLAIM_NOTIFICATION_{field}_INVALID") from exc
    if normalized <= 0:
        raise ValueError(f"CLAIM_NOTIFICATION_{field}_INVALID")
    return normalized


def _token(value: Any, maximum: int = 64) -> str:
    raw = getattr(value, "value", value)
    rendered = str(raw or "").strip().upper()
    if not rendered or len(rendered) > maximum or any(ord(ch) < 32 or ord(ch) == 127 for ch in rendered):
        raise ValueError("CLAIM_NOTIFICATION_CONTROLLED_VALUE_INVALID")
    return rendered


def _lifecycle_source_event_id(*, action: str, workspace_id: int, claim_id: int, version_number: int, audit_source_event_id: str) -> str:
    digest = hashlib.sha256(str(audit_source_event_id).encode("utf-8")).hexdigest()[:32]
    return f"claim-lifecycle:{action.lower()}:{workspace_id}:{claim_id}:{version_number}:{digest}"


def publish_claim_lifecycle_notification(
    db: Session, *, workspace_id: int, claim_id: int, version_number: int,
    claim_type: Any, lifecycle: Any, visibility: Any, action: str,
    audit_source_event_id: str, actor_user_id: int,
) -> ClaimOperationsNotification:
    """Publish only a fully persisted and materialized verify/publish/lock action."""
    workspace = _positive_int(workspace_id, "WORKSPACE_ID")
    claim = _positive_int(claim_id, "CLAIM_ID")
    version = _positive_int(version_number, "VERSION_NUMBER")
    actor = _positive_int(actor_user_id, "ACTOR_ID")
    normalized_action = _token(action, 16)
    mapped = _LIFECYCLE_EVENTS.get(normalized_action)
    if mapped is None:
        raise ValueError("CLAIM_NOTIFICATION_LIFECYCLE_ACTION_UNSUPPORTED")
    audit_identity = str(audit_source_event_id or "").strip()
    if not audit_identity:
        raise ValueError("CLAIM_NOTIFICATION_AUDIT_EVENT_REQUIRED")
    event_type, title, summary = mapped
    source_event_id = _lifecycle_source_event_id(
        action=normalized_action, workspace_id=workspace, claim_id=claim,
        version_number=version, audit_source_event_id=audit_identity,
    )
    publication = publish_source_event_notification(
        db, workspace_id=workspace, source_domain=SOURCE_DOMAIN,
        source_event_id=source_event_id, source_event_type=event_type,
        source_entity_type=LIFECYCLE_ENTITY_TYPE, source_entity_id=f"{claim}:{version}",
        severity="INFO",
        safe_context_json={
            "claim_id": claim, "version_number": version,
            "claim_type": _token(claim_type), "lifecycle": _token(lifecycle),
            "visibility": _token(visibility), "action": normalized_action,
        },
        title_text=title,
        summary_text=f"{summary} Claim {claim}, version {version}.",
        actor_user_id=actor, correlation_id=source_event_id,
    )
    return ClaimOperationsNotification(publication=publication, event_type=event_type)


def _governance_severity(record_type: str, status: str) -> str:
    if record_type == "REVIEW":
        if status in {"NEGATIVE", "REJECTED", "REVOKED"}:
            return "HIGH"
        if status in {"POSITIVE", "NEUTRAL", "APPROVED", "VERIFIED", "ACCEPTED"}:
            return "INFO"
        return "MEDIUM"
    if record_type in {"DISPUTE", "CHALLENGE"}:
        return "HIGH" if status in {"OPEN", "UNDER_REVIEW"} else "INFO"
    if record_type == "APPROVAL":
        if status in {"REJECTED", "REVOKED"}:
            return "HIGH"
        return "MEDIUM" if status == "PENDING" else "INFO"
    return "INFO"


def publish_claim_governance_record_notification(db: Session, *, workspace_id: int, record: Mapping[str, Any], actor_user_id: int) -> ClaimOperationsNotification:
    """Publish an approved governance record using its canonical immutable hash."""
    workspace = _positive_int(workspace_id, "WORKSPACE_ID")
    actor = _positive_int(actor_user_id, "ACTOR_ID")
    if _positive_int(_read(record, "workspace_id"), "RECORD_WORKSPACE_ID") != workspace:
        raise ValueError("CLAIM_NOTIFICATION_GOVERNANCE_WORKSPACE_MISMATCH")
    if str(_read(record, "actor_id") or "") != str(actor):
        raise ValueError("CLAIM_NOTIFICATION_GOVERNANCE_ACTOR_MISMATCH")
    record_type = _token(_read(record, "record_type"), 16)
    mapped = _GOVERNANCE_EVENTS.get(record_type)
    if mapped is None:
        raise ValueError("CLAIM_NOTIFICATION_GOVERNANCE_TYPE_UNSUPPORTED")
    record_id = _positive_int(_read(record, "id"), "GOVERNANCE_RECORD_ID")
    claim_id = _positive_int(_read(record, "claim_id"), "CLAIM_ID")
    version = _positive_int(_read(record, "version_number"), "VERSION_NUMBER")
    status = _token(_read(record, "status"), 32)
    record_hash = str(_read(record, "record_hash") or "").strip().lower()
    if len(record_hash) != 64 or any(ch not in "0123456789abcdef" for ch in record_hash):
        raise ValueError("CLAIM_NOTIFICATION_GOVERNANCE_HASH_INVALID")
    event_type, title = mapped
    source_event_id = f"claim-governance:{record_id}:{record_hash[:32]}"
    publication = publish_source_event_notification(
        db, workspace_id=workspace, source_domain=SOURCE_DOMAIN,
        source_event_id=source_event_id, source_event_type=event_type,
        source_entity_type=GOVERNANCE_ENTITY_TYPE, source_entity_id=str(record_id),
        severity=_governance_severity(record_type, status),
        safe_context_json={
            "claim_id": claim_id, "version_number": version,
            "governance_record_id": record_id, "record_type": record_type,
            "status": status,
        },
        title_text=title,
        summary_text=f"A {record_type.lower()} record was added to claim {claim_id}, version {version}.",
        actor_user_id=actor, correlation_id=source_event_id,
    )
    return ClaimOperationsNotification(publication=publication, event_type=event_type)


def publish_claim_governance_status_notification(
    db: Session, *, workspace_id: int, record: Mapping[str, Any], old_status: str,
    audit_source_event_id: str, actor_user_id: int,
) -> ClaimOperationsNotification | None:
    """Publish only real status changes, keyed by the canonical governance audit row."""
    previous = _token(old_status, 32)
    current = _token(_read(record, "status"), 32)
    if previous == current:
        return None
    workspace = _positive_int(workspace_id, "WORKSPACE_ID")
    actor = _positive_int(actor_user_id, "ACTOR_ID")
    if _positive_int(_read(record, "workspace_id"), "RECORD_WORKSPACE_ID") != workspace:
        raise ValueError("CLAIM_NOTIFICATION_GOVERNANCE_WORKSPACE_MISMATCH")
    # The persisted governance row retains its original creator actor_id. A
    # later status-change event is attributed to the current updater via the
    # verified Notifications workspace context, not that original creator.
    record_type = _token(_read(record, "record_type"), 16)
    if record_type not in _GOVERNANCE_EVENTS:
        return None
    record_id = _positive_int(_read(record, "id"), "GOVERNANCE_RECORD_ID")
    claim_id = _positive_int(_read(record, "claim_id"), "CLAIM_ID")
    version = _positive_int(_read(record, "version_number"), "VERSION_NUMBER")
    audit_id = str(audit_source_event_id or "").strip()
    if not audit_id or len(audit_id) > 128:
        raise ValueError("CLAIM_NOTIFICATION_GOVERNANCE_AUDIT_ID_INVALID")
    event_type = "CLAIM_GOVERNANCE_STATUS_CHANGED"
    publication = publish_source_event_notification(
        db, workspace_id=workspace, source_domain=SOURCE_DOMAIN,
        source_event_id=audit_id, source_event_type=event_type,
        source_entity_type=GOVERNANCE_ENTITY_TYPE, source_entity_id=str(record_id),
        severity=_governance_severity(record_type, current),
        safe_context_json={
            "claim_id": claim_id, "version_number": version,
            "governance_record_id": record_id, "record_type": record_type,
            "previous_status": previous, "status": current,
        },
        title_text="Claim governance status changed",
        summary_text=f"A {record_type.lower()} record for claim {claim_id}, version {version} changed status to {current}.",
        actor_user_id=actor, correlation_id=audit_id,
    )
    return ClaimOperationsNotification(publication=publication, event_type=event_type)


__all__ = [
    "ClaimOperationsNotification", "publish_claim_lifecycle_notification",
    "publish_claim_governance_record_notification", "publish_claim_governance_status_notification",
]
