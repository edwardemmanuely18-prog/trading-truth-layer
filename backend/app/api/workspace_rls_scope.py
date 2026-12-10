"""Route wrapper for safely propagating verified workspace RLS context.

Use this only on authenticated workspace routes whose dependencies have
already established ``ttl.user_id`` and ``ttl.workspace_id`` on the request
Session. The wrapper carries that verified pair into independent synchronous
repository Sessions for the duration of the handler.
"""
from __future__ import annotations

import inspect
from functools import wraps
from typing import Any, Callable, TypeVar

from app.core.rls_context import (
    verified_api_client_workspace_rls_scope,
    verified_workspace_rls_scope,
)

F = TypeVar("F", bound=Callable[..., Any])


def with_workspace_rls_context(endpoint: F) -> F:
    """Propagate only the request Session's verified user/workspace pair."""
    signature = inspect.signature(endpoint)

    @wraps(endpoint)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        bound = signature.bind_partial(*args, **kwargs)
        db = bound.arguments.get("db")
        workspace_id = bound.arguments.get("workspace_id")
        if db is None or workspace_id is None:
            raise RuntimeError(
                "WORKSPACE_RLS_ROUTE_REQUIRES_REQUEST_SESSION_AND_WORKSPACE_ID"
            )
        with verified_workspace_rls_scope(db, workspace_id=workspace_id):
            return endpoint(*args, **kwargs)

    return wrapped  # type: ignore[return-value]

def with_api_client_workspace_rls_context(endpoint: F) -> F:
    """Propagate an authenticated API_CLIENT workspace scope to repository Sessions.

    The endpoint must expose ``api_client_access`` (an
    ``APIClientAuthorization`` dependency result), ``workspace_id`` and ``db``
    parameters. The decorator verifies the identity object against the database
    session context and never supplies or synthesizes a human user ID.
    """
    signature = inspect.signature(endpoint)

    @wraps(endpoint)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        bound = signature.bind_partial(*args, **kwargs)
        db = bound.arguments.get("db")
        workspace_id = bound.arguments.get("workspace_id")
        access = bound.arguments.get("api_client_access")
        identity = getattr(access, "identity", None)
        identity_workspace_id = getattr(identity, "workspace_id", None)
        api_client_id = getattr(identity, "api_client_id", None)
        if db is None or workspace_id is None or identity is None:
            raise RuntimeError(
                "API_CLIENT_RLS_ROUTE_REQUIRES_AUTHENTICATED_IDENTITY_SESSION_AND_WORKSPACE_ID"
            )
        try:
            if int(identity_workspace_id) != int(workspace_id):
                raise RuntimeError("API_CLIENT_ROUTE_WORKSPACE_IDENTITY_MISMATCH")
        except (TypeError, ValueError, OverflowError) as exc:
            raise RuntimeError("API_CLIENT_ROUTE_WORKSPACE_IDENTITY_INVALID") from exc
        with verified_api_client_workspace_rls_scope(
            db,
            workspace_id=workspace_id,
            api_client_id=api_client_id,
        ):
            return endpoint(*args, **kwargs)

    return wrapped  # type: ignore[return-value]

