"""Scope-aware Notifications V2 recipient inbox and policy services.

Workspace reads remain filtered by the verified workspace/user pair. Platform
reads use the independently authorized TTL staff user and platform RLS scope.
Database RLS remains mandatory defense in depth; service filters do not replace
route authorization or active membership/grant verification.
"""
from __future__ import annotations

import base64
import binascii
import json
import re
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import and_, asc, desc, func, or_, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.notifications_delivery_v2 import NotificationInboxItemV2
from app.models.notifications_v2 import (
    NotificationEventReceiptV2,
    UserNotificationPreferenceV2,
    WorkspaceNotificationPolicyV2,
)
from app.services.audit_service import log_audit_event


_CURSOR_RE = re.compile(r"^[A-Za-z0-9_-]{1,512}$")
_SOURCE_DOMAIN_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


class NotificationNotFound(LookupError):
    """The recipient-owned notification was not found in the verified scope."""


class NotificationConflict(RuntimeError):
    """An optimistic concurrency version no longer matches persisted state."""


def _utc(value: datetime) -> datetime:
    """Return a timezone-aware UTC datetime without changing the represented instant."""
    if value.tzinfo is None or value.utcoffset() is None:
        # Legacy driver/test values without tzinfo are interpreted as UTC;
        # Notifications V2 timestamp columns are PostgreSQL timestamptz.
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _utc_or_none(value: datetime | None) -> datetime | None:
    return _utc(value) if value is not None else None


def _iso(value: datetime | None) -> str | None:
    return _utc_or_none(value).isoformat() if value is not None else None


