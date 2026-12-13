"""Authenticated TTL Windows Agent pairing and outbound transport API.

The provider command surface is intentionally not implemented in Stage 3.
Only lifecycle, signed session establishment, and allowlisted heartbeat frames
are accepted by this router.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, ValidationError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from app.api.authorization_v2_deps import (
    V2WorkspaceAuthorization,
    require_v2_capability_and_optional_mapped_entitlement,
)
from app.core.db import get_db
from app.services.authorization_v2.capabilities import IDENTITY_MANAGE


router = APIRouter(prefix="/ttl-windows-agent/v1", tags=["TTL Windows Agent"])

_SETTINGS_ENTITLEMENT = "feature.administration.page.settings.access"
_AGENT_MANAGE = require_v2_capability_and_optional_mapped_entitlement(
    IDENTITY_MANAGE,
    _SETTINGS_ENTITLEMENT,
    "subdomain",
    "administration:settings",
)

_PAIRING_CODE_LIFETIME = timedelta(minutes=10)
_AGENT_TOKEN_PREFIX = "ttlwa_dev_"
_PAIRING_CODE_PREFIX = "ttlwa_"


class PairingCodeCreatePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(default="TTL Windows Agent", min_length=1, max_length=80)


class AgentRevokePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: StrictStr = Field(min_length=10, max_length=500)


class PairingRedeemPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pairing_code: StrictStr = Field(min_length=40, max_length=80)
    device_public_key_hex: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    agent_label: StrictStr = Field(min_length=1, max_length=80)
    agent_version: StrictStr = Field(min_length=1, max_length=32)
    platform: StrictStr = Field(pattern=r"^windows$")


class AgentHeartbeatPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: StrictInt = Field(ge=1, le=1)
    type: StrictStr = Field(pattern=r"^heartbeat$")
    message_id: UUID
    sequence: StrictInt = Field(ge=1, le=9_223_372_036_854_775_807)
    sent_at: datetime
    payload: dict[str, Any]

    def validated_health(self) -> dict[str, Any]:
        permitted = {
            "runtime_state",
            "agent_version",
            "provider_count",
            "installed_provider_count",
            "running_provider_count",
            "last_scan_at",
        }
        if set(self.payload) - permitted:
            raise ValueError("Heartbeat payload contains unrecognized fields.")
        state = self.payload.get("runtime_state")
        if state not in {"running", "degraded"}:
            raise ValueError("runtime_state is invalid.")
        version = self.payload.get("agent_version")
        if not isinstance(version, str) or not 1 <= len(version) <= 32:
            raise ValueError("agent_version is invalid.")

        counts: dict[str, int] = {}
        for key in ("provider_count", "installed_provider_count", "running_provider_count"):
            value = self.payload.get(key)
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 10:
                raise ValueError(f"{key} is invalid.")
            counts[key] = value
        last_scan_at = self.payload.get("last_scan_at")
        if last_scan_at is not None:
            if not isinstance(last_scan_at, str):
                raise ValueError("last_scan_at is invalid.")
            try:
                parsed = datetime.fromisoformat(last_scan_at.replace("Z", "+00:00"))
            except ValueError as exc:
                raise ValueError("last_scan_at is invalid.") from exc
            if parsed.tzinfo is None:
                raise ValueError("last_scan_at must include a timezone.")
            last_scan_at = parsed.astimezone(timezone.utc)
        return {
            "runtime_state": state,
            "agent_version": version,
            **counts,
            "last_scan_at": last_scan_at,
        }


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _require_agent_bearer(value: str | None) -> str:
    if not value:
        raise HTTPException(status_code=401, detail="Agent authorization required.")
    scheme, separator, credential = value.partition(" ")
    if not separator or scheme.casefold() != "bearer" or not credential.startswith(_AGENT_TOKEN_PREFIX):
        raise HTTPException(status_code=401, detail="Agent authorization required.")
    if not 40 <= len(credential) <= 160:
        raise HTTPException(status_code=401, detail="Agent authorization required.")
    return credential


def _function_not_installed(exc: SQLAlchemyError) -> HTTPException:
    # Do not expose SQL, connection strings, schema names, or database errors.
    return HTTPException(
        status_code=503,
        detail={"code": "ttl_windows_agent_database_contract_not_installed"},
    )


def _execute_scalar(db: Session, sql: str, parameters: dict[str, Any]) -> Any:
    return db.execute(text(sql), parameters).first()


@router.post("/workspaces/{workspace_id}/pairing-codes", status_code=201)
def create_agent_pairing_code(
    workspace_id: int,
    payload: PairingCodeCreatePayload,
    response: Response,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(_AGENT_MANAGE),
):
    if int(access.workspace_id) != int(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found.")

    raw_code = _PAIRING_CODE_PREFIX + secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires_at = now + _PAIRING_CODE_LIFETIME
    try:
        row = _execute_scalar(
            db,
            """
            SELECT pairing_code_id, expires_at
            FROM public.ttl_windows_agent_create_pairing_code_v1(
                :workspace_id, CAST(:code_hash AS char(64)), :code_prefix, :label, :expires_at
            )
            """,
            {
                "workspace_id": workspace_id,
                "code_hash": _sha256(raw_code),
                "code_prefix": raw_code[:12],
                "label": payload.label,
                "expires_at": expires_at,
            },
        )
        if row is None:
            db.rollback()
            raise HTTPException(status_code=503, detail={"code": "agent_pairing_unavailable"})
        db.commit()
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        raise _function_not_installed(exc) from exc

    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return {
        "pairing_code_id": str(row.pairing_code_id),
        "pairing_code": raw_code,
        "label": payload.label,
        "expires_at": row.expires_at.isoformat(),
        "shown_once": True,
    }


@router.get("/workspaces/{workspace_id}/agents")
def list_workspace_agents(
    workspace_id: int,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(_AGENT_MANAGE),
):
    if int(access.workspace_id) != int(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found.")
    try:
        rows = db.execute(
            text(
                """
                SELECT agent_id, agent_label, agent_version, platform,
                       agent_status, paired_at, last_seen_at, revoked_at,
                       last_runtime_state, last_provider_count,
                       last_installed_provider_count, last_running_provider_count
                FROM public.ttl_windows_agents_v2
                WHERE workspace_id = :workspace_id
                ORDER BY paired_at DESC, agent_id
                """
            ),
            {"workspace_id": workspace_id},
        ).mappings().all()
        return {"agents": [dict(row) for row in rows]}
    except SQLAlchemyError as exc:
        db.rollback()
        raise _function_not_installed(exc) from exc


@router.post("/workspaces/{workspace_id}/agents/{agent_id}/revoke")
def revoke_workspace_agent(
    workspace_id: int,
    agent_id: UUID,
    payload: AgentRevokePayload,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(_AGENT_MANAGE),
):
    if int(access.workspace_id) != int(workspace_id):
        raise HTTPException(status_code=404, detail="Agent not found.")
    try:
        row = _execute_scalar(
            db,
            """
            SELECT changed
            FROM public.ttl_windows_agent_revoke_v1(
                :workspace_id, :agent_id, :actor_user_id, :reason
            )
            """,
            {
                "workspace_id": workspace_id,
                "agent_id": str(agent_id),
                "actor_user_id": access.user_id,
                "reason": payload.reason,
            },
        )
        db.commit()
        return {"agent_id": str(agent_id), "revoked": bool(row.changed) if row else False}
    except SQLAlchemyError as exc:
        db.rollback()
        raise _function_not_installed(exc) from exc


@router.post("/pair", status_code=200)
def redeem_agent_pairing_code(
    payload: PairingRedeemPayload,
    response: Response,
    db: Session = Depends(get_db),
):
    raw_token = _AGENT_TOKEN_PREFIX + secrets.token_urlsafe(48)
    try:
        row = _execute_scalar(
            db,
            """
            SELECT agent_id, workspace_id, agent_label
            FROM public.ttl_windows_agent_redeem_pairing_code_v1(
                CAST(:code_hash AS char(64)), :device_public_key_hex, :agent_label,
                :agent_version, :platform, :token_prefix, CAST(:token_hash AS char(64))
            )
            """,
            {
                "code_hash": _sha256(payload.pairing_code),
                "device_public_key_hex": payload.device_public_key_hex,
                "agent_label": payload.agent_label,
                "agent_version": payload.agent_version,
                "platform": payload.platform,
                "token_prefix": raw_token[:16],
                "token_hash": _sha256(raw_token),
            },
        )
        if row is None:
            db.rollback()
            raise HTTPException(status_code=400, detail={"code": "pairing_code_invalid_or_expired"})
        db.commit()
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        raise _function_not_installed(exc) from exc

    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return {
        "agent_id": str(row.agent_id),
        "agent_token": raw_token,
        "workspace_id": int(row.workspace_id),
        "agent_label": row.agent_label,
        "paired_at": datetime.now(timezone.utc).isoformat(),
        "token_shown_once": True,
    }


@router.get("/agents/{agent_id}/challenge")
def issue_agent_stream_challenge(
    agent_id: UUID,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    token = _require_agent_bearer(request.headers.get("authorization"))
    nonce = secrets.token_urlsafe(32)
    try:
        row = _execute_scalar(
            db,
            """
            SELECT challenge_id, expires_at, last_sequence, agent_status
            FROM public.ttl_windows_agent_issue_challenge_v1(
                CAST(:token_hash AS char(64)), :agent_id, CAST(:nonce_hash AS char(64))
            )
            """,
            {
                "token_hash": _sha256(token),
                "agent_id": str(agent_id),
                "nonce_hash": _sha256(nonce),
            },
        )
        if row is None:
            db.rollback()
            raise HTTPException(status_code=401, detail="Agent authorization required.")
        if row.agent_status == "revoked":
            db.rollback()
            raise HTTPException(status_code=410, detail={"code": "agent_revoked"})
        if row.agent_status != "active" or row.challenge_id is None:
            db.rollback()
            raise HTTPException(status_code=401, detail="Agent authorization required.")
        db.commit()
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        raise _function_not_installed(exc) from exc

    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    result = {
        "challenge_id": str(row.challenge_id),
        "nonce": nonce,
        "expires_at": row.expires_at.isoformat(),
        "last_sequence": int(row.last_sequence or 0),
    }
    return result


async def _serve_agent_stream(
    websocket: WebSocket,
    agent_id: UUID,
    db: Session,
) -> None:
    """Handle one authenticated, heartbeat-only outbound Agent session."""
    try:
        token = _require_agent_bearer(websocket.headers.get("authorization"))
        challenge_id = str(UUID(websocket.headers.get("x-ttl-agent-challenge", "")))
        nonce = str(websocket.headers.get("x-ttl-agent-nonce", ""))
        signature_text = str(websocket.headers.get("x-ttl-agent-signature", ""))
        if not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", nonce):
            raise ValueError("Invalid challenge nonce.")
        signature_raw = base64.b64decode(
            signature_text + "=" * (-len(signature_text) % 4),
            altchars=b"-_",
            validate=True,
        )
        if len(signature_raw) != 64:
            raise ValueError("Invalid challenge signature length.")

        challenge = _execute_scalar(
            db,
            """
            SELECT public_key_hex
            FROM public.ttl_windows_agent_get_challenge_v1(
                CAST(:token_hash AS char(64)), :agent_id, :challenge_id, CAST(:nonce_hash AS char(64))
            )
            """,
            {
                "token_hash": _sha256(token),
                "agent_id": str(agent_id),
                "challenge_id": challenge_id,
                "nonce_hash": _sha256(nonce),
            },
        )
        if challenge is None:
            db.rollback()
            await websocket.close(code=4401, reason="Agent authentication failed")
            return

        consumed = _execute_scalar(
            db,
            """
            SELECT consumed
            FROM public.ttl_windows_agent_consume_challenge_v1(
                CAST(:token_hash AS char(64)), :agent_id, :challenge_id, CAST(:nonce_hash AS char(64))
            )
            """,
            {
                "token_hash": _sha256(token),
                "agent_id": str(agent_id),
                "challenge_id": challenge_id,
                "nonce_hash": _sha256(nonce),
            },
        )
        if consumed is None or not bool(consumed.consumed):
            db.rollback()
            await websocket.close(code=4409, reason="Agent challenge already used or expired")
            return
        db.commit()

        signed_message = (
            "ttl-agent-ws-v1\n"
            f"{agent_id}\n"
            f"{challenge_id}\n"
            f"{nonce}"
        ).encode("utf-8")
        try:
            Ed25519PublicKey.from_public_bytes(
                bytes.fromhex(challenge.public_key_hex)
            ).verify(signature_raw, signed_message)
        except (ValueError, InvalidSignature):
            db.rollback()
            await websocket.close(code=4401, reason="Agent signature invalid")
            return

    except (HTTPException, ValueError, TypeError, binascii.Error):
        db.rollback()
        await websocket.close(code=4401, reason="Agent authentication failed")
        return
    except SQLAlchemyError:
        db.rollback()
        await websocket.close(code=1011, reason="Agent stream unavailable")
        return

    await websocket.accept()
    await websocket.send_json({
        "schema_version": 1,
        "type": "session.ready",
        "heartbeat_interval_seconds": 15,
    })

    try:
        while True:
            try:
                raw = await websocket.receive_text()
            except RuntimeError:
                await websocket.close(code=4400, reason="Text heartbeat frames are required")
                return

            if len(raw.encode("utf-8")) > 16_384:
                await websocket.close(code=4400, reason="Message too large")
                return
            try:
                payload = AgentHeartbeatPayload.model_validate_json(raw)
                health = payload.validated_health()
                if payload.sent_at.tzinfo is None or payload.sent_at.utcoffset() is None:
                    raise ValueError("sent_at must include a timezone")
                now = datetime.now(timezone.utc)
                sent_at = payload.sent_at.astimezone(timezone.utc)
                if not now - timedelta(minutes=5) <= sent_at <= now + timedelta(minutes=2):
                    raise ValueError("sent_at is outside permitted clock skew")
            except (ValidationError, ValueError, TypeError):
                await websocket.close(code=4400, reason="Unsupported Agent message")
                return

            try:
                result = _execute_scalar(
                    db,
                    """
                    SELECT accepted, agent_revoked
                    FROM public.ttl_windows_agent_record_heartbeat_v1(
                        CAST(:token_hash AS char(64)), :message_id, :sequence, :sent_at,
                        :runtime_state, :agent_version, :provider_count,
                        :installed_provider_count, :running_provider_count, :last_scan_at
                    )
                    """,
                    {
                        "token_hash": _sha256(token),
                        "message_id": str(payload.message_id),
                        "sequence": payload.sequence,
                        "sent_at": sent_at,
                        **health,
                    },
                )
                if result is None or bool(result.agent_revoked):
                    db.rollback()
                    await websocket.close(code=4403, reason="Agent revoked")
                    return
                if not bool(result.accepted):
                    db.rollback()
                    await websocket.close(code=4409, reason="Stale or replayed Agent heartbeat")
                    return
                db.commit()
            except SQLAlchemyError:
                db.rollback()
                await websocket.close(code=1011, reason="Agent heartbeat could not be persisted")
                return

            await websocket.send_json({
                "schema_version": 1,
                "type": "heartbeat.ack",
                "sequence": payload.sequence,
            })
    except WebSocketDisconnect:
        return


@router.websocket("/agents/{agent_id}/stream")
async def agent_stream(
    websocket: WebSocket,
    agent_id: UUID,
    db: Session = Depends(get_db),
):
    """Close the database session on every handshake, rejection, and stream exit."""
    try:
        await _serve_agent_stream(websocket, agent_id, db)
    finally:
        try:
            db.rollback()
        except Exception:
            pass
        db.close()
