"""Platform-scoped Feedback Centre notifications.

These records extend the TTL notification experience to platform staff without
pretending that platform staff are members of the customer workspace that
submitted the feedback. Recipient eligibility is checked again by the route
and enforced by PostgreSQL RLS.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.feedback_centre_v1 import PlatformFeedbackNotificationV2


class PlatformFeedbackNotificationNotFound(LookupError):
    """The notification does not belong to the authenticated platform recipient."""


class PlatformFeedbackNotificationConflict(RuntimeError):
    """The recipient's notification changed since it was loaded."""


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _serialize(item: PlatformFeedbackNotificationV2) -> dict[str, Any]:
    # The source entity ID and originating customer workspace are deliberately
    # not returned. Opening a feedback record remains a separately authorized
    # operation through the Feedback Centre API.
    return {
        "notification_id": str(item.notification_id),
        "source_domain": item.source_domain,
        "source_event_type": item.source_event_type,
        "severity": item.severity,
        "occurred_at": item.occurred_at,
        "title_text": item.title_text,
        "summary_text": item.summary_text,
        "recipient_state": item.recipient_state,
        "created_at": item.created_at,
        "updated_at": item.updated_at,
        "read_at": item.read_at,
        "archived_at": item.archived_at,
    }


def list_platform_feedback_notifications(
    db: Session,
    *,
    recipient_user_id: int,
    state: str = "ALL",
    limit: int = 8,
) -> dict[str, Any]:
    recipient_user_id = int(recipient_user_id)
    resolved_state = str(state or "ALL").upper()
    if resolved_state not in {"ALL", "UNREAD", "READ", "ARCHIVED"}:
        raise ValueError("PLATFORM_FEEDBACK_NOTIFICATION_STATE_INVALID")
    if isinstance(limit, bool) or not 1 <= int(limit) <= 25:
        raise ValueError("PLATFORM_FEEDBACK_NOTIFICATION_LIMIT_INVALID")

    base = db.query(PlatformFeedbackNotificationV2).filter(
        PlatformFeedbackNotificationV2.recipient_user_id == recipient_user_id
    )
    unread_count = base.filter(
        PlatformFeedbackNotificationV2.recipient_state == "UNREAD"
    ).count()
    query = base
    if resolved_state != "ALL":
        query = query.filter(
            PlatformFeedbackNotificationV2.recipient_state == resolved_state
        )
    rows = (
        query.order_by(
            PlatformFeedbackNotificationV2.created_at.desc(),
            PlatformFeedbackNotificationV2.notification_id.desc(),
        )
        .limit(int(limit))
        .all()
    )
    return {
        "items": [_serialize(item) for item in rows],
        "unread_count": int(unread_count),
        "limit": int(limit),
    }


def update_platform_feedback_notification_state(
    db: Session,
    *,
    recipient_user_id: int,
    notification_id: UUID,
    expected_updated_at: datetime,
    recipient_state: str,
) -> dict[str, Any]:
    recipient_user_id = int(recipient_user_id)
    target_state = str(recipient_state or "").upper()
    if target_state not in {"UNREAD", "READ", "ARCHIVED"}:
        raise ValueError("PLATFORM_FEEDBACK_NOTIFICATION_STATE_INVALID")
    if expected_updated_at.tzinfo is None or expected_updated_at.utcoffset() is None:
        raise ValueError("PLATFORM_FEEDBACK_NOTIFICATION_VERSION_MUST_BE_TIMEZONE_AWARE")

    try:
        item = (
            db.query(PlatformFeedbackNotificationV2)
            .filter(
                PlatformFeedbackNotificationV2.notification_id == notification_id,
                PlatformFeedbackNotificationV2.recipient_user_id == recipient_user_id,
            )
            .with_for_update()
            .one_or_none()
        )
        if item is None:
            raise PlatformFeedbackNotificationNotFound(
                "PLATFORM_FEEDBACK_NOTIFICATION_NOT_FOUND"
            )
        if _utc(item.updated_at) != _utc(expected_updated_at):
            raise PlatformFeedbackNotificationConflict(
                "Notification changed after it was loaded. Refresh and retry."
            )

        now = datetime.now(timezone.utc)
        item.recipient_state = target_state
        item.read_at = now if target_state == "READ" else (
            item.read_at if target_state == "ARCHIVED" else None
        )
        item.archived_at = now if target_state == "ARCHIVED" else None
        item.updated_at = now
        db.commit()
        db.refresh(item)
        return _serialize(item)
    except Exception:
        db.rollback()
        raise


__all__ = [
    "PlatformFeedbackNotificationConflict",
    "PlatformFeedbackNotificationNotFound",
    "list_platform_feedback_notifications",
    "update_platform_feedback_notification_state",
]
