"""Recipient-facing Notifications V2 inbox and policy API."""
from __future__ import annotations

from typing import Literal
import asyncio
import json
import logging
import time

import anyio
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from sqlalchemy.orm import Session
from starlette.responses import StreamingResponse

from app.api.authorization_v2_deps import (
    V2WorkspaceAuthorization,
    require_v2_capability_and_optional_mapped_entitlement,
    require_v2_workspace_access,
)
from app.core.db import SessionLocal, get_db
from app.core.rls_context import verified_workspace_rls_scope
from app.schemas.notifications_v2 import (
    NotificationInboxPageResponse,
    NotificationInboxStateResponse,
    NotificationInboxItemResponse,
    NotificationUpdatesResponse,
    NotificationInboxStateUpdate,
    NotificationPreferenceResponse,
    NotificationPreferenceUpdate,
    WorkspaceNotificationPolicyResponse,
    WorkspaceNotificationPolicyUpdate,
)
from app.services.authorization_v2.capabilities import (
    WORKSPACE_ADMIN_READ,
    WORKSPACE_SETTINGS_MANAGE,
)
from app.services.notifications_v2.inbox.service import (
    NotificationConflict,
    NotificationNotFound,
    get_recipient_preferences,
    get_recipient_inbox_item,
    list_recipient_notification_updates,
    encode_inbox_cursor,
    decode_inbox_cursor,
    get_workspace_notification_policy,
    list_recipient_inbox,
    update_recipient_inbox_state,
    update_recipient_preferences,
    update_workspace_notification_policy,
)


router = APIRouter(tags=["Notifications V2"])
logger = logging.getLogger(__name__)

# Bounded request lifetimes force a fresh Authorization V2 check on reconnect.
_SSE_POLL_SECONDS = 2.0
_SSE_MAX_IDLE_POLL_SECONDS = 5.0
_SSE_HEARTBEAT_SECONDS = 15.0
_SSE_MAX_CONNECTION_SECONDS = 55.0
_SSE_MAX_EVENTS_PER_POLL = 100


def _next_sse_poll_interval(current_interval: float, *, had_events: bool) -> float:
    """Back off idle inbox polling while quickly returning to normal on activity."""
    if had_events:
        return _SSE_POLL_SECONDS
    bounded_current = max(_SSE_POLL_SECONDS, float(current_interval))
    return min(bounded_current * 2.0, _SSE_MAX_IDLE_POLL_SECONDS)


def _fetch_notifications_updates_in_verified_scope(
    *,
    source_session: Session,
    workspace_id: int,
    recipient_user_id: int,
    cursor: str | None,
):
    """Fetch one bounded SSE batch under a short, synchronous verified RLS scope.

    This helper must remain synchronous and must never yield or await. Keeping
    the ContextVar context manager entirely inside this call ensures its token
    is reset in the same execution context in which it was created.
    """
    with verified_workspace_rls_scope(source_session, workspace_id=workspace_id):
        session = SessionLocal()
        try:
            return list_recipient_notification_updates(
                session,
                workspace_id=workspace_id,
                recipient_user_id=recipient_user_id,
                cursor=cursor,
                limit=_SSE_MAX_EVENTS_PER_POLL,
            )
        finally:
            session.close()


@router.get(
    "/workspaces/{workspace_id}/notifications/v2/inbox",
    response_model=NotificationInboxPageResponse,
)
def read_notifications_inbox(
    workspace_id: int,
    state: Literal["ALL", "UNREAD", "READ", "ARCHIVED"] = Query("ALL"),
    source_domain: str | None = Query(default=None, min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]{0,63}$"),
    severity: Literal["INFO", "LOW", "MEDIUM", "HIGH", "CRITICAL"] | None = Query(default=None),
    limit: int = Query(25, ge=1, le=100),
    cursor: str | None = Query(default=None, max_length=512),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_workspace_access),
):
    """Read only the authenticated member's in-app notification copies."""
    try:
        return list_recipient_inbox(
            db,
            workspace_id=workspace_id,
            recipient_user_id=access.user_id,
            state=state,
            source_domain=source_domain,
            severity=severity,
            limit=limit,
            cursor=cursor,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get(
    "/workspaces/{workspace_id}/notifications/v2/inbox/{notification_id}",
    response_model=NotificationInboxItemResponse,
)
def read_notification_inbox_item(
    workspace_id: int,
    notification_id: UUID,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_workspace_access),
):
    """Fetch event content only through the recipient-authorized inbox boundary."""
    try:
        return get_recipient_inbox_item(
            db,
            workspace_id=workspace_id,
            recipient_user_id=access.user_id,
            notification_id=notification_id,
        )
    except NotificationNotFound as exc:
        raise HTTPException(status_code=404, detail="Notification not found.") from exc


