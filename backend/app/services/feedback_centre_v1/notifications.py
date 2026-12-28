"""Feedback Centre adapter over the shared Notifications V2 inbox.

No Feedback Centre-specific notification table is used. Platform staff alerts
are ordinary Notifications V2 receipt/inbox records with PLATFORM audience scope.
"""
from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.services.notifications_v2.inbox.service import (
    NotificationConflict as PlatformFeedbackNotificationConflict,
    NotificationNotFound as PlatformFeedbackNotificationNotFound,
    list_platform_recipient_inbox,
    update_platform_recipient_inbox_state,
)


def list_platform_feedback_notifications(
    db: Session,
    *,
    recipient_user_id: int,
    limit: int = 8,
) -> dict:
    return list_platform_recipient_inbox(
        db, recipient_user_id=recipient_user_id, limit=limit
    )


def update_platform_feedback_notification_state(
    db: Session,
    *,
    recipient_user_id: int,
    notification_id: UUID,
    expected_updated_at: datetime,
    recipient_state: str,
) -> dict:
    return update_platform_recipient_inbox_state(
        db,
        recipient_user_id=recipient_user_id,
        notification_id=notification_id,
        expected_updated_at=expected_updated_at,
        recipient_state=recipient_state,
    )


__all__ = [
    "PlatformFeedbackNotificationConflict",
    "PlatformFeedbackNotificationNotFound",
    "list_platform_feedback_notifications",
    "update_platform_feedback_notification_state",
]
