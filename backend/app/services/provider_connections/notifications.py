"""Provider Connections source adapter for Notifications V2.

This adapter publishes only the initiating, authenticated workspace operator's
recipient copy after a provider synchronization has returned successfully.
Provider Connections remains the source of synchronization truth; this module
creates an immutable notification event receipt and asks Notifications V2 to
apply its existing workspace policy, recipient preference, and RLS controls.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.rls_context import context_values
from app.models.notifications_v2 import NotificationEventReceiptV2
from app.services.notifications_v2.delivery.enqueue import (
    EnqueueResult,
    enqueue_recipient_notification,
)


SOURCE_DOMAIN = "provider_connections"
SOURCE_ENTITY_TYPE = "provider_connection"
SCHEMA_VERSION = 1
TEMPLATE_KEY = "workspace_notice_v1"

_EVENT_COMPLETED = "PROVIDER_CONNECTION_SYNC_COMPLETED"
_EVENT_COMPLETED_WITH_WARNINGS = "PROVIDER_CONNECTION_SYNC_COMPLETED_WITH_WARNINGS"
_EVENT_FAILED = "PROVIDER_CONNECTION_SYNC_FAILED"

_SYNC_ID_KEYS = (
    "synchronization_id",
    "uea_synchronization_id",
    "batch_id",
    "sync_id",
)
_NESTED_RESULT_KEYS = ("registry", "metrics", "metadata", "summary", "batch", "result")
_COUNT_KEYS = {
    "registered_evidence_count": ("registered_evidence_count", "registered"),
    "duplicate_evidence_count": ("duplicate_evidence_count", "duplicates"),
    "failed_evidence_count": ("failed_evidence_count", "failed"),
    "evidence_count": ("evidence_count", "raw_evidence_count", "total_evidence_count"),
}


@dataclass(frozen=True, slots=True)
class ProviderSyncNotificationResult:
    """Outcome of creating/reusing a receipt and enqueueing the actor's inbox item."""

    source_event_id: str
    source_event_type: str
    receipt_id: UUID
    enqueue_result: EnqueueResult


def _children(value: Any):
    """Yield only bounded, explicitly named result containers."""
    for key in _NESTED_RESULT_KEYS:
        item = _read_direct(value, key)
        if item is not None:
            yield item


def _read_direct(value: Any, key: str) -> Any:
    if isinstance(value, Mapping):
        return value.get(key)
    try:
        return getattr(value, key)
    except Exception:
        return None


def _find_value(value: Any, keys: tuple[str, ...], *, depth: int = 2) -> Any:
    if value is None:
        return None
    for key in keys:
        candidate = _read_direct(value, key)
        if candidate is not None:
            return candidate
    if depth > 0:
        for nested in _children(value):
            candidate = _find_value(nested, keys, depth=depth - 1)
            if candidate is not None:
                return candidate
    return None