@router.get(
    "/workspaces/{workspace_id}/notifications/v2/updates",
    response_model=NotificationUpdatesResponse,
)
def read_notification_updates(
    workspace_id: int,
    cursor: str | None = Query(default=None, max_length=512),
    limit: int = Query(100, ge=1, le=100),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_workspace_access),
):
    """Poll the recipient's durable update cursor; returns IDs and timestamps only."""
    try:
        return list_recipient_notification_updates(
            db,
            workspace_id=workspace_id,
            recipient_user_id=access.user_id,
            cursor=cursor,
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _sse_frame(*, event: str, cursor: str | None = None, data: dict | None = None) -> str:
    lines: list[str] = []
    if cursor:
        lines.append(f"id: {cursor}")
    lines.append(f"event: {event}")
    if data is not None:
        lines.append("data: " + json.dumps(data, separators=(",", ":"), ensure_ascii=True))
    return "\n".join(lines) + "\n\n"


@router.get("/workspaces/{workspace_id}/notifications/v2/stream")
def stream_notifications(
    workspace_id: int,
    request: Request,
    cursor: str | None = Query(default=None, max_length=512),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID", max_length=512),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_workspace_access),
):
    """Authenticated workspace SSE; event data contains only ID and created_at.

    The request's verified RLS pair is copied into a bounded ContextVar scope.
    The request DB session is closed before streaming; each poll opens and closes
    a short-lived SessionLocal that inherits only that verified user/workspace.
    """
    resume_cursor = last_event_id if last_event_id else cursor
    if resume_cursor:
        try:
            decode_inbox_cursor(resume_cursor)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Notification stream cursor is invalid.") from exc

    # Capture no ContextVar token across an async-generator suspension. Each
    # repository poll enters and exits the verified scope synchronously inside
    # the worker call, so the ContextVar token is always reset in the same
    # execution context in which it was created.
    def fetch_updates(position: str | None):
        return _fetch_notifications_updates_in_verified_scope(
            source_session=db,
            workspace_id=workspace_id,
            recipient_user_id=access.user_id,
            cursor=position,
        )

    async def event_generator():
        started_at = time.monotonic()
        last_heartbeat = started_at
        current_cursor = resume_cursor
        current_poll_interval = _SSE_POLL_SECONDS

        # Release the dependency's connection before entering the long-lived
        # response. The Session info retains the verified request scope until
        # dependency cleanup; each short-lived poll receives only that pair.
        db.close()

        try:
            if current_cursor is None:
                bootstrap = await anyio.to_thread.run_sync(fetch_updates, None)
                current_cursor = bootstrap["cursor"]
            yield "retry: 3000\n" + _sse_frame(event="ready", cursor=current_cursor, data={})

            while (time.monotonic() - started_at) < _SSE_MAX_CONNECTION_SECONDS:
                if await request.is_disconnected():
                    break

                batch = await anyio.to_thread.run_sync(fetch_updates, current_cursor)
                had_events = bool(batch["events"])
                for event_item in batch["events"]:
                    event_cursor = encode_inbox_cursor(
                        created_at=event_item["created_at"],
                        notification_id=UUID(event_item["notification_id"]),
                    )
                    # The SSE body carries no title, summary, entity ID,
                    # event context, email, recipient or provider details.
                    yield _sse_frame(
                        event="notification",
                        cursor=event_cursor,
                        data={
                            "notification_id": event_item["notification_id"],
                            "created_at": event_item["created_at"].isoformat(),
                        },
                    )
                    current_cursor = event_cursor
                if batch["has_more"]:
                    current_poll_interval = _SSE_POLL_SECONDS
                    continue

                now = time.monotonic()
                if now - last_heartbeat >= _SSE_HEARTBEAT_SECONDS:
                    yield ": heartbeat\n\n"
                    last_heartbeat = now
                current_poll_interval = _next_sse_poll_interval(
                    current_poll_interval,
                    had_events=had_events,
                )
                await asyncio.sleep(current_poll_interval)
        except asyncio.CancelledError:
            raise
        except Exception:
            # Do not expose database/authentication exception details over SSE.
            logger.warning("Notifications SSE stream ended after an internal polling error (workspace_id=%s).", workspace_id)
            return

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            "Vary": "Cookie",
        },
    )


