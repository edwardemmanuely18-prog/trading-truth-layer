from __future__ import annotations

from datetime import datetime

from .authorization_context import AuthorizationContext
from .contracts import (
    AuthorizationDecision,
    AuthorizationGrant,
    AuthorizationRequest,
    PrincipalRef,
)
from .errors import InvalidAuthorizationRequest
from .grant_store import AuthorizationGrantStore
from .registry import AuthorizationRegistry
from .scope import validate_grant


class AuthorizationService:
    """Canonical V2 policy decision point.

    V2 uses two complementary authorization paths:

    1. Effective capabilities supplied by Administration V2 context.
    2. Explicit, time-bounded grants (used especially by IEAN external
       participants and delegated actions).

    Authentication is never treated as authorization by itself.
    """

    def __init__(
        self,
        *,
        registry: AuthorizationRegistry | None = None,
        grant_store: AuthorizationGrantStore | None = None,
    ) -> None:
        self.registry = registry or AuthorizationRegistry()
        self.grant_store = grant_store

    @staticmethod
    def capabilities(context: AuthorizationContext) -> frozenset[str]:
        return context.capabilities

    @staticmethod
    def has_capability(
        context: AuthorizationContext,
        capability: str,
    ) -> bool:
        return capability in context.capabilities

    def require_capability(
        self,
        context: AuthorizationContext,
        capability: str,
    ) -> None:
        self.registry.require_capability(capability)
        if not self.has_capability(context, capability):
            raise PermissionError(f"Missing V2 capability: {capability}")

    def evaluate(
        self,
        context: AuthorizationContext,
        request: AuthorizationRequest,
    ) -> AuthorizationDecision:
        self._validate_request(context, request)

        capability = self.registry.require_capability(request.capability)

        if context.has_capability(capability):
            return AuthorizationDecision(
                allowed=True,
                capability=capability,
                principal=request.principal,
                resource=request.resource,
                scope=request.scope,
                reason_code="CAPABILITY_ALLOWED",
                reason="Effective V2 capability authorizes this operation.",
                matched_policy=capability,
            )

        if request.require_active_grant and self.grant_store is not None:
            grant = self._matching_grant(
                principal=request.principal,
                capability=capability,
                resource=request.resource,
                scope=request.scope,
                at=request.at,
            )
            if grant is not None:
                return AuthorizationDecision(
                    allowed=True,
                    capability=capability,
                    principal=request.principal,
                    resource=request.resource,
                    scope=request.scope,
                    reason_code="GRANT_ALLOWED",
                    reason="Active scoped V2 authorization grant authorizes this operation.",
                    grant_id=grant.grant_id,
                    matched_policy=capability,
                )

        return AuthorizationDecision(
            allowed=False,
            capability=capability,
            principal=request.principal,
            resource=request.resource,
            scope=request.scope,
            reason_code="DENIED",
            reason="No effective V2 capability or active scoped authorization grant permits this operation.",
            matched_policy=capability,
        )

    def require(
        self,
        context: AuthorizationContext,
        request: AuthorizationRequest,
    ) -> AuthorizationDecision:
        decision = self.evaluate(context, request)
        if not decision.allowed:
            decision.require()
        return decision

    def grant(self, grant: AuthorizationGrant) -> AuthorizationGrant:
        if self.grant_store is None:
            raise RuntimeError("AuthorizationService has no grant_store configured.")

        self.registry.require_capability(grant.capability)

        if (
            grant.principal.workspace_id is not None
            and grant.principal.workspace_id != grant.scope.workspace_id
        ):
            raise InvalidAuthorizationRequest(
                "Grant principal workspace does not match grant scope."
            )

        if (
            grant.resource.workspace_id is not None
            and grant.resource.workspace_id != grant.scope.workspace_id
        ):
            raise InvalidAuthorizationRequest(
                "Grant resource workspace does not match grant scope."
            )

        put = getattr(self.grant_store, "put", None)
        if not callable(put):
            raise RuntimeError(
                "Configured grant_store does not support grant persistence."
            )
        put(grant)
        return grant

    def revoke(
        self,
        *,
        grant_id: str,
        actor: PrincipalRef,
        reason: str,
    ) -> None:
        if self.grant_store is None:
            raise RuntimeError("AuthorizationService has no grant_store configured.")

        revoke = getattr(self.grant_store, "revoke", None)
        if not callable(revoke):
            raise RuntimeError(
                "Configured grant_store does not support grant revocation."
            )
        revoke(grant_id=grant_id, actor=actor, reason=reason)

    def _matching_grant(
        self,
        *,
        principal: PrincipalRef,
        capability: str,
        resource,
        scope,
        at: datetime,
    ) -> AuthorizationGrant | None:
        if self.grant_store is None:
            return None

        for grant in self.grant_store.list_active_for_principal(principal):
            if grant.capability != capability:
                continue
            if grant.resource.kind != resource.kind:
                continue
            if grant.resource.resource_id != resource.resource_id:
                continue

            valid, _ = validate_grant(grant, scope, at=at)
            if valid:
                return grant

        return None

    @staticmethod
    def _validate_request(
        context: AuthorizationContext,
        request: AuthorizationRequest,
    ) -> None:
        if request.principal != context.principal:
            raise InvalidAuthorizationRequest(
                "Authorization principal does not match request context."
            )

        if request.resource.workspace_id is not None:
            if request.resource.workspace_id != request.scope.workspace_id:
                raise InvalidAuthorizationRequest(
                    "Resource workspace does not match request scope."
                )

        if context.principal.workspace_id is not None:
            if context.principal.workspace_id != request.scope.workspace_id:
                raise InvalidAuthorizationRequest(
                    "Principal workspace does not match request scope."
                )
