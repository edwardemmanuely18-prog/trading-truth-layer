from __future__ import annotations

from typing import Any


def _positive_workspace_id(value: Any) -> int | None:
    """Parse a positive PostgreSQL integer workspace ID; reject ambiguous input."""
    if isinstance(value, bool):
        return None
    raw = str(value or "").strip()
    if not raw or not raw.isascii() or not raw.isdecimal():
        return None
    try:
        parsed = int(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if 1 <= parsed <= 2_147_483_647 else None


def live_acceptance_workspace_allowed(
    workspace_id: Any,
    *,
    enabled: bool,
    paddle_environment: str,
    configured_workspace_id: Any,
) -> bool:
    """Allow one exact workspace through a temporary Live-only acceptance gate.

    The gate is closed unless explicitly enabled, Paddle is in production, and
    the caller's authorized workspace ID exactly matches the configured ID.
    A blank, malformed or out-of-range configured ID always fails closed.
    """
    if enabled is not True or str(paddle_environment or "").strip().lower() != "production":
        return False
    requested = _positive_workspace_id(workspace_id)
    configured = _positive_workspace_id(configured_workspace_id)
    return requested is not None and configured is not None and requested == configured
