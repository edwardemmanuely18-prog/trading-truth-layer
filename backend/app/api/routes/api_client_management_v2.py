from __future__ import annotations

"""Internal Administration V2 API-client management control plane.

These are human-authenticated workspace operations. They are not external API
operations and must never be added to the billable external API registry.
"""
from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.authorization_v2_deps import (
    V2WorkspaceAuthorization,
    require_v2_capability_and_optional_mapped_entitlement,
)
from app.core.db import get_db
from app.models.api_client_credentials_v2 import TTLAPIClientCredentialV2
from app.services.api_clients_v2.operation_grants import (
    APIClientOperationGrantError,
    issue_api_client_operation_grant,
    list_api_client_operation_grants,
    revoke_api_client_operation_grant,
)
from app.services.api_clients_v2.credentials import APIClientCredentialError
from app.services.api_clients_v2.management import (
    APIClientManagementError,
    create_pending_api_client,
    get_api_client,
    issue_client_credential,
    list_api_client_events,
    list_api_clients,
    revoke_client_credential,
    serialize_api_client,
    transition_api_client,
)
from app.services.authorization_v2.capabilities import IDENTITY_MANAGE, IDENTITY_READ

router = APIRouter(tags=["Administration V2 / API Clients"])

_SETTINGS_ENTITLEMENT = "feature.administration.page.settings.access"
_SETTINGS_RESOURCE_TYPE = "subdomain"
_SETTINGS_RESOURCE_KEY = "administration:settings"
_API_CLIENT_READ = require_v2_capability_and_optional_mapped_entitlement(
    IDENTITY_READ, _SETTINGS_ENTITLEMENT, _SETTINGS_RESOURCE_TYPE, _SETTINGS_RESOURCE_KEY
)
_API_CLIENT_MANAGE = require_v2_capability_and_optional_mapped_entitlement(
    IDENTITY_MANAGE, _SETTINGS_ENTITLEMENT, _SETTINGS_RESOURCE_TYPE, _SETTINGS_RESOURCE_KEY
)


class APIClientCreatePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_name: str = Field(min_length=1, max_length=120)
    client_purpose: str | None = Field(default=None, max_length=1000)
    client_metadata: dict[str, Any] = Field(default_factory=dict)


class APIClientReasonPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=10, max_length=500)


class APICredentialIssuePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expires_at: datetime | None = None


class APICredentialRevokePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=10, max_length=500)


class APIOperationGrantIssuePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expires_at: datetime
    reason: str = Field(min_length=10, max_length=500)

    @field_validator("expires_at")
    @classmethod
    def require_timezone_aware_expiry(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("expires_at must include a timezone")
        return value


class APIOperationGrantRevokePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=10, max_length=500)


def _workspace_guard(workspace_id: int, access: V2WorkspaceAuthorization) -> None:
    if int(workspace_id) != int(access.workspace_id):
        raise HTTPException(status_code=404, detail="API client not found")


def _commit(db: Session) -> None:
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise


def _management_error(exc: Exception) -> HTTPException:
    if isinstance(exc, APIClientOperationGrantError):
        return HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code},
        )
    if isinstance(exc, APIClientManagementError):
        message = str(exc)
        status = 404 if message.endswith("not_found") else 422
    elif isinstance(exc, APIClientCredentialError):
        message = str(exc)
        status = 404 if message.endswith("not_found") else 422
    elif isinstance(exc, IntegrityError):
        message = "api_client_persistence_conflict"
        status = 409
    else:
        message = "api_client_management_failed"
        status = 500
    return HTTPException(status_code=status, detail={"code": message})


@router.get("/workspaces/{workspace_id}/api-clients")
def get_api_clients(
    workspace_id: int,
    status: str | None = Query(default=None, pattern="^(pending|active|suspended|revoked)$"),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(_API_CLIENT_READ),
):
    _workspace_guard(workspace_id, access)
    rows = list_api_clients(db, workspace_id=workspace_id)
    if status:
        rows = [row for row in rows if row.client_status == status]
    return {"api_clients": [serialize_api_client(db, row) for row in rows]}


