"""Controlled materialization of workspace plan entitlements.

The application role can invoke the narrowly scoped SECURITY DEFINER database
function but cannot write the entitlement grant ledger directly. The database
function validates the active workspace/billing mapping and chooses the paid
subscription or published free Sandbox plan.
"""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session


_MATERIALIZE_WORKSPACE_ENTITLEMENTS_SQL = text(
    """
    SELECT public.ttl_materialize_workspace_plan_entitlements_v2(
        :workspace_id,
        :actor_user_id
    )
    """
)


def materialize_workspace_entitlements(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int | None,
) -> dict[str, Any]:
    """Materialize eligible grants in the caller's transaction.

    actor_user_id is required for the API runtime role and must be None for the
    trusted billing processor. The database function independently validates
    both caller identities and the active billing-account mapping. This service
    does not commit.
    """
    if isinstance(workspace_id, bool) or int(workspace_id) <= 0:
        raise ValueError("workspace_id must be a positive integer")
    if actor_user_id is not None and (
        isinstance(actor_user_id, bool) or int(actor_user_id) <= 0
    ):
        raise ValueError("actor_user_id must be a positive integer or None")

    result = db.execute(
        _MATERIALIZE_WORKSPACE_ENTITLEMENTS_SQL,
        {
            "workspace_id": int(workspace_id),
            "actor_user_id": int(actor_user_id) if actor_user_id is not None else None,
        },
    ).scalar_one()
    if isinstance(result, str):
        try:
            result = json.loads(result)
        except (TypeError, ValueError) as exc:
            raise RuntimeError("workspace_entitlement_materialization_response_invalid") from exc
    if not isinstance(result, dict):
        raise RuntimeError("workspace_entitlement_materialization_response_invalid")
    if int(result.get("workspace_id") or 0) != int(workspace_id):
        raise RuntimeError("workspace_entitlement_materialization_workspace_mismatch")
    return result


__all__ = ["materialize_workspace_entitlements"]
