"""Shared, workspace-scoped helpers for persisted claim-scoped IEC operations."""
from __future__ import annotations

from typing import Any, Iterable

from fastapi import HTTPException


def claim_identity_and_lifecycle(
    ucs_service: Any,
    *,
    workspace_id: int,
    claim_id: int,
    version: int,
):
    """Invalidate and re-read one exact persisted claim version; require DRAFT."""
    cache = getattr(ucs_service, "claim_cache", None)
    invalidate = getattr(cache, "invalidate", None)
    if not callable(invalidate):
        raise HTTPException(
            status_code=503,
            detail={
                "code": "UCS_FRESH_CLAIM_READ_UNAVAILABLE",
                "message": "Claim-scoped IEC requires canonical claim-cache invalidation before lifecycle checks.",
            },
        )
    try:
        invalidate(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "UCS_FRESH_CLAIM_READ_UNAVAILABLE",
                "message": "Canonical claim cache could not be invalidated for a fresh persisted read.",
            },
        ) from exc

    try:
        loaded = ucs_service.load_claim_state(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version,
            load_snapshot=False,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "UCS_CLAIM_READ_FAILED",
                "message": "Canonical UCS claim state could not be loaded.",
            },
        ) from exc
    claim = getattr(loaded, "claim", None) if getattr(loaded, "found", False) else None
    if claim is None:
        raise HTTPException(
            status_code=404,
            detail="Canonical UCS claim/version not found in this workspace.",
        )

    specification = getattr(claim, "specification", None)
    identity = getattr(specification, "identity", None)
    if specification is None or identity is None:
        raise HTTPException(
            status_code=409,
            detail="Canonical UCS claim specification identity is missing.",
        )
    if (
        getattr(identity, "workspace_id", None) != workspace_id
        or getattr(identity, "claim_id", None) != claim_id
        or getattr(identity, "version_number", None) != version
    ):
        raise HTTPException(
            status_code=404,
            detail="Canonical UCS claim/version identity does not match the requested scope.",
        )

    lifecycle_obj = getattr(claim, "lifecycle", None)
    lifecycle_value = getattr(
        getattr(lifecycle_obj, "lifecycle", None),
        "value",
        getattr(lifecycle_obj, "lifecycle", None),
    )
    if str(lifecycle_value or "").strip().upper() != "DRAFT":
        raise HTTPException(
            status_code=409,
            detail="IEC acquisition is restricted to a persisted DRAFT claim version.",
        )
    return claim


def resolve_claim_source_ids(
    workspace_id: int,
    profile_id: str,
    source_ids: Iterable[str],
    *,
    topology_repository: Any,
) -> tuple[str, ...]:
    """Resolve IDs only against nodes inside the exact persisted workspace/profile."""
    try:
        requested = tuple(str(value or "").strip() for value in source_ids)
    except TypeError:
        return ()
    if workspace_id <= 0 or not str(profile_id or "").strip() or not requested:
        return ()
    if any(not value for value in requested) or len(requested) != len(set(requested)):
        return ()
    nodes = topology_repository.list_nodes(workspace_id, profile_id)
    resolved: list[str] = []
    for source_id in requested:
        matches = [
            node for node in nodes
            if source_id in {node.source_node_id, node.psc_id}
        ]
        if len(matches) != 1:
            return ()
        resolved.append(matches[0].source_node_id)
    return tuple(resolved)


__all__ = ["claim_identity_and_lifecycle", "resolve_claim_source_ids"]