@router.post("/workspaces/{workspace_id}/api-clients", status_code=201)
def post_api_client(
    workspace_id: int,
    payload: APIClientCreatePayload,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(_API_CLIENT_MANAGE),
):
    _workspace_guard(workspace_id, access)
    try:
        row = create_pending_api_client(
            db,
            workspace_id=workspace_id,
            actor_user_id=access.user_id,
            client_name=payload.client_name,
            client_purpose=payload.client_purpose,
            client_metadata=payload.client_metadata,
        )
        response = {"api_client": serialize_api_client(db, row)}
        _commit(db)
        return response
    except (APIClientManagementError, IntegrityError, SQLAlchemyError) as exc:
        db.rollback()
        raise _management_error(exc) from exc


@router.get("/workspaces/{workspace_id}/api-clients/{api_client_id}")
def get_api_client_detail(
    workspace_id: int,
    api_client_id: UUID,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(_API_CLIENT_READ),
):
    _workspace_guard(workspace_id, access)
    try:
        row = get_api_client(db, workspace_id=workspace_id, api_client_id=api_client_id)
        return {"api_client": serialize_api_client(db, row)}
    except APIClientManagementError as exc:
        raise _management_error(exc) from exc


@router.get("/workspaces/{workspace_id}/api-clients/{api_client_id}/events")
def get_api_client_history(
    workspace_id: int,
    api_client_id: UUID,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(_API_CLIENT_READ),
):
    _workspace_guard(workspace_id, access)
    try:
        rows = list_api_client_events(
            db, workspace_id=workspace_id, api_client_id=api_client_id
        )
        return {
            "events": [
                {
                    "event_id": str(row.api_client_event_id),
                    "event_type": row.event_type,
                    "event_identity": row.event_identity,
                    "actor_user_id": row.actor_user_id,
                    "event_metadata": row.event_metadata or {},
                    "occurred_at": row.occurred_at.isoformat(),
                }
                for row in rows
            ]
        }
    except APIClientManagementError as exc:
        raise _management_error(exc) from exc


def _transition_endpoint(
    workspace_id: int,
    api_client_id: UUID,
    target_status: str,
    payload: APIClientReasonPayload,
    db: Session,
    access: V2WorkspaceAuthorization,
):
    _workspace_guard(workspace_id, access)
    try:
        result = transition_api_client(
            db,
            workspace_id=workspace_id,
            api_client_id=api_client_id,
            actor_user_id=access.user_id,
            target_status=target_status,
            reason=payload.reason,
        )
        _commit(db)
        return {"api_client_transition": result}
    except (APIClientManagementError, SQLAlchemyError) as exc:
        db.rollback()
        raise _management_error(exc) from exc


@router.post("/workspaces/{workspace_id}/api-clients/{api_client_id}/activate")
def activate_api_client(
    workspace_id: int,
    api_client_id: UUID,
    payload: APIClientReasonPayload,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(_API_CLIENT_MANAGE),
):
    return _transition_endpoint(workspace_id, api_client_id, "active", payload, db, access)


@router.post("/workspaces/{workspace_id}/api-clients/{api_client_id}/suspend")
def suspend_api_client(
    workspace_id: int,
    api_client_id: UUID,
    payload: APIClientReasonPayload,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(_API_CLIENT_MANAGE),
):
    return _transition_endpoint(workspace_id, api_client_id, "suspended", payload, db, access)


@router.post("/workspaces/{workspace_id}/api-clients/{api_client_id}/reinstate")
def reinstate_api_client(
    workspace_id: int,
    api_client_id: UUID,
    payload: APIClientReasonPayload,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(_API_CLIENT_MANAGE),
):
    return _transition_endpoint(workspace_id, api_client_id, "active", payload, db, access)


@router.post("/workspaces/{workspace_id}/api-clients/{api_client_id}/revoke")
def revoke_api_client(
    workspace_id: int,
    api_client_id: UUID,
    payload: APIClientReasonPayload,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(_API_CLIENT_MANAGE),
):
    return _transition_endpoint(workspace_id, api_client_id, "revoked", payload, db, access)


@router.post("/workspaces/{workspace_id}/api-clients/{api_client_id}/credentials", status_code=201)
def post_api_client_credential(
    workspace_id: int,
    api_client_id: UUID,
    payload: APICredentialIssuePayload,
    response: Response,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(_API_CLIENT_MANAGE),
):
    _workspace_guard(workspace_id, access)
    try:
        issued = issue_client_credential(
            db,
            workspace_id=workspace_id,
            api_client_id=api_client_id,
            actor_user_id=access.user_id,
            expires_at=payload.expires_at,
        )
        _commit(db)
        # Prevent browsers, proxies, and intermediary caches from storing the
        # one-time bearer secret in this response. The verifier hash is the only
        # credential material persisted by the service.
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
        # The bearer secret is returned once and is never part of the event ledger.
        return {
            "credential_id": str(issued.credential_id),
            "credential_prefix": issued.credential_prefix,
            "api_key": issued.plaintext_credential,
            "expires_at": issued.expires_at.isoformat() if issued.expires_at else None,
            "shown_once": True,
        }
    except (APIClientCredentialError, APIClientManagementError, SQLAlchemyError) as exc:
        db.rollback()
        raise _management_error(exc) from exc


