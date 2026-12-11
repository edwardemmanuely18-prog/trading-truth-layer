"""Central workspace operational-state gate for legacy and V2 routes.

This is a request authorization gate, not an identity or membership resolver.
Call it only after verified membership and workspace RLS context are established.
"""
from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

_TABLE_EXISTS = text("SELECT to_regclass('public.ttl_workspace_lifecycle_states_v2') IS NOT NULL")
_STATE_QUERY = text("""
    SELECT operational_state, state_version
    FROM public.ttl_workspace_lifecycle_states_v2
    WHERE workspace_id = :workspace_id
""")


def assert_workspace_operational(db: Session, workspace_id: int) -> str:
    """Require ACTIVE workspace state; tolerate pre-WLC schemas during staged rollout.

    If the lifecycle table has not yet been deployed, the pre-existing access
    behavior remains available. Once it exists, a missing state row fails closed.
    """
    from app.services.dashboard_v2.diagnostics import timed_stage

    with timed_stage("workspace_lifecycle.table_presence_probe"):
        exists = bool(db.execute(_TABLE_EXISTS).scalar())
    if not exists:
        return "LEGACY_UNINITIALIZED_SCHEMA"
    with timed_stage("workspace_lifecycle.state_query"):
        row = db.execute(_STATE_QUERY, {"workspace_id": int(workspace_id)}).mappings().first()
    if row is None:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "workspace_lifecycle_state_uninitialized",
                "message": "Workspace lifecycle state is missing. Contact platform administration.",
            },
        )
    state = str(row["operational_state"]).upper()
    if state == "ACTIVE":
        return state
    if state in {"SUSPENDED", "QUARANTINED"}:
        raise HTTPException(
            status_code=423,
            detail={
                "code": "workspace_not_operational",
                "workspace_id": int(workspace_id),
                "operational_state": state,
                "state_version": int(row["state_version"]),
            },
        )
    if state == "DECOMMISSIONED":
        raise HTTPException(
            status_code=410,
            detail={
                "code": "workspace_decommissioned",
                "workspace_id": int(workspace_id),
                "operational_state": state,
            },
        )
    raise HTTPException(
        status_code=503,
        detail={"code": "workspace_lifecycle_state_invalid", "operational_state": state},
    )
