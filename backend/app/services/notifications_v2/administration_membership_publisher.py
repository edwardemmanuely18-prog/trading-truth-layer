"""Authoritative Administration V2 membership/role notification adapters.

The SQL publisher functions validate committed source rows, resolve the notification
recipients from canonical membership/access records, and append a sealed immutable
source-event/recipient snapshot. This module accepts source identifiers only; it
never selects recipients or forwards decision reasons into notification payloads.

Each route invokes the *_after_commit adapter only after its authoritative source
transaction has committed. A failed notification append therefore cannot undo the
membership, access-profile, or elevated-permission transition.
"""
from __future__ import annotations

import logging
from typing import Any, Callable

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.rls_context import set_rls_context

logger = logging.getLogger(__name__)

_APPEND_INVITATION_SQL = text(
    "SELECT public.ttl_notifications_administration_append_invitation_accepted_v2(:invite_id)"
)
_APPEND_MEMBERSHIP_LIFECYCLE_SQL = text(
    "SELECT public.ttl_notifications_administration_append_membership_lifecycle_v2(:audit_event_id)"
)
_APPEND_ACCESS_PROFILE_SQL = text(
    "SELECT public.ttl_notifications_administration_append_access_profile_assigned(:audit_event_id)"
)
_APPEND_ELEVATED_DECISION_SQL = text(
    "SELECT public.ttl_notifications_administration_append_elevated_permission_dec(:audit_event_id)"
)


def _positive_id(value: Any, *, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name}_INVALID")
    return value


