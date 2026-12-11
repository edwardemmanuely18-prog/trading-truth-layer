"""Shared, fail-closed publisher for approved TTL source-domain events."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.rls_context import context_values
from app.models.notifications_v2 import NotificationEventReceiptV2
from app.services.notifications_v2.delivery.enqueue import (
    EnqueueResult,
    enqueue_recipient_notification,
)

_DOMAIN_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_EVENT_RE = re.compile(r"^[A-Z][A-Z0-9_.-]{0,119}$")
_ENTITY_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,95}$")
_SEVERITIES = {"INFO", "LOW", "MEDIUM", "HIGH", "CRITICAL"}
_TEMPLATE_KEY = "workspace_notice_v1"
_SCHEMA_VERSION = 1


@dataclass(frozen=True, slots=True)
class PublishedSourceNotification:
    source_event_id: str
    source_event_type: str
    receipt_id: UUID
    enqueue_result: EnqueueResult


def _bounded_identifier(value: Any, label: str, maximum: int = 128) -> str:
    normalized = str(value or "").strip()
    if not normalized or len(normalized) > maximum or any(ord(ch) < 32 or ord(ch) == 127 for ch in normalized):
        raise ValueError(f"NOTIFICATIONS_{label}_INVALID")
    return normalized


def _sha256_payload(payload: Mapping[str, Any]) -> str:
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def publish_source_event_notification(
    db: Session,
    *,
    workspace_id: int,
    source_domain: str,
    source_event_id: str,
    source_event_type: str,
    source_entity_type: str,
    source_entity_id: str,
    severity: str,
    safe_context_json: Mapping[str, Any],
    title_text: str,
    summary_text: str,
    occurred_at: datetime | None = None,
    actor_user_id: int | None = None,
    correlation_id: str | None = None,
    causation_id: str | None = None,
) -> PublishedSourceNotification:
    """Persist an immutable event receipt and enqueue only the verified actor.

    The caller must already be inside an authenticated workspace route whose
    dependencies established the RLS context. Initial 02B publishers deliberately
    notify only that same actor. Role-based and cross-member routing are deferred
    until their recipient-resolution policy has a separately approved contract.
    This function never commits; the source route owns the notification transaction.
    """
    try:
        workspace_id = int(workspace_id)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("NOTIFICATIONS_WORKSPACE_ID_INVALID") from exc
    if workspace_id <= 0:
        raise ValueError("NOTIFICATIONS_WORKSPACE_ID_INVALID")

    scope = context_values(db)
    if scope.get("workspace_id") != str(workspace_id) or not scope.get("user_id"):
        raise RuntimeError("NOTIFICATIONS_VERIFIED_WORKSPACE_SCOPE_REQUIRED")
    try:
        scoped_user_id = int(scope["user_id"])
    except (TypeError, ValueError, OverflowError) as exc:
        raise RuntimeError("NOTIFICATIONS_VERIFIED_ACTOR_REQUIRED") from exc
    if scoped_user_id <= 0:
        raise RuntimeError("NOTIFICATIONS_VERIFIED_ACTOR_REQUIRED")
    if actor_user_id is not None and int(actor_user_id) != scoped_user_id:
        raise RuntimeError("NOTIFICATIONS_SOURCE_ACTOR_SCOPE_MISMATCH")

    domain = str(source_domain or "").strip().lower()
    event_type = str(source_event_type or "").strip().upper()
    entity_type = str(source_entity_type or "").strip().lower()
    event_id = _bounded_identifier(source_event_id, "SOURCE_EVENT_ID")
    entity_id = _bounded_identifier(source_entity_id, "SOURCE_ENTITY_ID")
    severity_value = str(severity or "").strip().upper()
    if not _DOMAIN_RE.fullmatch(domain):
        raise ValueError("NOTIFICATIONS_SOURCE_DOMAIN_INVALID")
    if not _EVENT_RE.fullmatch(event_type):
        raise ValueError("NOTIFICATIONS_SOURCE_EVENT_TYPE_INVALID")
    if not _ENTITY_RE.fullmatch(entity_type):
        raise ValueError("NOTIFICATIONS_SOURCE_ENTITY_TYPE_INVALID")
    if severity_value not in _SEVERITIES:
        raise ValueError("NOTIFICATIONS_SEVERITY_INVALID")

    if not isinstance(safe_context_json, Mapping):
        raise ValueError("NOTIFICATIONS_SAFE_CONTEXT_MUST_BE_OBJECT")
    safe_context = dict(safe_context_json)
    encoded_context = json.dumps(safe_context, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    if len(encoded_context) > 16_384:
        raise ValueError("NOTIFICATIONS_SAFE_CONTEXT_TOO_LARGE")

    title = str(title_text or "").strip()
    summary = str(summary_text or "").strip()
    if not title or len(title) > 160 or any(ord(ch) < 32 or ord(ch) == 127 for ch in title):
        raise ValueError("NOTIFICATIONS_TITLE_INVALID")
    if not summary or len(summary) > 1000 or any(ord(ch) < 32 or ord(ch) == 127 for ch in summary):
        raise ValueError("NOTIFICATIONS_SUMMARY_INVALID")

    occurred = occurred_at or datetime.now(timezone.utc)
    if occurred.tzinfo is None or occurred.utcoffset() is None:
        raise ValueError("NOTIFICATIONS_OCCURRED_AT_MUST_BE_TIMEZONE_AWARE")

    correlation = _bounded_identifier(correlation_id, "CORRELATION_ID") if correlation_id else event_id
    causation = _bounded_identifier(causation_id, "CAUSATION_ID") if causation_id else None
    payload = {
        "workspace_id": workspace_id,
        "source_domain": domain,
        "source_event_id": event_id,
        "schema_version": _SCHEMA_VERSION,
        "source_event_type": event_type,
        "source_entity_type": entity_type,
        "source_entity_id": entity_id,
        "actor_kind": "INTERNAL_USER",
        "actor_id": str(scoped_user_id),
        "severity": severity_value,
        "visibility_class": "WORKSPACE_INTERNAL",
        "correlation_id": correlation,
        "causation_id": causation,
        "safe_context_json": safe_context,
    }
    payload_sha256 = _sha256_payload(payload)

    insert_stmt = (
        pg_insert(NotificationEventReceiptV2)
        .values(
            workspace_id=workspace_id,
            source_domain=domain,
            source_event_id=event_id,
            schema_version=_SCHEMA_VERSION,
            source_event_type=event_type,
            source_entity_type=entity_type,
            source_entity_id=entity_id,
            occurred_at=occurred,
            actor_kind="INTERNAL_USER",
            actor_id=str(scoped_user_id),
            severity=severity_value,
            visibility_class="WORKSPACE_INTERNAL",
            correlation_id=correlation,
            causation_id=causation,
            safe_context_json=safe_context,
            payload_sha256=payload_sha256,
        )
        .on_conflict_do_nothing(
            index_elements=[
                NotificationEventReceiptV2.workspace_id,
                NotificationEventReceiptV2.source_domain,
                NotificationEventReceiptV2.source_event_id,
            ]
        )
        .returning(NotificationEventReceiptV2.receipt_id)
    )
    receipt_id = db.execute(insert_stmt).scalar_one_or_none()

    if receipt_id is None:
        existing = db.execute(
            select(NotificationEventReceiptV2).where(
                NotificationEventReceiptV2.workspace_id == workspace_id,
                NotificationEventReceiptV2.source_domain == domain,
                NotificationEventReceiptV2.source_event_id == event_id,
            )
        ).scalar_one_or_none()
        if existing is None:
            raise RuntimeError("NOTIFICATIONS_IDEMPOTENCY_LOOKUP_FAILED")
        if existing.payload_sha256 != payload_sha256:
            raise RuntimeError("NOTIFICATIONS_EVENT_ID_PAYLOAD_CONFLICT")
        receipt_id = existing.receipt_id

    enqueue_result = enqueue_recipient_notification(
        db,
        workspace_id=workspace_id,
        receipt_id=receipt_id,
        recipient_user_id=scoped_user_id,
        template_key=_TEMPLATE_KEY,
        title_text=title,
        summary_text=summary,
    )
    return PublishedSourceNotification(
        source_event_id=event_id,
        source_event_type=event_type,
        receipt_id=receipt_id,
        enqueue_result=enqueue_result,
    )


__all__ = ["PublishedSourceNotification", "publish_source_event_notification"]
