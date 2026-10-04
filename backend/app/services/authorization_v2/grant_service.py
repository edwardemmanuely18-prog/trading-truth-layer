from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from .authorization_service import AuthorizationService
from .contracts import (
    AuthorizationGrant,
    PrincipalRef,
    ResourceRef,
    ResourceScope,
)


class AuthorizationGrantService:
    """Application service for explicit V2 delegated grants."""

    def __init__(self, authorization: AuthorizationService) -> None:
        self.authorization = authorization

    def issue(
        self,
        *,
        principal: PrincipalRef,
        capability: str,
        resource: ResourceRef,
        scope: ResourceScope,
        issued_by: PrincipalRef,
        ttl: timedelta,
        reason: str,
    ) -> AuthorizationGrant:
        if ttl <= timedelta(0):
            raise ValueError("Grant TTL must be positive.")

        now = datetime.now(timezone.utc)
        grant = AuthorizationGrant(
            grant_id=str(uuid4()),
            principal=principal,
            capability=capability,
            resource=resource,
            scope=scope,
            issued_at=now,
            effective_at=now,
            expires_at=now + ttl,
            issued_by=issued_by,
            reason=reason,
        )
        return self.authorization.grant(grant)