def _nonnegative_int(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        return 0
    return max(0, min(parsed, 2_147_483_647))


def _result_outcome(result: Any, *, force_failed: bool = False) -> str:
    """Normalize Gateway, Financial and direct UEA result contracts."""
    if force_failed:
        return "FAILED"

    explicit_success = _find_value(result, ("successful", "success"))
    if explicit_success is not None:
        if isinstance(explicit_success, bool):
            return "COMPLETED" if explicit_success else "COMPLETED_WITH_WARNINGS"
        if isinstance(explicit_success, (int, float)):
            return "COMPLETED" if explicit_success != 0 else "COMPLETED_WITH_WARNINGS"
        normalized_success = str(explicit_success).strip().lower()
        if normalized_success in {"false", "failed", "failure", "0", "no"}:
            return "COMPLETED_WITH_WARNINGS"
        if normalized_success in {"true", "success", "successful", "1", "yes"}:
            return "COMPLETED"

    status = _find_value(result, ("status", "state", "outcome", "uea_status"))
    status_value = getattr(status, "value", status)
    normalized_status = str(status_value or "").strip().lower().rsplit(".", 1)[-1]
    if normalized_status in {
        "failed", "failure", "error", "errored", "unsuccessful",
        "cancelled", "canceled", "aborted",
    }:
        return "FAILED"
    if normalized_status in {
        "warning", "warnings", "partial", "partial_success",
        "completed_with_warnings", "degraded", "incomplete",
    }:
        return "COMPLETED_WITH_WARNINGS"
    if normalized_status in {
        "success", "successful", "complete", "completed", "done",
    }:
        return "COMPLETED"

    errors = _find_value(result, ("errors", "failures"))
    if errors:
        return "COMPLETED_WITH_WARNINGS"

    # A provider synchronization call that returns normally without an
    # explicit negative status is considered complete by its source contract.
    return "COMPLETED"


def _sync_identifier(
    result: Any,
    engine: str,
    connection_id: str,
    operation_id: str | None = None,
) -> str:
    candidate = _find_value(result, _SYNC_ID_KEYS)
    normalized = str(candidate or operation_id or "").strip()
    if not normalized:
        normalized = str(uuid4())
    if len(normalized) > 128 or any(ord(ch) < 32 or ord(ch) == 127 for ch in normalized):
        normalized = "sha256:" + hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    engine_key = re.sub(r"[^a-z0-9_.-]", "_", str(engine or "unknown").strip().lower())[:48] or "unknown"
    event_id = f"{connection_id}:{engine_key}:{normalized}"
    if len(event_id) > 128:
        event_id = "sha256:" + hashlib.sha256(event_id.encode("utf-8")).hexdigest()
    return event_id


def _safe_label(value: Any, fallback: str) -> str:
    normalized = str(value or "").strip()
    normalized = re.sub(r"[\x00-\x1f\x7f]", "", normalized)
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized[:64] or fallback


def _stable_payload_hash(payload: dict[str, Any]) -> str:
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def publish_provider_connection_sync_notification(
    db: Session,
    *,
    workspace_id: int,
    connection_id: str,
    provider: str,
    engine: str,
    result: Any,
    failed: bool = False,
    operation_id: str | None = None,
) -> ProviderSyncNotificationResult:
    """Persist an approved provider-sync receipt and enqueue it for the actor.

    The caller must run inside the existing authenticated workspace route and
    must commit/rollback its request Session. The recipient is derived from the
    verified RLS context, never supplied by the browser or provider.
    """
    workspace_id = int(workspace_id)
    connection_id = str(connection_id).strip()
    if (
        workspace_id <= 0
        or not connection_id
        or len(connection_id) > 128
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in connection_id)
    ):
        raise ValueError("PROVIDER_SYNC_NOTIFICATION_SOURCE_ID_INVALID")

    scope = context_values(db)
    if scope.get("workspace_id") != str(workspace_id) or not scope.get("user_id"):
        raise RuntimeError("PROVIDER_SYNC_NOTIFICATION_VERIFIED_WORKSPACE_SCOPE_REQUIRED")
    actor_user_id = int(scope["user_id"])
    if actor_user_id <= 0:
        raise RuntimeError("PROVIDER_SYNC_NOTIFICATION_VERIFIED_ACTOR_REQUIRED")

    provider_label = _safe_label(provider, "broker")
    engine_label = _safe_label(engine, "unknown")
    outcome = _result_outcome(result, force_failed=failed)
    if outcome == "FAILED":
        source_event_type = _EVENT_FAILED
        severity = "HIGH"
    elif outcome == "COMPLETED":
        source_event_type = _EVENT_COMPLETED
        severity = "INFO"
    else:
        source_event_type = _EVENT_COMPLETED_WITH_WARNINGS
        severity = "MEDIUM"
    source_event_id = _sync_identifier(
        result,
        engine_label,
        connection_id,
        operation_id=operation_id,
    )

    counts = {
        key: _nonnegative_int(_find_value(result, keys))
        for key, keys in _COUNT_KEYS.items()
    }
    safe_context = {
        "provider": provider_label,
        "engine": engine_label,
        "outcome": outcome,
        **counts,
    }

    if outcome == "FAILED":
        title = "Provider synchronization failed"
        summary = (
            f"Your {provider_label} provider connection synchronization attempt did not complete successfully. "
            "Review the connection status and acquired evidence before retrying."
        )
    elif outcome == "COMPLETED":
        title = "Provider synchronization completed"
        summary = (
            f"Your {provider_label} provider connection completed synchronization. "
            f"{counts['registered_evidence_count']} new evidence record(s) were registered; "
            f"{counts['duplicate_evidence_count']} duplicate(s) were recognized."
        )
    else:
        title = "Provider synchronization completed with warnings"
        summary = (
            f"Your {provider_label} provider connection synchronization finished with warnings; TTL could not confirm a fully successful registration. "
            f"{counts['registered_evidence_count']} new evidence record(s) were registered; "
            f"{counts['duplicate_evidence_count']} duplicate(s) were recognized; "
            f"{counts['failed_evidence_count']} evidence record(s) failed processing."
        )

    occurred_at = datetime.now(timezone.utc)
    stable_payload = {
        "workspace_id": workspace_id,
        "source_domain": SOURCE_DOMAIN,
        "source_event_id": source_event_id,
        "schema_version": SCHEMA_VERSION,
        "source_event_type": source_event_type,
        "source_entity_type": SOURCE_ENTITY_TYPE,
        "source_entity_id": connection_id,
        "actor_kind": "INTERNAL_USER",
        "actor_id": str(actor_user_id),
        "severity": severity,
        "visibility_class": "WORKSPACE_INTERNAL",
        "correlation_id": source_event_id,
        "causation_id": None,
        "safe_context_json": safe_context,
    }
    payload_sha256 = _stable_payload_hash(stable_payload)

    insert_stmt = (
        pg_insert(NotificationEventReceiptV2)
        .values(
            workspace_id=workspace_id,
            source_domain=SOURCE_DOMAIN,
            source_event_id=source_event_id,
            schema_version=SCHEMA_VERSION,
            source_event_type=source_event_type,
            source_entity_type=SOURCE_ENTITY_TYPE,
            source_entity_id=connection_id,
            occurred_at=occurred_at,
            actor_kind="INTERNAL_USER",
            actor_id=str(actor_user_id),
            severity=severity,
            visibility_class="WORKSPACE_INTERNAL",
            correlation_id=source_event_id,
            causation_id=None,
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
                NotificationEventReceiptV2.source_domain == SOURCE_DOMAIN,
                NotificationEventReceiptV2.source_event_id == source_event_id,
            )
        ).scalar_one_or_none()
        if existing is None:
            raise RuntimeError("PROVIDER_SYNC_NOTIFICATION_IDEMPOTENCY_LOOKUP_FAILED")
        if existing.payload_sha256 != payload_sha256:
            raise RuntimeError("PROVIDER_SYNC_NOTIFICATION_EVENT_ID_PAYLOAD_CONFLICT")
        receipt_id = existing.receipt_id

    enqueue_result = enqueue_recipient_notification(
        db,
        workspace_id=workspace_id,
        receipt_id=receipt_id,
        recipient_user_id=actor_user_id,
        template_key=TEMPLATE_KEY,
        title_text=title,
        summary_text=summary,
    )
    return ProviderSyncNotificationResult(
        source_event_id=source_event_id,
        source_event_type=source_event_type,
        receipt_id=receipt_id,
        enqueue_result=enqueue_result,
    )


__all__ = [
    "ProviderSyncNotificationResult",
    "publish_provider_connection_sync_notification",
]
