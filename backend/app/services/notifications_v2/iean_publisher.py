"""Narrow IEAN-to-Notifications V2 publisher adapters.

The database functions are authoritative: they validate the canonical IEAN/audit
source rows, resolve the request owner, build and seal an immutable recipient
snapshot, and enforce event idempotency. This module deliberately performs no
recipient selection and never impersonates the request owner or reviewer.

Notification append is best-effort *after* the source transition/audit record has
already committed. A failed append therefore cannot undo canonical evidence
registration or the human review audit record; the bounded database reconciler
can recover eligible source records later.
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

_APPEND_SUBMISSION_SQL = text(
    "SELECT public.ttl_notifications_iean_append_submission_v2(:submission_id)"
)
_APPEND_REVIEW_SQL = text(
    "SELECT public.ttl_notifications_iean_append_review_v2(:audit_event_id)"
)


def _append_best_effort(
    db: Session,
    *,
    statement: Any,
    parameters: dict[str, Any],
    source_kind: str,
    source_id: str,
) -> bool:
    """Append in an isolated savepoint after the source commit.

    Non-PostgreSQL test/dev databases intentionally skip this PostgreSQL-only
    source-outbox integration. On PostgreSQL, failures are logged with stable
    identifiers only; submitted evidence, review notes, and SQL payloads are not
    included in logs. The function never makes the source operation fail.
    """
    try:
        bind = db.get_bind()
        dialect_name = getattr(getattr(bind, "dialect", None), "name", None)
    except Exception:
        dialect_name = None

    if dialect_name != "postgresql":
        return False

    try:
        with db.begin_nested():
            result = db.execute(statement, parameters).scalar_one_or_none()
            if result is None:
                raise RuntimeError("IEAN_NOTIFICATION_APPEND_RETURNED_NO_EVENT_ID")
        # The source transaction was committed by its owning service before this
        # method is called. This commit persists only the new notification outbox
        # envelope and sealed recipient snapshot.
        db.commit()
        return True
    except Exception:
        # A savepoint protects the completed source operation. Roll back any
        # remaining notification transaction state, not the already committed
        # source transition or audit event.
        try:
            db.rollback()
        except Exception:
            logger.exception(
                "IEAN notification append rollback failed; source_kind=%s source_id=%s",
                source_kind,
                source_id,
            )
        logger.exception(
            "IEAN notification append failed; source_kind=%s source_id=%s; source record remains committed and eligible for reconciliation",
            source_kind,
            source_id,
        )
        return False


def publish_iean_submission_registered_best_effort(
    db: Session,
    *,
    submission_id: str,
) -> bool:
    """Publish only a canonically registered IEAN submission."""
    normalized = str(submission_id or "").strip()
    if not normalized or len(normalized) > 64:
        raise ValueError("IEAN_SUBMISSION_ID_INVALID")
    return _append_best_effort(
        db,
        statement=_APPEND_SUBMISSION_SQL,
        parameters={"submission_id": normalized},
        source_kind="registration",
        source_id=normalized,
    )


def publish_iean_submission_review_best_effort(
    db: Session,
    *,
    audit_event_id: int,
) -> bool:
    """Publish only a committed, validated IEAN review audit event."""
    if isinstance(audit_event_id, bool) or not isinstance(audit_event_id, int) or audit_event_id <= 0:
        raise ValueError("IEAN_AUDIT_EVENT_ID_INVALID")
    return _append_best_effort(
        db,
        statement=_APPEND_REVIEW_SQL,
        parameters={"audit_event_id": audit_event_id},
        source_kind="review",
        source_id=str(audit_event_id),
    )


__all__ = [
    "publish_iean_submission_registered_best_effort",
    "publish_iean_submission_review_best_effort",
]
