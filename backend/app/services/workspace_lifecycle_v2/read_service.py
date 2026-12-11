"""Read-only workspace lifecycle status and event history queries.

This foundation deliberately exposes no state mutation. Operational transitions,
requests, approvals and disposition are introduced in later WLC batches.
All queries rely on the canonical V2 route dependency to establish verified
workspace RLS context before this service is called.
"""
from __future__ import annotations

from typing import Any

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session


_LIFECYCLE_STATE_SQL = text(
    """
    SELECT
        workspace_id,
        operational_state,
        state_version,
        last_reason_code,
        last_reason_text,
        last_actor_user_id,
        created_at,
        updated_at
    FROM public.ttl_workspace_lifecycle_states_v2
    WHERE workspace_id = :workspace_id
    """
)

_LIFECYCLE_EVENTS_SQL = text(
    """
    SELECT
        event_id,
        workspace_id,
        state_version,
        event_type,
        from_state,
        to_state,
        actor_kind,
        actor_user_id,
        reason_code,
        reason_text,
        metadata_json,
        created_at
    FROM public.ttl_workspace_lifecycle_events_v2
    WHERE workspace_id = :workspace_id
    ORDER BY state_version DESC, created_at DESC
    LIMIT :limit
    """
)


def read_workspace_lifecycle_status(db: Session, workspace_id: int) -> dict[str, Any]:
    """Return the canonical lifecycle state for an already-authorized workspace."""
    row = db.execute(
        _LIFECYCLE_STATE_SQL,
        {"workspace_id": int(workspace_id)},
    ).mappings().first()
    if row is None:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "workspace_lifecycle_state_uninitialized",
                "message": "Workspace lifecycle state is not initialized. Contact platform administration.",
            },
        )
    return dict(row)


def read_workspace_lifecycle_events(
    db: Session,
    workspace_id: int,
    *,
    limit: int = 50,
) -> dict[str, Any]:
    """Return recent immutable lifecycle events for an authorized workspace."""
    normalized_limit = int(limit)
    if normalized_limit < 1 or normalized_limit > 100:
        raise HTTPException(status_code=422, detail="Lifecycle event limit must be between 1 and 100.")

    # Confirm initialization first; missing state must fail closed rather than
    # returning an apparently empty history for an uninitialized workspace.
    read_workspace_lifecycle_status(db, workspace_id)
    rows = db.execute(
        _LIFECYCLE_EVENTS_SQL,
        {"workspace_id": int(workspace_id), "limit": normalized_limit},
    ).mappings().all()
    return {
        "workspace_id": int(workspace_id),
        "events": [dict(row) for row in rows],
        "returned_count": len(rows),
        "limit": normalized_limit,
    }