def _append_best_effort(
    db: Session,
    *,
    statement: Any,
    parameters: dict[str, Any],
    source_kind: str,
    source_id: str,
) -> bool:
    """Append in an isolated savepoint after the source transaction has committed.

    PostgreSQL-only source-outbox integration is skipped on other dialects. Errors
    are logged with stable source identifiers only; decision reasons, member data,
    and notification envelopes are never written to logs.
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
                raise RuntimeError("ADMINISTRATION_NOTIFICATION_APPEND_RETURNED_NO_EVENT_ID")
        # The canonical source mutation/audit has already committed. This commit
        # persists only the outbox event and its immutable recipient snapshot.
        db.commit()
        return True
    except Exception:
        try:
            db.rollback()
        except Exception:
            logger.exception(
                "Administration notification rollback failed; source_kind=%s source_id=%s",
                source_kind,
                source_id,
            )
        logger.exception(
            "Administration notification append failed; source_kind=%s source_id=%s; source record remains committed and eligible for reconciliation",
            source_kind,
            source_id,
        )
        return False


def publish_workspace_invitation_accepted_best_effort(
    db: Session,
    *,
    invite_id: int,
) -> bool:
    invite_id = _positive_id(invite_id, name="WORKSPACE_INVITE_ID")
    return _append_best_effort(
        db,
        statement=_APPEND_INVITATION_SQL,
        parameters={"invite_id": invite_id},
        source_kind="workspace_invitation_accepted",
        source_id=str(invite_id),
    )


def publish_workspace_member_lifecycle_changed_best_effort(
    db: Session,
    *,
    audit_event_id: int,
) -> bool:
    audit_event_id = _positive_id(audit_event_id, name="WORKSPACE_MEMBERSHIP_AUDIT_EVENT_ID")
    return _append_best_effort(
        db,
        statement=_APPEND_MEMBERSHIP_LIFECYCLE_SQL,
        parameters={"audit_event_id": audit_event_id},
        source_kind="workspace_member_lifecycle_changed",
        source_id=str(audit_event_id),
    )


def publish_workspace_access_profile_assigned_best_effort(
    db: Session,
    *,
    audit_event_id: int,
) -> bool:
    audit_event_id = _positive_id(audit_event_id, name="WORKSPACE_ACCESS_PROFILE_AUDIT_EVENT_ID")
    return _append_best_effort(
        db,
        statement=_APPEND_ACCESS_PROFILE_SQL,
        parameters={"audit_event_id": audit_event_id},
        source_kind="workspace_access_profile_assigned",
        source_id=str(audit_event_id),
    )


def publish_elevated_permission_decision_best_effort(
    db: Session,
    *,
    audit_event_id: int,
) -> bool:
    audit_event_id = _positive_id(audit_event_id, name="ELEVATED_PERMISSION_AUDIT_EVENT_ID")
    return _append_best_effort(
        db,
        statement=_APPEND_ELEVATED_DECISION_SQL,
        parameters={"audit_event_id": audit_event_id},
        source_kind="elevated_permission_decision_recorded",
        source_id=str(audit_event_id),
    )


def _restore_scope_and_publish(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    source_kind: str,
    source_id: str,
    publisher: Callable[[], bool],
) -> bool:
    """Restore the authenticated actor/workspace RLS context after source commit."""
    try:
        workspace_id = _positive_id(workspace_id, name="WORKSPACE_ID")
        actor_user_id = _positive_id(actor_user_id, name="ACTOR_USER_ID")
        set_rls_context(db, user_id=actor_user_id, workspace_id=workspace_id)
        return publisher()
    except Exception:
        try:
            db.rollback()
        except Exception:
            logger.exception(
                "Administration notification scope rollback failed; source_kind=%s source_id=%s",
                source_kind,
                source_id,
            )
        logger.exception(
            "Administration notification scope restore failed; source_kind=%s source_id=%s; source record remains committed and eligible for reconciliation",
            source_kind,
            source_id,
        )
        return False


def publish_workspace_invitation_accepted_after_commit(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    invite_id: int,
) -> bool:
    invite_id = _positive_id(invite_id, name="WORKSPACE_INVITE_ID")
    return _restore_scope_and_publish(
        db,
        workspace_id=workspace_id,
        actor_user_id=actor_user_id,
        source_kind="workspace_invitation_accepted",
        source_id=str(invite_id),
        publisher=lambda: publish_workspace_invitation_accepted_best_effort(
            db, invite_id=invite_id
        ),
    )


def publish_workspace_member_lifecycle_changed_after_commit(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    audit_event_id: int,
) -> bool:
    audit_event_id = _positive_id(audit_event_id, name="WORKSPACE_MEMBERSHIP_AUDIT_EVENT_ID")
    return _restore_scope_and_publish(
        db,
        workspace_id=workspace_id,
        actor_user_id=actor_user_id,
        source_kind="workspace_member_lifecycle_changed",
        source_id=str(audit_event_id),
        publisher=lambda: publish_workspace_member_lifecycle_changed_best_effort(
            db, audit_event_id=audit_event_id
        ),
    )


def publish_workspace_access_profile_assigned_after_commit(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    audit_event_id: int,
) -> bool:
    audit_event_id = _positive_id(audit_event_id, name="WORKSPACE_ACCESS_PROFILE_AUDIT_EVENT_ID")
    return _restore_scope_and_publish(
        db,
        workspace_id=workspace_id,
        actor_user_id=actor_user_id,
        source_kind="workspace_access_profile_assigned",
        source_id=str(audit_event_id),
        publisher=lambda: publish_workspace_access_profile_assigned_best_effort(
            db, audit_event_id=audit_event_id
        ),
    )


def publish_elevated_permission_decision_after_commit(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    audit_event_id: int,
) -> bool:
    audit_event_id = _positive_id(audit_event_id, name="ELEVATED_PERMISSION_AUDIT_EVENT_ID")
    return _restore_scope_and_publish(
        db,
        workspace_id=workspace_id,
        actor_user_id=actor_user_id,
        source_kind="elevated_permission_decision_recorded",
        source_id=str(audit_event_id),
        publisher=lambda: publish_elevated_permission_decision_best_effort(
            db, audit_event_id=audit_event_id
        ),
    )


__all__ = [
    "publish_workspace_invitation_accepted_best_effort",
    "publish_workspace_member_lifecycle_changed_best_effort",
    "publish_workspace_access_profile_assigned_best_effort",
    "publish_elevated_permission_decision_best_effort",
    "publish_workspace_invitation_accepted_after_commit",
    "publish_workspace_member_lifecycle_changed_after_commit",
    "publish_workspace_access_profile_assigned_after_commit",
    "publish_elevated_permission_decision_after_commit",
]
