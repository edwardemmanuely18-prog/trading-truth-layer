"""Narrow, best-effort source publisher for Market Environment terminal outcomes.

The authoritative acquisition transaction owns source status and audit persistence.
Notification capture and append run in isolated savepoints so a publisher failure
cannot turn a successful provider acquisition into a failed acquisition.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

_RESOLVER_VERSION = "me_original_requester_v1"

_RESOLVE_REQUESTER_SQL = text(
    "SELECT public.ttl_notifications_market_environment_resolve_requester_v2(CAST(:run_id AS varchar(36)))"
)
_APPEND_TERMINAL_SQL = text(
    "SELECT public.ttl_notifications_market_environment_append_v2(:audit_event_id)"
)
_RECONCILE_SQL = text(
    "SELECT public.ttl_notifications_market_environment_reconcile_v2(:batch_limit)"
)


def _unresolved_snapshot() -> dict[str, Any]:
    return {
        "resolver_version": _RESOLVER_VERSION,
        "resolution": "UNRESOLVED",
    }


def _as_json_object(value: Any) -> dict[str, Any] | None:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            return None
        return parsed if isinstance(parsed, dict) else None
    return None


def capture_requester_notification_snapshot(db: Session, run_id: str) -> dict[str, Any]:
    """Capture the original requester's active membership identity in the source txn.

    The narrow SECURITY DEFINER resolver locks the exact workspace membership and
    records only membership ID/version plus a resolver version/timestamp. If it is
    unavailable, the source audit still commits with an UNRESOLVED marker and the
    reconciler deliberately does not invent a later recipient.
    """
    db.flush()
    savepoint = db.begin_nested()
    try:
        raw = db.execute(_RESOLVE_REQUESTER_SQL, {"run_id": str(run_id)}).scalar_one_or_none()
        snapshot = _as_json_object(raw)
        if snapshot is None or snapshot.get("resolver_version") != _RESOLVER_VERSION:
            raise RuntimeError("ME_NOTIFICATION_REQUESTER_RESOLUTION_CONTRACT_INVALID")
        savepoint.commit()
        return snapshot
    except Exception as exc:
        if savepoint.is_active:
            savepoint.rollback()
        logger.warning(
            "Market Environment notification recipient resolution deferred; run_id=%s error_type=%s",
            str(run_id),
            type(exc).__name__,
        )
        return _unresolved_snapshot()


def append_terminal_source_notification(db: Session, audit_event_id: int) -> bool:
    """Append one terminal source event without taking ownership of the outer txn."""
    if int(audit_event_id) <= 0:
        raise ValueError("ME_NOTIFICATION_AUDIT_EVENT_ID_INVALID")
    db.flush()
    savepoint = db.begin_nested()
    try:
        db.execute(_APPEND_TERMINAL_SQL, {"audit_event_id": int(audit_event_id)})
        savepoint.commit()
        return True
    except Exception as exc:
        if savepoint.is_active:
            savepoint.rollback()
        logger.warning(
            "Market Environment notification append deferred to reconciliation; audit_event_id=%s error_type=%s",
            int(audit_event_id),
            type(exc).__name__,
        )
        return False


def reconcile_market_environment_source_notifications(
    db: Session,
    *,
    limit: int = 100,
) -> dict[str, Any] | None:
    """Recover a bounded page of terminal audit outcomes, committing independently."""
    bounded_limit = int(limit)
    if not 1 <= bounded_limit <= 100:
        raise ValueError("ME_NOTIFICATION_RECONCILIATION_LIMIT_INVALID")

    savepoint = db.begin_nested()
    try:
        raw = db.execute(_RECONCILE_SQL, {"batch_limit": bounded_limit}).scalar_one_or_none()
        result = _as_json_object(raw)
        if result is None:
            raise RuntimeError("ME_NOTIFICATION_RECONCILIATION_RESULT_INVALID")
        savepoint.commit()
        # execute_next() has no pending source-domain work at this point. Commit the
        # recovered source-event outbox rows even when the acquisition queue is empty.
        db.commit()
        return result
    except Exception as exc:
        if savepoint.is_active:
            savepoint.rollback()
        db.rollback()
        logger.warning(
            "Market Environment notification reconciliation deferred; error_type=%s",
            type(exc).__name__,
        )
        return None


__all__ = [
    "append_terminal_source_notification",
    "capture_requester_notification_snapshot",
    "reconcile_market_environment_source_notifications",
]
