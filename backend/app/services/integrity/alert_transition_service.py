"""Canonical application service for TTL Batch 1B integrity alert transitions."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.models.integrity_alert_effective_state import IntegrityAlertEffectiveState
from app.services.audit_service import log_audit_event


class AlertTransitionError(RuntimeError):
    """Base error for an integrity alert transition failure."""


class AlertNotFoundError(AlertTransitionError):
    """The alert does not exist in the supplied workspace."""


class AlertTransitionConflict(AlertTransitionError):
    """The effective state changed before the requested transition was applied."""


class InvalidAlertTransition(AlertTransitionError):
    """The requested status edge is not part of the alert lifecycle graph."""


_ACTIVE_SERVICE_ACTORS = {"service", "maintenance"}


def set_alert_workspace_context(db: Session, workspace_id: int) -> None:
    """Set the transaction-local workspace GUC for trusted service operations.

    Human mutations must use Authorization V2 first. This helper is intended
    only for trusted scanner and maintenance code paths with an already-known
    workspace_id; it does not authorize an external caller.
    """
    if isinstance(workspace_id, bool) or int(workspace_id) <= 0:
        raise ValueError("workspace_id must be a positive integer")
    db.execute(
        text("SELECT set_config('ttl.workspace_id', :workspace_id, true)"),
        {"workspace_id": str(int(workspace_id))},
    )


def _read_effective_state(db: Session, workspace_id: int, alert_id: int):
    return (
        db.query(IntegrityAlertEffectiveState)
        .filter(
            IntegrityAlertEffectiveState.workspace_id == int(workspace_id),
            IntegrityAlertEffectiveState.id == int(alert_id),
        )
        .first()
    )


def transition_alert_status(
    db: Session,
    *,
    workspace_id: int,
    alert_id: int,
    to_status: str,
    actor_kind: str,
    actor_id: str,
    reason: str,
    notes: str | None = None,
    source: str = "application",
    expected_status: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Append one transition and refresh the current-state projection.

    The database function locks the parent alert, checks workspace scope and
    expected state, validates the state edge, appends the immutable transition,
    and updates the current-state projection. The audit event is appended in
    the same SQLAlchemy transaction (commit=False); the caller controls commit.
    """
    workspace_id = int(workspace_id)
    alert_id = int(alert_id)
    target = str(to_status or "").strip().lower()
    actor_kind = str(actor_kind or "").strip().lower()
    actor_id = str(actor_id or "").strip()
    reason = str(reason or "").strip()
    source = str(source or "").strip()

    if workspace_id <= 0 or alert_id <= 0:
        raise ValueError("workspace_id and alert_id must be positive integers")
    if target not in {"open", "acknowledged", "investigating", "resolved", "closed"}:
        raise InvalidAlertTransition(f"Unsupported target status: {target!r}")
    if actor_kind not in {"internal_user", "service", "maintenance"} or not actor_id:
        raise ValueError("A supported actor_kind and non-empty actor_id are required")
    if not reason or len(reason) > 2048:
        raise ValueError("reason must contain between 1 and 2048 characters")
    if not source or len(source) > 64:
        raise ValueError("source must contain between 1 and 64 characters")
    if metadata is not None and not isinstance(metadata, dict):
        raise ValueError("metadata must be a JSON object")

    if actor_kind in _ACTIVE_SERVICE_ACTORS:
        set_alert_workspace_context(db, workspace_id)
    else:
        scoped_workspace = db.execute(
            text("SELECT NULLIF(current_setting('ttl.workspace_id', true), '')")
        ).scalar_one_or_none()
        if scoped_workspace is None or str(scoped_workspace) != str(workspace_id):
            raise PermissionError("Authorization V2 workspace context is required for internal-user transitions")
        # The DB routine verifies that the actor matches this transaction-local
        # identity marker. Set it only after the route has completed V2 checks.
        db.execute(
            text("SELECT set_config('ttl.user_id', :user_id, true)"),
            {"user_id": actor_id},
        )

    before = _read_effective_state(db, workspace_id, alert_id)
    if before is None:
        # The database routine will create a baseline only for an alert that was
        # inserted after the bulk migration. A missing historic row is not hidden.
        exists = db.execute(
            text(
                "SELECT 1 FROM public.integrity_alerts "
                "WHERE id=:alert_id AND workspace_id=:workspace_id"
            ),
            {"alert_id": alert_id, "workspace_id": workspace_id},
        ).scalar_one_or_none()
        if exists is None:
            raise AlertNotFoundError("Integrity alert not found in requested workspace")
    elif expected_status is None:
        expected_status = str(before.status)

    payload = json.dumps(metadata or {}, separators=(",", ":"), sort_keys=True)
    try:
        transition_id = db.execute(
            text(
                "SELECT public.ttl_integrity_alert_apply_transition_v2("
                ":workspace_id, :alert_id, :to_status, :actor_kind, :actor_id, "
                ":reason, :notes, :source, :expected_status, CAST(:metadata AS jsonb))"
            ),
            {
                "workspace_id": workspace_id,
                "alert_id": alert_id,
                "to_status": target,
                "actor_kind": actor_kind,
                "actor_id": actor_id,
                "reason": reason,
                "notes": notes,
                "source": source,
                "expected_status": expected_status,
                "metadata": payload,
            },
        ).scalar_one_or_none()
    except DBAPIError as exc:
        sqlstate = getattr(getattr(exc, "orig", None), "sqlstate", None)
        message = str(getattr(exc, "orig", exc)).lower()
        if sqlstate == "40001" or "stale integrity alert state" in message:
            raise AlertTransitionConflict("The alert state changed; refresh and retry the action") from exc
        if sqlstate == "22023" or "invalid integrity alert transition" in message:
            raise InvalidAlertTransition("The requested alert transition is not permitted") from exc
        if sqlstate == "P0002" or "integrity alert not found" in message:
            raise AlertNotFoundError("Integrity alert not found in requested workspace") from exc
        raise

    after = _read_effective_state(db, workspace_id, alert_id)
    if after is None:
        raise AlertNotFoundError("Effective integrity alert state could not be read after transition")

    if transition_id is not None:
        old_status = str(before.status) if before is not None else None
        log_audit_event(
            db,
            event_type="integrity_alert.status_transitioned",
            entity_type="integrity_alert",
            entity_id=str(alert_id),
            actor_id=actor_id,
            workspace_id=str(workspace_id),
            old_state={"status": old_status},
            new_state={"status": str(after.status)},
            metadata={
                "transition_id": int(transition_id),
                "state_version": int(after.state_version or 0),
                "source": source,
                "reason": reason,
                "actor_kind": actor_kind,
                "caller_metadata": metadata or {},
            },
            commit=False,
        )

    return {
        "alert_id": alert_id,
        "workspace_id": workspace_id,
        "status": str(after.status),
        "state_version": int(after.state_version or 0),
        "last_transition_id": int(after.last_transition_id) if after.last_transition_id is not None else None,
        "changed": transition_id is not None,
    }


__all__ = [
    "AlertNotFoundError",
    "AlertTransitionConflict",
    "AlertTransitionError",
    "InvalidAlertTransition",
    "set_alert_workspace_context",
    "transition_alert_status",
]