@router.post("/workspaces/{workspace_id}/api-clients/{api_client_id}/credentials/{credential_id}/revoke")
def post_revoke_api_client_credential(
    workspace_id: int,
    api_client_id: UUID,
    credential_id: UUID,
    payload: APICredentialRevokePayload,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(_API_CLIENT_MANAGE),
):
    _workspace_guard(workspace_id, access)
    try:
        # Parent check binds the credential action to the exact workspace/client.
        get_api_client(db, workspace_id=workspace_id, api_client_id=api_client_id)
        credential = (
            db.query(TTLAPIClientCredentialV2.credential_id)
            .filter(
                TTLAPIClientCredentialV2.workspace_id == workspace_id,
                TTLAPIClientCredentialV2.api_client_id == api_client_id,
                TTLAPIClientCredentialV2.credential_id == credential_id,
            )
            .first()
        )
        if credential is None:
            raise APIClientManagementError("api_client_credential_not_found")
        changed = revoke_client_credential(
            db,
            workspace_id=workspace_id,
            credential_id=credential_id,
            actor_user_id=access.user_id,
            reason=payload.reason,
        )
        _commit(db)
        return {"credential_id": str(credential_id), "revoked": bool(changed)}
    except (APIClientCredentialError, APIClientManagementError, SQLAlchemyError) as exc:
        db.rollback()
        raise _management_error(exc) from exc


@router.get("/workspaces/{workspace_id}/api-clients/{api_client_id}/operation-grants")
def get_api_client_operation_grants(
    workspace_id: int,
    api_client_id: UUID,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(_API_CLIENT_READ),
):
    _workspace_guard(workspace_id, access)
    try:
        rows = list_api_client_operation_grants(
            db, workspace_id=workspace_id, api_client_id=api_client_id, limit=limit, offset=offset
        )
        return {"operation_grants": rows, "limit": limit, "offset": offset}
    except (APIClientOperationGrantError, APIClientManagementError, SQLAlchemyError) as exc:
        db.rollback()
        raise _management_error(exc) from exc
    except Exception:
        db.rollback()
        raise


@router.post("/workspaces/{workspace_id}/api-clients/{api_client_id}/operation-grants", status_code=201)
def post_api_client_operation_grant(
    workspace_id: int,
    api_client_id: UUID,
    payload: APIOperationGrantIssuePayload,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(_API_CLIENT_MANAGE),
):
    _workspace_guard(workspace_id, access)
    try:
        result = issue_api_client_operation_grant(
            db,
            workspace_id=workspace_id,
            api_client_id=api_client_id,
            actor_user_id=access.user_id,
            expires_at=payload.expires_at,
            reason=payload.reason,
        )
        # The grant SECURITY DEFINER function and the audit INSERT share this
        # request transaction. Commit only after both have flushed successfully.
        _commit(db)
        return {"operation_grant": result}
    except (APIClientOperationGrantError, APIClientManagementError, SQLAlchemyError) as exc:
        db.rollback()
        raise _management_error(exc) from exc
    except Exception:
        db.rollback()
        raise


@router.post("/workspaces/{workspace_id}/api-clients/{api_client_id}/operation-grants/{grant_id}/revoke")
def post_revoke_api_client_operation_grant(
    workspace_id: int,
    api_client_id: UUID,
    grant_id: str,
    payload: APIOperationGrantRevokePayload,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(_API_CLIENT_MANAGE),
):
    _workspace_guard(workspace_id, access)
    try:
        result = revoke_api_client_operation_grant(
            db,
            workspace_id=workspace_id,
            api_client_id=api_client_id,
            grant_id=grant_id,
            actor_user_id=access.user_id,
            reason=payload.reason,
        )
        _commit(db)
        return {"operation_grant_revocation": result}
    except (APIClientOperationGrantError, APIClientManagementError, SQLAlchemyError) as exc:
        db.rollback()
        raise _management_error(exc) from exc
    except Exception:
        db.rollback()
        raise


__all__ = ["router"]
