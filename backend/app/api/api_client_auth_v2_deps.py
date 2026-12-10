"""Separate authentication and Authorization V2 path for registered API clients.

This dependency is not mounted by any router in B2-07 v1.0. An operation must
first exist in EXTERNAL_API_OPERATION_REGISTRY, and the client must hold an
explicit Authorization V2 grant for that exact operation resource.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.rls_context import (
    set_rls_api_client_credential_context,
    set_rls_api_client_workspace_context,
)
from app.models.api_client_dispatch_v2 import TTLAPIClientV2
from app.models.api_client_credentials_v2 import TTLAPIClientCredentialV2
from app.services.api_clients_v2.credentials import credential_sha256
from app.services.authorization_v2 import (
    AuthorizationContext,
    AuthorizationRequest,
    AuthorizationService,
    PrincipalRef,
    ResourceKind,
    ResourceRef,
    ResourceScope,
    ScopeKind,
    SQLAlchemyAuthorizationGrantStore,
)
from app.services.authorization_v2.contracts import PrincipalKind
from app.services.api_clients_v2.operation_registry import get_external_api_operation

_api_client_bearer = HTTPBearer(auto_error=False, scheme_name="TTL External API Client")


@dataclass(frozen=True, slots=True)
class APIClientIdentity:
    workspace_id: int
    api_client_id: UUID
    credential_id: UUID
    client_name: str
    credential_prefix: str
    principal: PrincipalRef
    context: AuthorizationContext


@dataclass(frozen=True, slots=True)
class APIClientAuthorization:
    identity: APIClientIdentity
    service: AuthorizationService


def get_authenticated_api_client(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_api_client_bearer),
    db: Session = Depends(get_db),
) -> APIClientIdentity:
    """Authenticate a high-entropy bearer key and promote to its workspace RLS scope."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(status_code=401, detail="API client authentication required", headers={"WWW-Authenticate": "Bearer"})
    try:
        digest = credential_sha256(credentials.credentials)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail="Invalid API client credential", headers={"WWW-Authenticate": "Bearer"}) from exc

    # Bootstrap lookup is limited by a database RLS policy to the exact SHA-256
    # verifier supplied in this request. The secret itself is never queried or stored.
    set_rls_api_client_credential_context(db, digest)
    now = datetime.now(timezone.utc)
    credential = (
        db.query(TTLAPIClientCredentialV2)
        .filter(
            TTLAPIClientCredentialV2.credential_hash == digest,
            TTLAPIClientCredentialV2.credential_status == "active",
            or_(TTLAPIClientCredentialV2.expires_at.is_(None), TTLAPIClientCredentialV2.expires_at > now),
        )
        .first()
    )
    if credential is None:
        raise HTTPException(status_code=401, detail="Invalid or revoked API client credential", headers={"WWW-Authenticate": "Bearer"})

    workspace_id = int(credential.workspace_id)
    path_workspace_id = request.path_params.get("workspace_id")
    if path_workspace_id is not None:
        try:
            if int(path_workspace_id) != workspace_id:
                raise HTTPException(status_code=404, detail="API operation not found")
        except (TypeError, ValueError):
            raise HTTPException(status_code=404, detail="API operation not found")

    # Promotion clears the one-credential bootstrap hash and establishes only
    # the tenant scope. API clients are not impersonated as internal users.
    set_rls_api_client_workspace_context(db, workspace_id, credential.api_client_id)
    client = (
        db.query(TTLAPIClientV2)
        .filter(
            TTLAPIClientV2.workspace_id == workspace_id,
            TTLAPIClientV2.api_client_id == credential.api_client_id,
            TTLAPIClientV2.client_status == "active",
        )
        .first()
    )
    if client is None:
        raise HTTPException(status_code=401, detail="API client is inactive or unavailable", headers={"WWW-Authenticate": "Bearer"})

    # Reuse the application's canonical workspace lifecycle gate without
    # treating the API client as a human user or requiring a membership row.
    from app.api.deps import assert_workspace_operational
    assert_workspace_operational(db, workspace_id)

    principal = PrincipalRef(
        kind=PrincipalKind.API_CLIENT,
        principal_id=str(client.api_client_id),
        workspace_id=workspace_id,
    )
    context = AuthorizationContext.build(
        principal=principal,
        responsibilities=frozenset(),
        capabilities=frozenset(),
        attributes={
            "authorization_source": "api_client_explicit_grants_v2",
            "api_client_id": str(client.api_client_id),
            "api_client_credential_id": str(credential.credential_id),
            "api_client_name": str(client.client_name),
        },
    )
    request.state.ttl_auth_type = "api_client"
    request.state.ttl_api_client_id = str(client.api_client_id)
    request.state.ttl_api_client_credential_id = str(credential.credential_id)
    request.state.ttl_workspace_id = workspace_id
    return APIClientIdentity(
        workspace_id=workspace_id,
        api_client_id=client.api_client_id,
        credential_id=credential.credential_id,
        client_name=str(client.client_name),
        credential_prefix=str(credential.credential_prefix),
        principal=principal,
        context=context,
    )


def get_api_client_authorization(
    identity: APIClientIdentity = Depends(get_authenticated_api_client),
    db: Session = Depends(get_db),
) -> APIClientAuthorization:
    return APIClientAuthorization(
        identity=identity,
        service=AuthorizationService(grant_store=SQLAlchemyAuthorizationGrantStore(db)),
    )


def require_api_client_operation(operation_key: str):
    """Create a guard for one explicitly registered external API operation."""
    try:
        operation = get_external_api_operation(operation_key)
    except KeyError as exc:
        raise ValueError(str(exc)) from exc

    def dependency(
        request: Request,
        access: APIClientAuthorization = Depends(get_api_client_authorization),
    ) -> APIClientAuthorization:
        route = request.scope.get("route")
        registered_path = getattr(route, "path", None)
        if request.method.upper() != operation.http_method or registered_path != operation.route_path:
            raise HTTPException(status_code=404, detail="API operation not found")
        authorization_request = AuthorizationRequest(
            principal=access.identity.principal,
            capability=operation.capability,
            resource=ResourceRef(
                kind=ResourceKind.API_OPERATION,
                resource_id=operation.operation_key,
                workspace_id=access.identity.workspace_id,
            ),
            scope=ResourceScope(
                workspace_id=access.identity.workspace_id,
                scope_kind=ScopeKind.WORKSPACE,
            ),
        )
        try:
            access.service.require(access.identity.context, authorization_request)
        except (PermissionError, ValueError) as exc:
            raise HTTPException(
                status_code=403,
                detail={"code": "api_client_operation_not_authorized", "operation_key": operation.operation_key},
            ) from exc
        return access

    dependency.__name__ = "require_api_client_operation_" + operation.operation_key.replace(".", "_")
    dependency.__qualname__ = dependency.__name__
    return dependency


__all__ = [
    "APIClientIdentity",
    "APIClientAuthorization",
    "get_authenticated_api_client",
    "get_api_client_authorization",
    "require_api_client_operation",
]