@router.patch(
    "/workspaces/{workspace_id}/notifications/v2/inbox/{notification_id}",
    response_model=NotificationInboxStateResponse,
)
def patch_notifications_inbox_item(
    workspace_id: int,
    notification_id: UUID,
    payload: NotificationInboxStateUpdate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_workspace_access),
):
    """Change only the authenticated recipient's copy state; never source state."""
    try:
        return update_recipient_inbox_state(
            db,
            workspace_id=workspace_id,
            recipient_user_id=access.user_id,
            notification_id=notification_id,
            expected_updated_at=payload.expected_updated_at,
            recipient_state=payload.recipient_state,
        )
    except NotificationNotFound as exc:
        raise HTTPException(status_code=404, detail="Notification not found.") from exc
    except NotificationConflict as exc:
        raise HTTPException(status_code=409, detail={"code": "notification_state_conflict", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get(
    "/workspaces/{workspace_id}/notifications/v2/preferences",
    response_model=NotificationPreferenceResponse,
)
def read_notifications_preferences(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_workspace_access),
):
    """Read the signed-in member's own preferences in the active workspace."""
    return get_recipient_preferences(db, workspace_id=workspace_id, user_id=access.user_id)


@router.patch(
    "/workspaces/{workspace_id}/notifications/v2/preferences",
    response_model=NotificationPreferenceResponse,
)
def patch_notifications_preferences(
    workspace_id: int,
    payload: NotificationPreferenceUpdate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(require_v2_workspace_access),
):
    """Restrict personal channels; a member cannot broaden workspace policy."""
    updates = {
        field: getattr(payload, field)
        for field in ("in_app_enabled", "email_enabled")
        if field in payload.model_fields_set
    }
    try:
        return update_recipient_preferences(
            db,
            workspace_id=workspace_id,
            user_id=access.user_id,
            expected_version=payload.expected_version,
            updates=updates,
        )
    except NotificationConflict as exc:
        raise HTTPException(status_code=409, detail={"code": "notification_preferences_conflict", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get(
    "/workspaces/{workspace_id}/settings/v2/notifications",
    response_model=WorkspaceNotificationPolicyResponse,
)
def read_workspace_notifications_policy(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            WORKSPACE_ADMIN_READ,
            "feature.administration.page.settings.access",
            "subdomain",
            "administration:settings",
        )
    ),
):
    """Read workspace-wide notification ceilings for authorized administrators."""
    return get_workspace_notification_policy(db, workspace_id=workspace_id)


@router.patch(
    "/workspaces/{workspace_id}/settings/v2/notifications",
    response_model=WorkspaceNotificationPolicyResponse,
)
def patch_workspace_notifications_policy(
    workspace_id: int,
    payload: WorkspaceNotificationPolicyUpdate,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(
        require_v2_capability_and_optional_mapped_entitlement(
            WORKSPACE_SETTINGS_MANAGE,
            "feature.administration.page.settings.access",
            "subdomain",
            "administration:settings",
        )
    ),
):
    """Update the channel ceiling with optimistic concurrency and atomic audit."""
    updates = {
        field: getattr(payload, field)
        for field in ("notifications_enabled", "in_app_enabled", "email_enabled")
        if field in payload.model_fields_set
    }
    try:
        return update_workspace_notification_policy(
            db,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
            expected_version=payload.expected_version,
            updates=updates,
            change_reason=payload.change_reason,
        )
    except NotificationConflict as exc:
        raise HTTPException(status_code=409, detail={"code": "notification_policy_conflict", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


__all__ = ["router"]
