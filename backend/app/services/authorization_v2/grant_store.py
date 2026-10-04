from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol

from .contracts import AuthorizationGrant, PrincipalRef


class AuthorizationGrantStore(Protocol):
    """Persistence contract for explicit V2 authorization grants."""

    def put(self, grant: AuthorizationGrant) -> None:
        ...

    def list_active_for_principal(
        self,
        principal: PrincipalRef,
    ) -> Iterable[AuthorizationGrant]:
        ...

    def get(self, grant_id: str) -> AuthorizationGrant | None:
        ...

    def revoke(
        self,
        *,
        grant_id: str,
        actor: PrincipalRef,
        reason: str,
    ) -> None:
        ...


class InMemoryAuthorizationGrantStore:
    """Deterministic test/development grant store."""

    def __init__(self) -> None:
        self._grants: dict[str, AuthorizationGrant] = {}

    def put(self, grant: AuthorizationGrant) -> None:
        self._grants[grant.grant_id] = grant

    def list_active_for_principal(
        self,
        principal: PrincipalRef,
    ) -> tuple[AuthorizationGrant, ...]:
        return tuple(
            grant
            for grant in self._grants.values()
            if grant.principal == principal
            and grant.status.value == "active"
        )

    def get(self, grant_id: str) -> AuthorizationGrant | None:
        return self._grants.get(grant_id)

    def revoke(
        self,
        *,
        grant_id: str,
        actor: PrincipalRef,
        reason: str,
    ) -> None:
        from dataclasses import replace

        grant = self._grants.get(grant_id)
        if grant is None:
            raise KeyError(f"V2 authorization grant not found: {grant_id}")

        from .contracts import GrantStatus

        self._grants[grant_id] = replace(grant, status=GrantStatus.REVOKED)
