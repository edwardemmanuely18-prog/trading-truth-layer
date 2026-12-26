"""Headless native provider connector API.

This router is intentionally separate from the human workspace Provider
Connections router. Device requests authenticate through one-time pairing
proof or a short-lived connector bearer; the database verifier must establish
the exact workspace/connector identity before the connector RLS scope is set.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.db import get_db
from app.core.rls_context import (
    set_provider_connector_credential_bootstrap_context,
    set_provider_connector_pairing_challenge_context,
    set_verified_provider_connector_rls_context,
)
from app.services.provider_connections.enrollment_v2 import (
    ProviderEnrollmentError,
    provider_enrollment_service,
)

router = APIRouter(
    prefix="/provider-connectors",
    tags=["Provider Connector Agent"],
)

_BEARER_RE = re.compile(r"^Bearer\s+(.+)$", re.IGNORECASE)


class ConnectorPairRequest(BaseModel):
    challenge: str = Field(min_length=32, max_length=256)
    signature: str = Field(min_length=80, max_length=256)


class ConnectorCommandCompletionRequest(BaseModel):
    response: dict[str, Any] = Field(default_factory=dict)
    failed: bool = False


def _require_connector_feature() -> None:
    if not bool(getattr(settings, "PROVIDER_ENROLLMENT_ENABLED", False)):
        raise HTTPException(
            status_code=503,
            detail={
                "code": "provider_enrollment_v2_not_enabled",
                "message": "Provider Connector Agent API is not enabled.",
            },
        )


def _error(exc: ProviderEnrollmentError) -> HTTPException:
    return HTTPException(
        status_code=int(exc.http_status),
        detail={"code": exc.code, "message": exc.message},
    )


def _bearer_token(value: str | None) -> str:
    match = _BEARER_RE.fullmatch(str(value or "").strip())
    if not match:
        raise HTTPException(
            status_code=401,
            detail={"code": "connector_bearer_required", "message": "A connector bearer credential is required."},
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = match.group(1).strip()
    if not 40 <= len(token) <= 256:
        raise HTTPException(
            status_code=401,
            detail={"code": "connector_credential_invalid", "message": "The connector credential is invalid or revoked."},
            headers={"WWW-Authenticate": "Bearer"},
        )
    return token


def _set_verified_connector_scope(
    db: Session,
    *,
    connector_id: str,
    credential_token: str,
) -> int:
    """Verify the bearer in a SECURITY DEFINER function, then scope this Session."""
    token_hash = hashlib.sha256(credential_token.encode("utf-8")).hexdigest()
    set_provider_connector_credential_bootstrap_context(db, token_hash)
    verified = db.execute(
        text(
            """
            SELECT workspace_id, connector_id
              FROM public.ttl_provider_connector_authenticate_v1(
                    CAST(:connector_id AS varchar(36)),
                    CAST(:token_hash AS varchar(64))
              )
            """
        ),
        {"connector_id": connector_id, "token_hash": token_hash},
    ).mappings().first()
    if not verified:
        raise HTTPException(
            status_code=401,
            detail={"code": "connector_credential_invalid", "message": "The connector credential is invalid, expired or revoked."},
            headers={"WWW-Authenticate": "Bearer"},
        )
    workspace_id = int(verified["workspace_id"])
    verified_connector_id = str(verified["connector_id"])
    if verified_connector_id != connector_id:
        raise HTTPException(status_code=401, detail={"code": "connector_identity_mismatch"})
    set_verified_provider_connector_rls_context(
        db,
        workspace_id=workspace_id,
        connector_id=verified_connector_id,
    )
    return workspace_id


@router.post(
    "/{connector_id}/pair",
    summary="Complete one-time Ed25519 connector pairing",
)
def pair_provider_connector(
    connector_id: UUID,
    pairing: ConnectorPairRequest,
    db: Session = Depends(get_db),
):
    _require_connector_feature()
    normalized_id = str(connector_id)
    challenge_hash = hashlib.sha256(pairing.challenge.encode("utf-8")).hexdigest()
    set_provider_connector_pairing_challenge_context(db, challenge_hash)
    verified = db.execute(
        text(
            """
            SELECT workspace_id, connector_id
              FROM public.ttl_provider_connector_pairing_lookup_v1(
                    CAST(:connector_id AS varchar(36)),
                    CAST(:challenge_hash AS varchar(64))
              )
            """
        ),
        {"connector_id": normalized_id, "challenge_hash": challenge_hash},
    ).mappings().first()
    if not verified:
        raise HTTPException(
            status_code=403,
            detail={"code": "connector_pairing_challenge_invalid", "message": "The pairing challenge is invalid, expired or already used."},
        )
    workspace_id = int(verified["workspace_id"])
    verified_connector_id = str(verified["connector_id"])
    if verified_connector_id != normalized_id:
        raise HTTPException(status_code=403, detail={"code": "connector_pairing_identity_mismatch"})
    set_verified_provider_connector_rls_context(
        db,
        workspace_id=workspace_id,
        connector_id=verified_connector_id,
    )
    try:
        result = provider_enrollment_service.pair_connector(
            db,
            workspace_id=workspace_id,
            connector_id=verified_connector_id,
            challenge=pairing.challenge,
            signature=pairing.signature,
            user_id=None,
        )
        db.commit()
        return result
    except ProviderEnrollmentError as exc:
        db.rollback()
        raise _error(exc) from None
    except Exception:
        db.rollback()
        raise


@router.post(
    "/{connector_id}/heartbeat",
    summary="Record authenticated connector heartbeat",
)
def heartbeat_provider_connector(
    connector_id: UUID,
    authorization: str | None = Header(default=None, alias="Authorization"),
    db: Session = Depends(get_db),
):
    _require_connector_feature()
    token = _bearer_token(authorization)
    workspace_id = _set_verified_connector_scope(
        db, connector_id=str(connector_id), credential_token=token
    )
    try:
        result = provider_enrollment_service.heartbeat_connector(
            db,
            workspace_id=workspace_id,
            connector_id=str(connector_id),
            credential_token=token,
        )
        db.commit()
        return result
    except ProviderEnrollmentError as exc:
        db.rollback()
        raise _error(exc) from None
    except Exception:
        db.rollback()
        raise


@router.post(
    "/{connector_id}/commands/claim",
    summary="Claim queued connector commands",
)
def claim_provider_connector_commands(
    connector_id: UUID,
    limit: int = Query(default=10, ge=1, le=50),
    authorization: str | None = Header(default=None, alias="Authorization"),
    db: Session = Depends(get_db),
):
    _require_connector_feature()
    token = _bearer_token(authorization)
    workspace_id = _set_verified_connector_scope(
        db, connector_id=str(connector_id), credential_token=token
    )
    try:
        result = provider_enrollment_service.claim_connector_commands(
            db,
            workspace_id=workspace_id,
            connector_id=str(connector_id),
            credential_token=token,
            limit=limit,
        )
        db.commit()
        return result
    except ProviderEnrollmentError as exc:
        db.rollback()
        raise _error(exc) from None
    except Exception:
        db.rollback()
        raise


@router.post(
    "/{connector_id}/commands/{command_id}/complete",
    summary="Complete one claimed connector command",
)
def complete_provider_connector_command(
    connector_id: UUID,
    command_id: UUID,
    completion: ConnectorCommandCompletionRequest,
    authorization: str | None = Header(default=None, alias="Authorization"),
    db: Session = Depends(get_db),
):
    _require_connector_feature()
    token = _bearer_token(authorization)
    workspace_id = _set_verified_connector_scope(
        db, connector_id=str(connector_id), credential_token=token
    )
    try:
        result = provider_enrollment_service.complete_connector_command(
            db,
            workspace_id=workspace_id,
            connector_id=str(connector_id),
            credential_token=token,
            command_id=str(command_id),
            response=completion.response,
            failed=completion.failed,
        )
        db.commit()
        return result
    except ProviderEnrollmentError as exc:
        db.rollback()
        raise _error(exc) from None
    except Exception:
        db.rollback()
        raise
