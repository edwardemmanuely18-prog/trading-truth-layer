"""Provider Reporting source adapter for Notifications V2."""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session

from app.services.notifications_v2.source_publisher import (
    PublishedSourceNotification,
    publish_source_event_notification,
)

SOURCE_DOMAIN = "provider_reporting"
SOURCE_ENTITY_TYPE = "provider_reporting_connection"

_EVENT_COMPLETED = "PROVIDER_REPORT_SYNC_COMPLETED"
_EVENT_WARNINGS = "PROVIDER_REPORT_SYNC_COMPLETED_WITH_WARNINGS"
_EVENT_FAILED = "PROVIDER_REPORT_SYNC_FAILED"


@dataclass(frozen=True, slots=True)
class ProviderReportingNotification:
    publication: PublishedSourceNotification
    outcome: str


def _read(value: Any, key: str) -> Any:
    if isinstance(value, Mapping):
        return value.get(key)
    return getattr(value, key, None)


def _safe_label(value: Any, fallback: str, maximum: int = 64) -> str:
    text = re.sub(r"[\x00-\x1f\x7f]", "", str(value or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:maximum] or fallback


def _count(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return max(0, min(int(value or 0), 2_147_483_647))
    except (TypeError, ValueError, OverflowError):
        return 0


def _outcome(result: Any, *, failed: bool) -> str:
    if failed:
        return "FAILED"
    status = str(_read(result, "status") or "").strip().lower().rsplit(".", 1)[-1]
    if status in {"failed", "failure", "error", "errored", "cancelled", "canceled", "aborted"}:
        return "FAILED"
    nested = _read(result, "synchronization_result")
    errors = _read(result, "errors") or _read(nested, "errors")
    if errors:
        return "COMPLETED_WITH_WARNINGS"
    if status in {"partial", "partial_success", "warning", "warnings", "degraded", "incomplete"}:
        return "COMPLETED_WITH_WARNINGS"
    success = _read(result, "success")
    if success is False:
        return "COMPLETED_WITH_WARNINGS"
    return "COMPLETED"


def _event_identifier(
    reporting_connection_id: str,
    result: Any,
    operation_id: str | None,
) -> str:
    session_id = _read(result, "session_id")
    unique = str(session_id or operation_id or uuid4()).strip()
    raw = f"{reporting_connection_id}:{unique}"
    raw = re.sub(r"[\x00-\x1f\x7f]", "", raw)
    if len(raw) > 128:
        import hashlib
        raw = "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return raw


def publish_provider_reporting_sync_notification(
    db: Session,
    *,
    workspace_id: int,
    reporting_connection_id: str,
    provider_id: str | None,
    report_id: str,
    result: Any,
    failed: bool = False,
    operation_id: str | None = None,
) -> ProviderReportingNotification:
    connection_id = _safe_label(reporting_connection_id, "unknown", 128)
    provider = _safe_label(provider_id or _read(result, "provider"), "provider")
    report = _safe_label(report_id, "provider report", 96)
    outcome = _outcome(result, failed=failed)
    status = _safe_label(_read(result, "status"), outcome.lower(), 64)
    evidence_count = _count(_read(result, "evidence_count"))
    nested = _read(result, "synchronization_result")
    errors = _read(result, "errors") or _read(nested, "errors")
    if errors is None:
        error_count = 0
    elif isinstance(errors, (list, tuple, set)):
        error_count = len(errors)
    else:
        error_count = 1

    if outcome == "FAILED":
        event_type = _EVENT_FAILED
        severity = "HIGH"
        title = "Provider report synchronization failed"
        summary = f"The {provider} provider report synchronization did not complete successfully. Review Provider Reporting status before retrying."
    elif outcome == "COMPLETED_WITH_WARNINGS":
        event_type = _EVENT_WARNINGS
        severity = "MEDIUM"
        title = "Provider report synchronization completed with warnings"
        summary = f"The {provider} report {report} completed with {error_count} reported issue(s). Review the report synchronization result."
    else:
        event_type = _EVENT_COMPLETED
        severity = "INFO"
        title = "Provider report synchronization completed"
        summary = f"The {provider} report {report} synchronized successfully. {evidence_count} evidence item(s) were acquired."

    publication = publish_source_event_notification(
        db,
        workspace_id=workspace_id,
        source_domain=SOURCE_DOMAIN,
        source_event_id=_event_identifier(connection_id, result, operation_id),
        source_event_type=event_type,
        source_entity_type=SOURCE_ENTITY_TYPE,
        source_entity_id=connection_id,
        severity=severity,
        safe_context_json={
            "provider": provider,
            "report_id": report,
            "outcome": outcome,
            "status": status,
            "evidence_count": evidence_count,
            "error_count": error_count,
        },
        title_text=title,
        summary_text=summary,
    )
    return ProviderReportingNotification(publication=publication, outcome=outcome)


__all__ = ["ProviderReportingNotification", "publish_provider_reporting_sync_notification"]
