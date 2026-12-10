"""Tenant-safe projections over the Provider Connections runtime registry.

The process-local runtime registry is shared by the application process. Every
workspace-facing read must therefore filter the result server-side even when a
workspace loader is called first.
"""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any


def connections_for_workspace(connections: Iterable[Any], workspace_id: int) -> list[Any]:
    """Return only connection objects whose canonical workspace matches.

    A missing/invalid workspace identifier is excluded, never treated as a
    wildcard. This helper deliberately does not load or mutate connections.
    """
    try:
        requested_workspace_id = int(workspace_id)
    except (TypeError, ValueError) as exc:
        raise ValueError("workspace_id must be a positive integer") from exc
    if requested_workspace_id <= 0:
        raise ValueError("workspace_id must be a positive integer")

    return [
        connection
        for connection in connections
        if _safe_workspace_id(connection) == requested_workspace_id
    ]


def _safe_workspace_id(connection: Any) -> int | None:
    value = getattr(connection, "workspace_id", None)
    try:
        value = int(value)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None