def encode_inbox_cursor(*, created_at: datetime, notification_id: UUID) -> str:
    """Encode a non-authoritative pagination position, not an access token."""
    payload = json.dumps(
        {"created_at": _utc(created_at).isoformat(), "notification_id": str(notification_id)},
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def decode_inbox_cursor(cursor: str | None) -> tuple[datetime, UUID] | None:
    if cursor is None or cursor == "":
        return None
    if not isinstance(cursor, str) or not _CURSOR_RE.fullmatch(cursor):
        raise ValueError("Inbox cursor is invalid.")
    try:
        raw = base64.b64decode(cursor + ("=" * (-len(cursor) % 4)), altchars=b"-_", validate=True)
        value = json.loads(raw.decode("utf-8"))
        created_at = datetime.fromisoformat(value["created_at"])
        notification_id = UUID(str(value["notification_id"]))
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise ValueError("Inbox cursor is invalid.") from exc
    if created_at.tzinfo is None or created_at.utcoffset() is None:
        raise ValueError("Inbox cursor timestamp must include a timezone offset.")
    return _utc(created_at), notification_id


def _inbox_item(item: NotificationInboxItemV2, receipt: NotificationEventReceiptV2) -> dict[str, Any]:
    # Do not return source entity IDs, raw event context, correlation values,
    # recipient email addresses, or delivery-provider internals. Opening a
    # source object must be separately authorized by its owning domain.
    return {
        "notification_id": str(item.notification_id),
        "source_domain": receipt.source_domain,
        "source_event_type": receipt.source_event_type,
        "source_entity_type": receipt.source_entity_type,
        "severity": receipt.severity,
        "occurred_at": _utc(receipt.occurred_at),
        "title_text": item.title_text,
        "summary_text": item.summary_text,
        "recipient_state": item.recipient_state,
        "created_at": _utc(item.created_at),
        "updated_at": _utc(item.updated_at),
        "read_at": _utc_or_none(item.read_at),
        "archived_at": _utc_or_none(item.archived_at),
    }


def list_recipient_inbox(
    db: Session,
    *,
    workspace_id: int,
    recipient_user_id: int,
    state: str = "ALL",
    source_domain: str | None = None,
    severity: str | None = None,
    limit: int = 25,
    cursor: str | None = None,
) -> dict[str, Any]:
    workspace_id = int(workspace_id)
    recipient_user_id = int(recipient_user_id)
    resolved_state = str(state or "ALL").upper()
    if resolved_state not in {"ALL", "UNREAD", "READ", "ARCHIVED"}:
        raise ValueError("Inbox state filter is invalid.")
    if isinstance(limit, bool) or not 1 <= int(limit) <= 100:
        raise ValueError("Inbox limit must be between 1 and 100.")
    if source_domain is not None:
        source_domain = str(source_domain).strip().lower()
        if not _SOURCE_DOMAIN_RE.fullmatch(source_domain):
            raise ValueError("Source domain filter is invalid.")
    if severity is not None and str(severity).upper() not in {"INFO", "LOW", "MEDIUM", "HIGH", "CRITICAL"}:
        raise ValueError("Severity filter is invalid.")
    position = decode_inbox_cursor(cursor)

    query = (
        db.query(NotificationInboxItemV2, NotificationEventReceiptV2)
        .join(
            NotificationEventReceiptV2,
            and_(
                NotificationEventReceiptV2.workspace_id == NotificationInboxItemV2.workspace_id,
                NotificationEventReceiptV2.receipt_id == NotificationInboxItemV2.receipt_id,
            ),
        )
        .filter(
            NotificationInboxItemV2.scope_kind == "WORKSPACE",
            NotificationInboxItemV2.workspace_id == workspace_id,
            NotificationInboxItemV2.recipient_user_id == recipient_user_id,
            NotificationInboxItemV2.in_app_visible.is_(True),
        )
    )
    if resolved_state != "ALL":
        query = query.filter(NotificationInboxItemV2.recipient_state == resolved_state)
    if source_domain is not None:
        query = query.filter(NotificationEventReceiptV2.source_domain == source_domain)
    if severity is not None:
        query = query.filter(NotificationEventReceiptV2.severity == str(severity).upper())
    if position is not None:
        cursor_created_at, cursor_notification_id = position
        query = query.filter(
            or_(
                NotificationInboxItemV2.created_at < cursor_created_at,
                and_(
                    NotificationInboxItemV2.created_at == cursor_created_at,
                    NotificationInboxItemV2.notification_id < cursor_notification_id,
                ),
            )
        )

    rows = (
        query.order_by(
            desc(NotificationInboxItemV2.created_at),
            desc(NotificationInboxItemV2.notification_id),
        )
        .limit(int(limit) + 1)
        .all()
    )
    has_more = len(rows) > int(limit)
    page_rows = rows[: int(limit)]
    items = [_inbox_item(item, receipt) for item, receipt in page_rows]
    next_cursor = None
    if has_more and page_rows:
        last_item = page_rows[-1][0]
        next_cursor = encode_inbox_cursor(
            created_at=last_item.created_at,
            notification_id=last_item.notification_id,
        )

    unread_count = (
        db.query(func.count(NotificationInboxItemV2.notification_id))
        .filter(
            NotificationInboxItemV2.scope_kind == "WORKSPACE",
            NotificationInboxItemV2.workspace_id == workspace_id,
            NotificationInboxItemV2.recipient_user_id == recipient_user_id,
            NotificationInboxItemV2.in_app_visible.is_(True),
            NotificationInboxItemV2.recipient_state == "UNREAD",
        )
        .scalar()
    )
    return {
        "workspace_id": workspace_id,
        "items": items,
        "unread_count": int(unread_count or 0),
        "limit": int(limit),
        "next_cursor": next_cursor,
    }



def get_recipient_inbox_item(
    db: Session,
    *,
    workspace_id: int,
    recipient_user_id: int,
    notification_id: UUID,
) -> dict[str, Any]:
    """Return one item only when it belongs to this verified recipient scope."""
    row = (
        db.query(NotificationInboxItemV2, NotificationEventReceiptV2)
        .join(
            NotificationEventReceiptV2,
            and_(
                NotificationEventReceiptV2.workspace_id == NotificationInboxItemV2.workspace_id,
                NotificationEventReceiptV2.receipt_id == NotificationInboxItemV2.receipt_id,
            ),
        )
        .filter(
            NotificationInboxItemV2.scope_kind == "WORKSPACE",
            NotificationInboxItemV2.workspace_id == int(workspace_id),
            NotificationInboxItemV2.recipient_user_id == int(recipient_user_id),
            NotificationInboxItemV2.notification_id == notification_id,
            NotificationInboxItemV2.in_app_visible.is_(True),
        )
        .one_or_none()
    )
    if row is None:
        raise NotificationNotFound("Notification not found.")
    item, receipt = row
    return _inbox_item(item, receipt)


def list_recipient_notification_updates(
    db: Session,
    *,
    workspace_id: int,
    recipient_user_id: int,
    cursor: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    """Return identifier/timestamp-only notification updates for one recipient.

    A missing cursor bootstraps at the current newest visible inbox position and
    returns no historical events. Subsequent calls use an ascending durable
    (created_at, notification_id) position. The existing descending inbox
    pagination cursor is position-compatible, but this feed advances forward.
    """
    workspace_id = int(workspace_id)
    recipient_user_id = int(recipient_user_id)
    if isinstance(limit, bool) or not 1 <= int(limit) <= 100:
        raise ValueError("Notification update limit must be between 1 and 100.")
    position = decode_inbox_cursor(cursor)

    base_filters = (
        NotificationInboxItemV2.scope_kind == "WORKSPACE",
        NotificationInboxItemV2.workspace_id == workspace_id,
        NotificationInboxItemV2.recipient_user_id == recipient_user_id,
        NotificationInboxItemV2.in_app_visible.is_(True),
    )

    unread_count = (
        db.query(func.count(NotificationInboxItemV2.notification_id))
        .filter(
            *base_filters,
            NotificationInboxItemV2.recipient_state == "UNREAD",
        )
        .scalar()
    )

    if position is None:
        latest = (
            db.query(NotificationInboxItemV2)
            .filter(*base_filters)
            .order_by(
                desc(NotificationInboxItemV2.created_at),
                desc(NotificationInboxItemV2.notification_id),
            )
            .first()
        )
        if latest is None:
            # An empty inbox still receives a server-side starting watermark.
            # UUID(0) ensures any row at the same timestamp sorts after it.
            baseline_time = db.query(func.now()).scalar()
            if not isinstance(baseline_time, datetime):
                raise RuntimeError("Database clock did not return a timestamp for the notification cursor watermark.")
            baseline_time = _utc(baseline_time)
            baseline_id = UUID(int=0)
        else:
            baseline_time = latest.created_at
            baseline_id = latest.notification_id
        return {
            "workspace_id": workspace_id,
            "events": [],
            "unread_count": int(unread_count or 0),
            "cursor": encode_inbox_cursor(
                created_at=baseline_time,
                notification_id=baseline_id,
            ),
            "has_more": False,
        }

    cursor_created_at, cursor_notification_id = position
    rows = (
        db.query(NotificationInboxItemV2)
        .filter(
            *base_filters,
            or_(
                NotificationInboxItemV2.created_at > cursor_created_at,
                and_(
                    NotificationInboxItemV2.created_at == cursor_created_at,
                    NotificationInboxItemV2.notification_id > cursor_notification_id,
                ),
            ),
        )
        .order_by(
            asc(NotificationInboxItemV2.created_at),
            asc(NotificationInboxItemV2.notification_id),
        )
        .limit(int(limit) + 1)
        .all()
    )
    has_more = len(rows) > int(limit)
    page_rows = rows[: int(limit)]
    events = [
        {
            "notification_id": str(item.notification_id),
            "created_at": _utc(item.created_at),
        }
        for item in page_rows
    ]
    next_cursor = cursor
    if page_rows:
        last_item = page_rows[-1]
        next_cursor = encode_inbox_cursor(
            created_at=last_item.created_at,
            notification_id=last_item.notification_id,
        )
    return {
        "workspace_id": workspace_id,
        "events": events,
        "unread_count": int(unread_count or 0),
        "cursor": next_cursor,
        "has_more": has_more,
    }

def update_recipient_inbox_state(
    db: Session,
    *,
    workspace_id: int,
    recipient_user_id: int,
    notification_id: UUID,
    expected_updated_at: datetime,
    recipient_state: str,
) -> dict[str, Any]:
    target_state = str(recipient_state or "").upper()
    if target_state not in {"UNREAD", "READ", "ARCHIVED"}:
        raise ValueError("Recipient inbox state is invalid.")
    if expected_updated_at.tzinfo is None or expected_updated_at.utcoffset() is None:
        raise ValueError("expected_updated_at must include a timezone offset.")

    try:
        item = (
            db.query(NotificationInboxItemV2)
            .filter(
                NotificationInboxItemV2.scope_kind == "WORKSPACE",
                NotificationInboxItemV2.workspace_id == int(workspace_id),
                NotificationInboxItemV2.recipient_user_id == int(recipient_user_id),
                NotificationInboxItemV2.notification_id == notification_id,
                NotificationInboxItemV2.in_app_visible.is_(True),
            )
            .with_for_update()
            .one_or_none()
        )
        if item is None:
            raise NotificationNotFound("Notification not found.")
        if _utc(item.updated_at) != _utc(expected_updated_at):
            raise NotificationConflict("Notification changed after it was loaded. Refresh and retry.")

        if item.recipient_state != target_state:
            now = datetime.now(timezone.utc)
            if target_state == "READ":
                item.read_at = item.read_at or now
                item.archived_at = None
            elif target_state == "UNREAD":
                item.read_at = None
                item.archived_at = None
            else:  # ARCHIVED is a recipient-copy action only.
                item.archived_at = item.archived_at or now
            item.recipient_state = target_state
            item.updated_at = now
            db.commit()
            db.refresh(item)
        return {
            "workspace_id": int(workspace_id),
            "notification_id": str(item.notification_id),
            "recipient_state": item.recipient_state,
            "created_at": _utc(item.created_at),
            "updated_at": _utc(item.updated_at),
            "read_at": _utc_or_none(item.read_at),
            "archived_at": _utc_or_none(item.archived_at),
        }
    except Exception:
        db.rollback()
        raise


def get_recipient_preferences(
    db: Session, *, workspace_id: int, user_id: int,
) -> dict[str, Any]:
    row = (
        db.query(UserNotificationPreferenceV2)
        .filter(
            UserNotificationPreferenceV2.workspace_id == int(workspace_id),
            UserNotificationPreferenceV2.user_id == int(user_id),
        )
        .one_or_none()
    )
    return {
        "workspace_id": int(workspace_id),
        "user_id": int(user_id),
        "in_app_enabled": bool(row.in_app_enabled) if row is not None else True,
        "email_enabled": bool(row.email_enabled) if row is not None else False,
        "preference_version": int(row.preference_version) if row is not None else 0,
        "updated_at": _utc_or_none(row.updated_at) if row is not None else None,
    }


def update_recipient_preferences(
    db: Session,
    *,
    workspace_id: int,
    user_id: int,
    expected_version: int,
    updates: dict[str, bool],
) -> dict[str, Any]:
    allowed = {"in_app_enabled", "email_enabled"}
    if not updates or set(updates) - allowed or any(type(value) is not bool for value in updates.values()):
        raise ValueError("Notification preference update is invalid.")
    workspace_id = int(workspace_id)
    user_id = int(user_id)
    try:
        row = (
            db.query(UserNotificationPreferenceV2)
            .filter(
                UserNotificationPreferenceV2.workspace_id == workspace_id,
                UserNotificationPreferenceV2.user_id == user_id,
            )
            .with_for_update()
            .one_or_none()
        )
        if row is None:
            if int(expected_version) != 0:
                raise NotificationConflict("Notification preferences changed. Refresh and retry.")
            defaults = {"in_app_enabled": True, "email_enabled": False}
            next_values = {**defaults, **updates}
            if next_values == defaults:
                return {
                    "workspace_id": workspace_id,
                    "user_id": user_id,
                    **defaults,
                    "preference_version": 0,
                    "updated_at": None,
                }
            row = UserNotificationPreferenceV2(
                workspace_id=workspace_id,
                user_id=user_id,
                in_app_enabled=next_values["in_app_enabled"],
                email_enabled=next_values["email_enabled"],
                preference_version=1,
            )
            db.add(row)
            try:
                db.flush()
            except IntegrityError as exc:
                db.rollback()
                raise NotificationConflict("Notification preferences changed concurrently. Refresh and retry.") from exc
        else:
            if int(row.preference_version) != int(expected_version):
                raise NotificationConflict("Notification preferences changed. Refresh and retry.")
            changed = {field: value for field, value in updates.items() if getattr(row, field) is not value}
            if not changed:
                return {
                    "workspace_id": workspace_id,
                    "user_id": user_id,
                    "in_app_enabled": bool(row.in_app_enabled),
                    "email_enabled": bool(row.email_enabled),
                    "preference_version": int(row.preference_version),
                    "updated_at": _utc_or_none(row.updated_at),
                }
            for field, value in changed.items():
                setattr(row, field, value)
            row.preference_version = int(row.preference_version) + 1
            row.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(row)
        return {
            "workspace_id": workspace_id,
            "user_id": user_id,
            "in_app_enabled": bool(row.in_app_enabled),
            "email_enabled": bool(row.email_enabled),
            "preference_version": int(row.preference_version),
            "updated_at": _utc_or_none(row.updated_at),
        }
    except Exception:
        db.rollback()
        raise


def _workspace_email_delivery_available(db: Session) -> bool:
    """Read the fail-closed platform switch for workspace-generated email."""
    enabled = db.execute(
        text("SELECT public.ttl_notifications_workspace_email_available_v2()")
    ).scalar()
    return bool(enabled)


def get_workspace_notification_policy(
    db: Session, *, workspace_id: int,
) -> dict[str, Any]:
    row = (
        db.query(WorkspaceNotificationPolicyV2)
        .filter(WorkspaceNotificationPolicyV2.workspace_id == int(workspace_id))
        .one_or_none()
    )
    email_delivery_available = _workspace_email_delivery_available(db)
    return {
        "workspace_id": int(workspace_id),
        "notifications_enabled": bool(row.notifications_enabled) if row is not None else True,
        "in_app_enabled": bool(row.in_app_enabled) if row is not None else True,
        "email_enabled": (bool(row.email_enabled) if row is not None else False) and email_delivery_available,
        "email_delivery_available": email_delivery_available,
        "policy_version": int(row.policy_version) if row is not None else 0,
        "updated_at": _utc_or_none(row.updated_at) if row is not None else None,
    }


def update_workspace_notification_policy(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    expected_version: int,
    updates: dict[str, bool],
    change_reason: str,
) -> dict[str, Any]:
    allowed = {"notifications_enabled", "in_app_enabled", "email_enabled"}
    if not updates or set(updates) - allowed or any(type(value) is not bool for value in updates.values()):
        raise ValueError("Workspace notification policy update is invalid.")
    reason = str(change_reason or "").strip()
    if len(reason) < 5 or len(reason) > 500:
        raise ValueError("A substantive notification policy change reason is required.")
    workspace_id = int(workspace_id)
    actor_user_id = int(actor_user_id)
    email_delivery_available = _workspace_email_delivery_available(db)
    if updates.get("email_enabled") is True and not email_delivery_available:
        raise NotificationConflict("Workspace email notifications are currently disabled platform-wide.")

    try:
        row = (
            db.query(WorkspaceNotificationPolicyV2)
            .filter(WorkspaceNotificationPolicyV2.workspace_id == workspace_id)
            .with_for_update()
            .one_or_none()
        )
        if row is None:
            if int(expected_version) != 0:
                raise NotificationConflict("Workspace notification policy changed. Refresh and retry.")
            old_state = {
                "notifications_enabled": True,
                "in_app_enabled": True,
                "email_enabled": False,
            }
            new_state = {**old_state, **updates}
            if new_state == old_state:
                return {
                    "workspace_id": workspace_id,
                    **old_state,
                    "email_delivery_available": email_delivery_available,
                    "policy_version": 0,
                    "updated_at": None,
                }
            row = WorkspaceNotificationPolicyV2(
                workspace_id=workspace_id,
                notifications_enabled=new_state["notifications_enabled"],
                in_app_enabled=new_state["in_app_enabled"],
                email_enabled=new_state["email_enabled"],
                policy_version=1,
                created_by_user_id=actor_user_id,
                updated_by_user_id=actor_user_id,
            )
            db.add(row)
            try:
                db.flush()
            except IntegrityError as exc:
                db.rollback()
                raise NotificationConflict("Workspace notification policy changed concurrently. Refresh and retry.") from exc
        else:
            if int(row.policy_version) != int(expected_version):
                raise NotificationConflict("Workspace notification policy changed. Refresh and retry.")
            old_state = {
                "notifications_enabled": bool(row.notifications_enabled),
                "in_app_enabled": bool(row.in_app_enabled),
                "email_enabled": bool(row.email_enabled),
            }
            new_state = {**old_state, **updates}
            changed_fields_existing = [field for field in updates if old_state.get(field) != new_state.get(field)]
            if not changed_fields_existing:
                return {
                    "workspace_id": workspace_id,
                    "notifications_enabled": old_state["notifications_enabled"],
                    "in_app_enabled": old_state["in_app_enabled"],
                    "email_enabled": old_state["email_enabled"] and email_delivery_available,
                    "email_delivery_available": email_delivery_available,
                    "policy_version": int(row.policy_version),
                    "updated_at": _utc_or_none(row.updated_at),
                }
            for field in changed_fields_existing:
                setattr(row, field, new_state[field])
            row.policy_version = int(row.policy_version) + 1
            row.updated_by_user_id = actor_user_id
            row.updated_at = datetime.now(timezone.utc)

        changed_fields = sorted(field for field in updates if old_state.get(field) != new_state.get(field))
        log_audit_event(
            db,
            event_type="workspace.settings.notifications.updated",
            entity_type="workspace",
            entity_id=str(workspace_id),
            actor_id=str(actor_user_id),
            workspace_id=str(workspace_id),
            old_state=old_state,
            new_state=new_state,
            metadata={
                "configuration_group": "notifications",
                "change_reason": reason,
                "changed_fields": changed_fields,
                "policy_version": int(row.policy_version),
            },
            commit=False,
        )
        db.commit()
        db.refresh(row)
        return {
            "workspace_id": workspace_id,
            "notifications_enabled": bool(row.notifications_enabled),
            "in_app_enabled": bool(row.in_app_enabled),
            "email_enabled": bool(row.email_enabled) and email_delivery_available,
            "email_delivery_available": email_delivery_available,
            "policy_version": int(row.policy_version),
            "updated_at": _utc_or_none(row.updated_at),
        }
    except Exception:
        db.rollback()
        raise


def list_platform_recipient_inbox(
    db: Session,
    *,
    recipient_user_id: int,
    limit: int = 8,
) -> dict[str, Any]:
    """List the authenticated staff member's platform-scope inbox copies.

    Platform rows live in the same Notifications V2 inbox and immutable receipt
    tables as workspace rows, but never inherit a customer workspace identity.
    Authorization and platform RLS context must already be established by the
    calling route.
    """
    recipient_user_id = int(recipient_user_id)
    if isinstance(limit, bool) or not 1 <= int(limit) <= 25:
        raise ValueError("Platform inbox limit must be between 1 and 25.")

    base = (
        db.query(NotificationInboxItemV2, NotificationEventReceiptV2)
        .join(
            NotificationEventReceiptV2,
            and_(
                NotificationEventReceiptV2.receipt_id == NotificationInboxItemV2.receipt_id,
                NotificationEventReceiptV2.scope_kind == "PLATFORM",
                NotificationEventReceiptV2.workspace_id.is_(None),
            ),
        )
        .filter(
            NotificationInboxItemV2.scope_kind == "PLATFORM",
            NotificationInboxItemV2.workspace_id.is_(None),
            NotificationInboxItemV2.template_key == "platform_notice_v1",
            NotificationInboxItemV2.recipient_user_id == recipient_user_id,
            NotificationInboxItemV2.in_app_visible.is_(True),
        )
    )
    unread_count = base.filter(
        NotificationInboxItemV2.recipient_state == "UNREAD"
    ).count()
    rows = (
        base.order_by(
            desc(NotificationInboxItemV2.created_at),
            desc(NotificationInboxItemV2.notification_id),
        )
        .limit(int(limit))
        .all()
    )
    return {
        "items": [_inbox_item(item, receipt) for item, receipt in rows],
        "unread_count": int(unread_count or 0),
        "limit": int(limit),
    }


def update_platform_recipient_inbox_state(
    db: Session,
    *,
    recipient_user_id: int,
    notification_id: UUID,
    expected_updated_at: datetime,
    recipient_state: str,
) -> dict[str, Any]:
    """Update only a recipient's platform-scope copy using optimistic locking."""
    recipient_user_id = int(recipient_user_id)
    target_state = str(recipient_state or "").upper()
    if target_state not in {"UNREAD", "READ", "ARCHIVED"}:
        raise ValueError("Platform inbox state is invalid.")
    if expected_updated_at.tzinfo is None or expected_updated_at.utcoffset() is None:
        raise ValueError("Platform inbox version must include a timezone offset.")

    try:
        row = (
            db.query(NotificationInboxItemV2, NotificationEventReceiptV2)
            .join(
                NotificationEventReceiptV2,
                and_(
                    NotificationEventReceiptV2.receipt_id == NotificationInboxItemV2.receipt_id,
                    NotificationEventReceiptV2.scope_kind == "PLATFORM",
                    NotificationEventReceiptV2.workspace_id.is_(None),
                ),
            )
            .filter(
                NotificationInboxItemV2.notification_id == notification_id,
                NotificationInboxItemV2.scope_kind == "PLATFORM",
                NotificationInboxItemV2.workspace_id.is_(None),
                NotificationInboxItemV2.recipient_user_id == recipient_user_id,
                NotificationInboxItemV2.in_app_visible.is_(True),
            )
            .with_for_update(of=NotificationInboxItemV2)
            .one_or_none()
        )
        if row is None:
            raise NotificationNotFound("Notification not found.")
        item, receipt = row
        if _utc(item.updated_at) != _utc(expected_updated_at):
            raise NotificationConflict("Notification changed after it was loaded. Refresh and retry.")

        now = datetime.now(timezone.utc)
        item.recipient_state = target_state
        item.read_at = now if target_state == "READ" else (
            item.read_at if target_state == "ARCHIVED" else None
        )
        item.archived_at = now if target_state == "ARCHIVED" else None
        item.updated_at = now
        db.commit()
        db.refresh(item)
        return _inbox_item(item, receipt)
    except Exception:
        db.rollback()
        raise
