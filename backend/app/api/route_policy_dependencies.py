"""FastAPI enforcement dependency for registered TTL route policies."""
from __future__ import annotations

from fastapi import Depends, HTTPException

from app.api.authorization_v2_deps import (
    V2WorkspaceAuthorization,
    get_v2_workspace_authorization,
    get_v2_workspace_lifecycle_authorization,
)
from app.services.authorization_v2.member_access_resolver import (
    MemberDomainAccessError,
    require_domain_level,
)
from app.services.authorization_v2.route_policy_registry import (
    RoutePolicy,
    get_route_policy,
)


class ElevatedRoutePermissionError(PermissionError):
    def __init__(self, policy: RoutePolicy) -> None:
        super().__init__(
            f"Route policy {policy.policy_id!r} requires elevated action "
            f"{policy.domain.value}:{policy.elevated_action.value}."
        )
        self.policy = policy


def enforce_route_policy_effective_access(effective_access, policy: RoutePolicy) -> None:
    """Evaluate the route's domain level and optional elevated action.

    Resource-scoped operations must still use their owning domain's explicit
    object/case scope guard. This first registry generation only registers
    workspace-scoped policies.
    """
    if policy.scope_kind != "workspace":
        raise ValueError(
            f"Route policy {policy.policy_id!r} requires an additional resource-scope guard."
        )

    require_domain_level(
        effective_access,
        policy.domain.value,
        policy.minimum_level.value,
    )

    if policy.elevated_action is not None:
        required = (policy.domain.value, policy.elevated_action.value)
        if required not in effective_access.elevated_actions:
            raise ElevatedRoutePermissionError(policy)


def require_route_policy(policy_id: str, *, allow_inactive_workspace: bool = False):
    """Return a FastAPI dependency enforcing one registered route policy.

    ``workspace_id`` must be a path parameter on the protected operation so
    the shared workspace authorization dependency can bind the requested
    tenant. Do not use this helper for public, webhook, external-participant,
    platform-admin or resource-scoped routes.
    """
    try:
        policy = get_route_policy(policy_id)
    except KeyError as exc:
        raise ValueError(str(exc)) from exc

    authorization_dependency = (
        get_v2_workspace_lifecycle_authorization
        if allow_inactive_workspace
        else get_v2_workspace_authorization
    )

    def dependency(
        access: V2WorkspaceAuthorization = Depends(authorization_dependency),
    ) -> V2WorkspaceAuthorization:
        from app.services.dashboard_v2.diagnostics import timed_stage
        try:
            with timed_stage("authorization.route_policy", policy_id=policy.policy_id):
                enforce_route_policy_effective_access(access.effective_access, policy)
        except MemberDomainAccessError as exc:
            raise HTTPException(
                status_code=403,
                detail={
                    "code": exc.code,
                    "domain": exc.domain,
                    "required_level": exc.required_level,
                    "actual_level": exc.actual_level,
                    "policy_id": policy.policy_id,
                },
            ) from exc
        except ElevatedRoutePermissionError as exc:
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "elevated_permission_denied",
                    "policy_id": policy.policy_id,
                    "domain": policy.domain.value,
                    "required_action": policy.elevated_action.value,
                },
            ) from exc
        return access

    dependency.__name__ = "require_route_policy_" + policy.policy_id.replace(".", "_")
    dependency.__qualname__ = dependency.__name__
    return dependency


__all__ = [
    "require_route_policy",
    "enforce_route_policy_effective_access",
    "ElevatedRoutePermissionError",
]
