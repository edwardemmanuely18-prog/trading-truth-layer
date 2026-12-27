"""Authenticated TTL Windows Agent enrollment, inventory and command API.

The Agent command plane remains outbound-only. This router handles self-service
approval, read-only inventory, lifecycle, and bounded MT5 verify/acquire commands.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import secrets
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, ValidationError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from app.mt5_evidence_scope import MT5_EVIDENCE_CATEGORIES, apply_mt5_evidence_scope
from app.api.authorization_v2_deps import (
    V2WorkspaceAuthorization,
    require_v2_capability_and_optional_mapped_entitlement,
    require_v2_capability_and_optional_entitlement,
)
from app.core.db import get_db
from app.core.config import settings
from app.core.rls_context import set_rls_workspace_context
from app.services.provider_connections.enrollment_v2 import (
    ProviderEnrollmentError,
    provider_enrollment_service,
)
from app.services.authorization_v2.capabilities import IDENTITY_MANAGE, EVIDENCE_ACQUISITION_MANAGE
from app.services.provider_connections.desktop_agent_binding import (
    DesktopAgentBindingValidationError,
    build_desktop_agent_binding,
)


router = APIRouter(prefix="/ttl-windows-agent/v1", tags=["TTL Windows Agent"])

_SETTINGS_ENTITLEMENT = "feature.administration.page.settings.access"
_AGENT_MANAGE = require_v2_capability_and_optional_mapped_entitlement(
    IDENTITY_MANAGE,
    _SETTINGS_ENTITLEMENT,
    "subdomain",
    "administration:settings",
)
_DESKTOP_AGENT_MANAGE = require_v2_capability_and_optional_entitlement(
    EVIDENCE_ACQUISITION_MANAGE,
    "feature.evidence.acquisition.engine.desktop_trading",
)


_INTERNAL_VALIDATION_REPOSITORY = "edwardemmanuely18-prog/trading-truth-layer"
_INTERNAL_VALIDATION_ARTIFACT_NAME = "TTLWindowsAgent-14"
_INTERNAL_VALIDATION_SOURCE_SHA = "614a093314aa5354bf1f887af56df92fc42527d7"
_INTERNAL_VALIDATION_ARTIFACT_DIGEST = "sha256:92a6a4d5aa20a5598ad3c3ad0049222f562bc53177954a75cf14a77e1eb96810"


def _internal_validation_settings(workspace_id: int) -> tuple[str, str] | None:
    """Return the configured Actions artifact ID and token for the allowlisted workspace."""
    allowed_workspaces = {
        int(value.strip())
        for value in os.getenv("TTL_WINDOWS_AGENT_INTERNAL_VALIDATION_WORKSPACE_IDS", "").split(",")
        if value.strip().isdigit() and int(value.strip()) > 0
    }
    if workspace_id not in allowed_workspaces:
        return None
    artifact_id = os.getenv("TTL_WINDOWS_AGENT_INTERNAL_VALIDATION_ARTIFACT_ID", "").strip()
    token = os.getenv("TTL_GITHUB_ACTIONS_READ_TOKEN", "").strip()
    if not artifact_id.isdigit() or not token:
        return None
    return artifact_id, token


async def _get_internal_validation_artifact(
    artifact_id: str,
    token: str,
) -> dict[str, Any] | None:
    """Verify the expected immutable Actions artifact before advertising or streaming it."""
    url = (
        "https://api.github.com/repos/"
        f"{_INTERNAL_VALIDATION_REPOSITORY}/actions/artifacts/{artifact_id}"
    )
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=5.0)) as client:
            response = await client.get(url, headers=headers)
        if response.status_code != 200:
            return None
        artifact = response.json()
    except (httpx.HTTPError, ValueError):
        return None

    workflow_run = artifact.get("workflow_run") or {}
    if (
        artifact.get("name") != _INTERNAL_VALIDATION_ARTIFACT_NAME
        or artifact.get("expired") is not False
        or artifact.get("digest") != _INTERNAL_VALIDATION_ARTIFACT_DIGEST
        or str(workflow_run.get("head_sha") or "").lower() != _INTERNAL_VALIDATION_SOURCE_SHA
        or int(artifact.get("size_in_bytes") or 0) <= 0
    ):
        return None
    return artifact


@router.get("/workspaces/{workspace_id}/internal-validation/status")
async def get_internal_validation_download_status(
    workspace_id: int,
    response: Response,
    access: V2WorkspaceAuthorization = Depends(_AGENT_MANAGE),
):
    """Expose the unsigned internal installer only to authorized members of the test workspace."""
    if int(access.workspace_id) != int(workspace_id):
        raise HTTPException(status_code=404, detail="Windows Agent validation package not found.")
    configuration = _internal_validation_settings(workspace_id)
    if configuration is None:
        _no_store(response)
        return {"available": False}
    artifact_id, token = configuration
    artifact = await _get_internal_validation_artifact(artifact_id, token)
    _no_store(response)
    return {
        "available": artifact is not None,
        "version": "0.4.0",
        "commit": _INTERNAL_VALIDATION_SOURCE_SHA[:7],
    }


@router.get("/workspaces/{workspace_id}/internal-validation/download")
async def download_internal_validation_package(
    workspace_id: int,
    access: V2WorkspaceAuthorization = Depends(_AGENT_MANAGE),
):
    """Stream the unsigned test artifact after workspace, token and artifact-integrity checks."""
    if int(access.workspace_id) != int(workspace_id):
        raise HTTPException(status_code=404, detail="Windows Agent validation package not found.")
    configuration = _internal_validation_settings(workspace_id)
    if configuration is None:
        raise HTTPException(status_code=404, detail="Windows Agent validation package not found.")
    artifact_id, token = configuration
    artifact = await _get_internal_validation_artifact(artifact_id, token)
    if artifact is None:
        raise HTTPException(status_code=404, detail="The expected internal validation artifact is unavailable.")

    client = httpx.AsyncClient(
        follow_redirects=True,
        timeout=httpx.Timeout(180.0, connect=10.0),
    )
    download_url = (
        "https://api.github.com/repos/"
        f"{_INTERNAL_VALIDATION_REPOSITORY}/actions/artifacts/{artifact_id}/zip"
    )
    request = client.build_request(
        "GET",
        download_url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        upstream = await client.send(request, stream=True)
    except httpx.HTTPError as exc:
        await client.aclose()
        raise HTTPException(status_code=502, detail="The validation package could not be retrieved from GitHub.") from exc

    if upstream.status_code != 200:
        await upstream.aclose()
        await client.aclose()
        raise HTTPException(status_code=502, detail="GitHub did not return the validation package.")

    async def stream_artifact():
        try:
            async for chunk in upstream.aiter_bytes():
                yield chunk
        finally:
            await upstream.aclose()
            await client.aclose()

    headers = {
        "Content-Disposition": 'attachment; filename="TTLWindowsAgent-InternalValidation-0.4.0.zip"',
        "Cache-Control": "no-store, no-cache, must-revalidate, private",
        "Pragma": "no-cache",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    }
    content_length = upstream.headers.get("content-length")
    if content_length and content_length.isdigit():
        headers["Content-Length"] = content_length
    return StreamingResponse(stream_artifact(), media_type="application/zip", headers=headers)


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


class AgentProviderConnectorCreatePayload(BaseModel):
    """Agent-authenticated registration of one enrollment-specific public key."""

    model_config = ConfigDict(extra="forbid", strict=True)
    public_key: StrictStr = Field(min_length=80, max_length=4096)
    software_name: StrictStr = Field(min_length=1, max_length=96)
    software_version: StrictStr = Field(min_length=1, max_length=64)
    device_label: StrictStr = Field(min_length=1, max_length=128)



class DeviceAuthorizationStartPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    device_code_hash: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    user_code_hash: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    agent_token_prefix: StrictStr = Field(min_length=10, max_length=32, pattern=r"^ttlwa_dev_[A-Za-z0-9_-]{0,22}$")
    agent_token_hash: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    device_public_key_hex: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    agent_label: StrictStr = Field(min_length=1, max_length=80)
    agent_version: StrictStr = Field(min_length=1, max_length=32)
    platform: Literal["windows"]


class DeviceAuthorizationPollPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    device_code: StrictStr = Field(min_length=40, max_length=160)


class DeviceAuthorizationUserCodePayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    user_code: StrictStr = Field(min_length=10, max_length=16)


class AgentInventoryInstallation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    installation_id: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    display_name: StrictStr = Field(min_length=1, max_length=64)
    publisher: StrictStr | None = Field(default=None, max_length=32)
    display_version: StrictStr | None = Field(default=None, max_length=16)


class AgentInventoryAccount(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    account_ref: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    installation_ref: StrictStr | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    account_label: StrictStr = Field(pattern=r"^Account ••••[A-Za-z0-9]{0,4}$", max_length=32)
    broker_name: StrictStr | None = Field(default=None, max_length=64)
    server_name: StrictStr | None = Field(default=None, max_length=64)
    environment: Literal["demo", "live", "contest", "unknown"]
    currency: StrictStr | None = Field(default=None, max_length=8)
    connection_state: Literal["connected", "disconnected", "unknown"]
    source: StrictStr = Field(min_length=1, max_length=64)


class AgentProviderReadiness(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    status: Literal[
        "application_not_detected",
        "application_not_running",
        "native_session_attachment_required",
        "native_session_consent_required",
        "native_runtime_unavailable",
        "native_terminal_disconnected",
        "native_account_not_authorized",
        "native_session_attached",
        "ttl_bridge_pairing_required",
        "oauth_authorization_required",
        "oauth_authorization_managed_by_ttl",
        "sdk_authorization_required",
        "sdk_authorization_managed_by_ttl",
        "local_bridge_healthy",
        "local_bridge_auth_required",
        "local_bridge_unavailable",
        "local_bridge_listener_available",
        "dtc_listener_available",
        "dtc_listener_unavailable",
    ]
    reason_code: StrictStr = Field(pattern=r"^[a-z0-9_]{1,64}$")
    checked_at: datetime


class AgentInventoryProvider(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    provider_key: StrictStr
    display_name: StrictStr = Field(min_length=1, max_length=100)
    family: Literal["desktop"]
    integration_kind: Literal["native", "ttl_bridge", "oauth", "sdk"]
    status: Literal["not_detected", "installed", "running"]
    installation_count: StrictInt = Field(ge=0, le=25)
    running_instance_count: StrictInt = Field(ge=0, le=100)
    installations: list[AgentInventoryInstallation] = Field(max_length=5)
    readiness: AgentProviderReadiness | None = None
    accounts: list[AgentInventoryAccount] = Field(default_factory=list, max_length=20)


class AgentInventoryProjection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: StrictInt = Field(ge=1, le=1)
    platform: Literal["windows"]
    architecture: Literal["x86", "x64", "arm64", "unknown"]
    discovered_at: datetime
    providers: list[AgentInventoryProvider] = Field(min_length=10, max_length=10)


class AgentInventoryMessage(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: StrictInt = Field(ge=1, le=1)
    type: Literal["inventory.snapshot"]
    message_id: UUID
    sequence: StrictInt = Field(ge=1, le=9_223_372_036_854_775_807)
    sent_at: datetime
    payload: AgentInventoryProjection


_DESKTOP_AGENT_PROVIDER_KEYS = frozenset({
    "mt4", "mt5", "ctrader", "motivewave", "multicharts",
    "ninjatrader", "quantower", "sierra-chart", "tradestation",
    "trading-technologies",
})


def _normalize_user_code(value: str) -> str:
    normalized = re.sub(r"[\s\-‐‑‒–—]", "", str(value or "")).upper()
    if not re.fullmatch(r"[A-HJ-NP-Z2-9]{10}", normalized):
        raise HTTPException(status_code=422, detail={"code": "agent_user_code_invalid"})
    return normalized


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"


def _requester_hash(request: Request) -> str:
    # Store only an HMAC of the direct peer address; never persist/log raw IP.
    peer = request.client.host if request.client else "unknown"
    key = str(settings.SECRET_KEY).encode("utf-8")
    return hmac.new(key, peer.encode("utf-8"), hashlib.sha256).hexdigest()


def _validate_inventory_projection(value: AgentInventoryProjection) -> dict[str, Any]:
    providers = value.providers
    keys = [item.provider_key for item in providers]
    if len(set(keys)) != 10 or frozenset(keys) != _DESKTOP_AGENT_PROVIDER_KEYS:
        raise ValueError("Inventory must contain the ten registered Desktop providers exactly once.")
    normalized_providers = []
    discovered_at = value.discovered_at
    if discovered_at.tzinfo is None or discovered_at.utcoffset() is None:
        raise ValueError("Inventory discovery timestamp must include a timezone.")
    now = datetime.now(timezone.utc)
    discovered_at = discovered_at.astimezone(timezone.utc)
    if not now - timedelta(minutes=10) <= discovered_at <= now + timedelta(minutes=2):
        raise ValueError("Inventory discovery timestamp is outside permitted clock skew.")

    for item in providers:
        if len(item.installations) > item.installation_count:
            raise ValueError("Inventory contains more installation records than the reported installation count.")
        installation_ids = [record.installation_id for record in item.installations]
        if len(installation_ids) != len(set(installation_ids)):
            raise ValueError("Inventory contains duplicate installation identifiers.")
        if item.status == "not_detected" and (item.installation_count or item.running_instance_count):
            raise ValueError("Not-detected provider cannot contain installation or running counts.")
        if item.status == "installed" and (item.installation_count < 1 or item.running_instance_count):
            raise ValueError("Installed provider status is inconsistent with its counts.")
        if item.status == "running" and item.running_instance_count < 1:
            raise ValueError("Running provider must report at least one running instance.")

        account_refs = [account.account_ref for account in item.accounts]
        if len(account_refs) != len(set(account_refs)):
            raise ValueError("Inventory contains duplicate provider account references.")
        for account in item.accounts:
            if account.installation_ref is not None and account.installation_ref not in installation_ids:
                raise ValueError("Provider account references an unknown installation.")
        normalized = item.model_dump(mode="json")
        if item.readiness is not None:
            checked_at = item.readiness.checked_at
            if checked_at.tzinfo is None or checked_at.utcoffset() is None:
                raise ValueError("Provider readiness timestamp must include a timezone.")
            checked_at = checked_at.astimezone(timezone.utc)
            if not now - timedelta(minutes=10) <= checked_at <= now + timedelta(minutes=2):
                raise ValueError("Provider readiness timestamp is outside permitted clock skew.")
            normalized["readiness"]["checked_at"] = checked_at.isoformat().replace("+00:00", "Z")
        normalized_providers.append(normalized)
    return {
        "schema_version": 1,
        "platform": "windows",
        "architecture": value.architecture,
        "discovered_at": discovered_at.isoformat().replace("+00:00", "Z"),
        "providers": normalized_providers,
    }




class MT5AgentCommandCreatePayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    installation_id: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    account_ref: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    inventory_sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    environment: Literal["demo", "live"]
    evidence_categories: list[StrictStr] = Field(min_length=1, max_length=15)
    history_days: StrictInt = Field(default=30, ge=1, le=90)
    provider_connection_id: StrictStr | None = Field(default=None, min_length=1, max_length=200)


class AgentCommandResultPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    result: dict[str, Any]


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



@router.post("/device-authorizations", status_code=201)
def begin_device_authorization(
    payload: DeviceAuthorizationStartPayload,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    try:
        row = _execute_scalar(
            db,
            """
            SELECT authorization_id, expires_at, rate_limited
            FROM public.ttl_windows_agent_begin_device_authorization_v1(
                CAST(:device_code_hash AS char(64)),
                CAST(:user_code_hash AS char(64)),
                CAST(:requester_hash AS char(64)),
                :token_prefix,
                CAST(:token_hash AS char(64)),
                :public_key_hex,
                :agent_label,
                :agent_version,
                :platform,
                :expires_at
            )
            """,
            {
                "device_code_hash": payload.device_code_hash,
                "user_code_hash": payload.user_code_hash,
                "requester_hash": _requester_hash(request),
                "token_prefix": payload.agent_token_prefix,
                "token_hash": payload.agent_token_hash,
                "public_key_hex": payload.device_public_key_hex,
                "agent_label": payload.agent_label,
                "agent_version": payload.agent_version,
                "platform": payload.platform,
                "expires_at": now + _PAIRING_CODE_LIFETIME,
            },
        )
        if row is None:
            db.rollback()
            raise HTTPException(status_code=503, detail={"code": "agent_device_authorization_unavailable"})
        if bool(row.rate_limited):
            db.commit()
            raise HTTPException(status_code=429, detail={"code": "agent_enrollment_rate_limited"})
        db.commit()
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        raise _function_not_installed(exc) from exc
    _no_store(response)
    return {
        "authorization_id": str(row.authorization_id),
        "expires_at": row.expires_at.isoformat(),
        "verification_uri": "https://www.tradingtruthlayer.com",
        "instructions": "Open Provider Connections, choose a Desktop provider, and enter the code shown by this Windows Agent.",
    }


@router.post("/device-authorizations/poll")
def poll_device_authorization(
    payload: DeviceAuthorizationPollPayload,
    response: Response,
    db: Session = Depends(get_db),
):
    try:
        row = _execute_scalar(
            db,
            """
            SELECT authorization_status, agent_id, workspace_id, agent_label
            FROM public.ttl_windows_agent_poll_device_authorization_v1(
                CAST(:device_code_hash AS char(64))
            )
            """,
            {"device_code_hash": _sha256(payload.device_code)},
        )
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise _function_not_installed(exc) from exc
    _no_store(response)
    if row is None:
        return {"status": "invalid"}
    result = {"status": str(row.authorization_status)}
    if row.agent_id is not None:
        result["agent_id"] = str(row.agent_id)
        result["workspace_id"] = int(row.workspace_id)
        result["agent_label"] = str(row.agent_label)
    return result


@router.post("/workspaces/{workspace_id}/device-authorizations/lookup")
def lookup_device_authorization(
    workspace_id: int,
    payload: DeviceAuthorizationUserCodePayload,
    response: Response,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(_DESKTOP_AGENT_MANAGE),
):
    if int(access.workspace_id) != int(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found.")
    user_code_hash = _sha256(_normalize_user_code(payload.user_code))
    try:
        row = _execute_scalar(
            db,
            """
            SELECT rate_limited, authorization_id, agent_label, agent_version,
                   platform, public_key_fingerprint, authorization_status, expires_at
            FROM public.ttl_windows_agent_lookup_device_authorization_v1(
                :workspace_id, :user_id, CAST(:user_code_hash AS char(64))
            )
            """,
            {"workspace_id": workspace_id, "user_id": access.user_id, "user_code_hash": user_code_hash},
        )
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise _function_not_installed(exc) from exc
    if row is not None and bool(row.rate_limited):
        raise HTTPException(status_code=429, detail={"code": "agent_code_lookup_rate_limited"})
    if row is None or row.authorization_id is None:
        raise HTTPException(status_code=404, detail={"code": "agent_code_invalid_or_expired"})
    _no_store(response)
    return {
        "authorization_id": str(row.authorization_id),
        "agent_label": str(row.agent_label),
        "agent_version": str(row.agent_version),
        "platform": str(row.platform),
        "public_key_fingerprint": str(row.public_key_fingerprint),
        "status": str(row.authorization_status),
        "expires_at": row.expires_at.isoformat(),
    }


@router.post("/workspaces/{workspace_id}/device-authorizations/approve")
def approve_device_authorization(
    workspace_id: int,
    payload: DeviceAuthorizationUserCodePayload,
    response: Response,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(_DESKTOP_AGENT_MANAGE),
):
    if int(access.workspace_id) != int(workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found.")
    user_code_hash = _sha256(_normalize_user_code(payload.user_code))
    try:
        row = _execute_scalar(
            db,
            """
            SELECT rate_limited, changed, agent_id, agent_label
            FROM public.ttl_windows_agent_approve_device_authorization_v1(
                :workspace_id, :user_id, CAST(:user_code_hash AS char(64))
            )
            """,
            {"workspace_id": workspace_id, "user_id": access.user_id, "user_code_hash": user_code_hash},
        )
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise _function_not_installed(exc) from exc
    if row is not None and bool(row.rate_limited):
        raise HTTPException(status_code=429, detail={"code": "agent_approval_rate_limited"})
    if row is None or row.agent_id is None:
        raise HTTPException(status_code=404, detail={"code": "agent_code_invalid_expired_or_already_used"})
    _no_store(response)
    return {"approved": True, "agent_id": str(row.agent_id), "agent_label": str(row.agent_label)}


@router.get("/workspaces/{workspace_id}/agents/{agent_id}/inventory")
def get_workspace_agent_inventory(
    workspace_id: int,
    agent_id: UUID,
    response: Response,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(_DESKTOP_AGENT_MANAGE),
):
    if int(access.workspace_id) != int(workspace_id):
        raise HTTPException(status_code=404, detail="Agent inventory not found.")
    try:
        row = db.execute(
            text(
                """
                SELECT inventory_sha256, collected_at, received_at, inventory_payload
                FROM public.ttl_windows_agent_inventory_v2
                WHERE workspace_id=:workspace_id AND agent_id=:agent_id
                """
            ),
            {"workspace_id": workspace_id, "agent_id": str(agent_id)},
        ).mappings().first()
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise _function_not_installed(exc) from exc
    _no_store(response)
    if row is None:
        return {"available": False, "inventory": None}
    return {
        "available": True,
        "inventory_sha256": str(row["inventory_sha256"]).strip(),
        "collected_at": row["collected_at"].isoformat(),
        "received_at": row["received_at"].isoformat(),
        "inventory": dict(row["inventory_payload"]),
    }


_MT5_EVIDENCE_CATEGORIES = MT5_EVIDENCE_CATEGORIES


def _mt5_command_selection(
    *, workspace_id: int, agent_id: UUID, payload: MT5AgentCommandCreatePayload,
    db: Session, user_id: int,
) -> dict[str, Any]:
    row = db.execute(
        text(
            """
            SELECT a.agent_id,a.agent_label,a.agent_status,a.last_seen_at,
                   i.inventory_sha256,i.collected_at,i.received_at,i.inventory_payload
            FROM public.ttl_windows_agents_v2 a
            JOIN public.ttl_windows_agent_inventory_v2 i
              ON i.workspace_id=a.workspace_id AND i.agent_id=a.agent_id
            WHERE a.workspace_id=:workspace_id AND a.agent_id=:agent_id
            """
        ),
        {"workspace_id": workspace_id, "agent_id": str(agent_id)},
    ).mappings().first()
    if row is None:
        raise HTTPException(status_code=409, detail={"code": "desktop_agent_inventory_unavailable", "message": "The approved computer has no current inventory snapshot."})
    try:
        binding = build_desktop_agent_binding(
            connection_provider="MetaTrader 5",
            connection_environment=payload.environment,
            agent_row=row,
            inventory_row=row,
            installation_id=payload.installation_id,
            account_ref=payload.account_ref,
            expected_inventory_sha256=payload.inventory_sha256,
            bound_by_user_id=int(user_id),
        )
    except DesktopAgentBindingValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc)}) from exc

    readiness = binding.get("provider_readiness") or {}
    account = binding.get("account") or {}
    if account.get("environment") != payload.environment:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "mt5_environment_not_verified",
                "message": "The selected MT5 account environment does not exactly match the requested Demo/Live connection.",
            },
        )
    if readiness.get("status") != "native_session_attached" or account.get("connection_state") != "connected":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "mt5_native_session_not_ready",
                "message": "MT5 is installed, but the Agent has not confirmed an explicitly consented, connected terminal session and the selected account. Enable local read-only discovery, keep MT5 open and reload the Agent snapshot.",
                "readiness": readiness.get("status", "unknown"),
            },
        )
    categories = list(dict.fromkeys(payload.evidence_categories))
    if not categories or set(categories) - _MT5_EVIDENCE_CATEGORIES:
        raise HTTPException(status_code=422, detail={"code": "mt5_evidence_scope_invalid", "message": "The MT5 evidence selection contains unsupported categories."})
    return {
        "provider_key": "mt5",
        "installation_id": payload.installation_id,
        "account_ref": payload.account_ref,
        "inventory_sha256": payload.inventory_sha256,
        "environment": payload.environment,
        "evidence_categories": categories,
        "history_days": int(payload.history_days),
    }


@router.post("/workspaces/{workspace_id}/agents/{agent_id}/mt5-commands/{operation}", status_code=202)
def enqueue_workspace_mt5_agent_command(
    workspace_id: int,
    agent_id: UUID,
    operation: Literal["verify", "acquire"],
    payload: MT5AgentCommandCreatePayload,
    response: Response,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(_DESKTOP_AGENT_MANAGE),
):
    """Enqueue one consent-gated MT5 verify/acquire operation for a selected Agent."""
    if int(access.workspace_id) != int(workspace_id):
        raise HTTPException(status_code=404, detail="Agent command not found.")
    if operation == "verify" and payload.provider_connection_id is not None:
        raise HTTPException(status_code=422, detail="A pre-create MT5 verification cannot reference a Provider Connection.")
    if operation == "acquire" and payload.provider_connection_id is None:
        raise HTTPException(status_code=422, detail="An MT5 acquisition command requires a Provider Connection.")
    command_payload = _mt5_command_selection(
        workspace_id=workspace_id, agent_id=agent_id, payload=payload,
        db=db, user_id=int(access.user_id),
    )
    if operation == "acquire":
        from app.api.acquisition_entitlement import (
            MT5_WINDOWS_AGENT_ADAPTER_KEY,
            ensure_acquisition_adapter_access,
        )

        ensure_acquisition_adapter_access(
            db,
            workspace_id=int(workspace_id),
            engine_key="desktop_trading",
            provider_code="mt5",
            adapter_key=MT5_WINDOWS_AGENT_ADAPTER_KEY,
        )

        from app.services.provider_connections.service import provider_connections_service
        from app.services.provider_source_context.service import provider_source_context_service
        connection = provider_connections_service.persistence.get_for_workspace_readonly_in_session(
            db,
            workspace_id=int(workspace_id),
            connection_id=str(payload.provider_connection_id),
        )
        if connection is None or str(connection.provider).strip().lower() not in {"metatrader 5", "metatrader5", "mt5"}:
            raise HTTPException(status_code=404, detail="MT5 Provider Connection not found.")
        if str(getattr(connection.environment, "value", connection.environment)).lower() != payload.environment:
            raise HTTPException(status_code=409, detail={"code": "mt5_connection_environment_mismatch", "message": "The command environment does not match the persisted Provider Connection."})
        active_binding = provider_source_context_service.get_connection_binding(
            workspace_id=int(workspace_id),
            provider_connection_id=str(payload.provider_connection_id),
            db_session=db,
        )
        authorization = active_binding.get("authorization") if isinstance(active_binding, dict) else None
        saved_binding = authorization.get("desktop_agent_binding") if isinstance(authorization, dict) else None
        if not isinstance(saved_binding, dict) or (
            str((saved_binding.get("agent") or {}).get("agent_id")) != str(agent_id)
            or str((saved_binding.get("installation") or {}).get("installation_id")) != payload.installation_id
            or str((saved_binding.get("account") or {}).get("account_ref")) != payload.account_ref
        ):
            raise HTTPException(status_code=409, detail={"code": "mt5_agent_binding_mismatch", "message": "The command selection does not match the active Provider Source Context Agent binding."})

    command_type = "mt5.verify" if operation == "verify" else "mt5.acquire"
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
    try:
        row = _execute_scalar(
            db,
            """
            SELECT command_id,command_status,expires_at
            FROM public.ttl_windows_agent_enqueue_command_v1(
              :workspace_id,:agent_id,:provider_connection_id,:command_type,CAST(:command_payload AS jsonb),:expires_at
            )
            """,
            {
                "workspace_id": int(workspace_id),
                "agent_id": str(agent_id),
                "provider_connection_id": payload.provider_connection_id,
                "command_type": command_type,
                "command_payload": json.dumps(command_payload, sort_keys=True, separators=(",", ":")),
                "expires_at": expires_at,
            },
        )
        if row is None:
            db.rollback()
            raise HTTPException(status_code=503, detail={"code": "mt5_agent_command_unavailable"})
        if operation == "acquire":
            from app.services.provider_connections.models import ConnectionStatus
            connection.status = ConnectionStatus.SYNCHRONIZING
            connection.connected = False
            connection.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
            provider_connections_service.persistence.update_in_session(db, connection)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        raise _function_not_installed(exc) from exc
    _no_store(response)
    return {
        "command_id": str(row.command_id),
        "command_type": command_type,
        "status": str(row.command_status),
        "expires_at": row.expires_at.isoformat(),
        "agent_id": str(agent_id),
    }


@router.get("/workspaces/{workspace_id}/agents/{agent_id}/mt5-commands/{command_id}")
def get_workspace_mt5_agent_command_status(
    workspace_id: int,
    agent_id: UUID,
    command_id: UUID,
    response: Response,
    db: Session = Depends(get_db),
    access: V2WorkspaceAuthorization = Depends(_DESKTOP_AGENT_MANAGE),
):
    if int(access.workspace_id) != int(workspace_id):
        raise HTTPException(status_code=404, detail="Agent command not found.")
    try:
        row = _execute_scalar(
            db,
            """
            SELECT command_status,command_type,created_at,completed_at,result_payload,error_code,provider_connection_id
            FROM public.ttl_windows_agent_get_command_status_v1(:workspace_id,:user_id,:agent_id,:command_id)
            """,
            {"workspace_id": int(workspace_id), "user_id": int(access.user_id), "agent_id": str(agent_id), "command_id": str(command_id)},
        )
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise _function_not_installed(exc) from exc
    _no_store(response)
    if row is None:
        raise HTTPException(status_code=404, detail="Agent command not found.")
    if str(row.command_type) == "mt5.acquire" and str(row.command_status) == "expired":
        from app.services.provider_connections.service import provider_connections_service
        from app.services.provider_connections.models import ConnectionStatus, ConnectionHealth
        # command_id is not the Provider Connection id; resolve the connection
        # through the audited command row rather than guessing from its UUID.
        command_connection = getattr(row, "provider_connection_id", None)
        if command_connection:
            connection = provider_connections_service.persistence.get(str(command_connection), workspace_id=int(workspace_id))
            if connection is not None:
                connection.connected = False
                connection.verified = False
                if connection.status == ConnectionStatus.SYNCHRONIZING:
                    connection.statistics.synchronization_count += 1
                    connection.statistics.failed_synchronizations += 1
                    connection.statistics.last_synchronization = datetime.now(timezone.utc).replace(tzinfo=None)
                connection.status = ConnectionStatus.DISCONNECTED
                connection.health = ConnectionHealth.WARNING
                provider_connections_service.persistence.update(connection)
    result = row.result_payload if isinstance(row.result_payload, dict) else {}
    safe_result = {
        key: result.get(key)
        for key in (
            "success", "operation", "verified", "account_ref", "account_label",
            "broker_name", "server_name", "environment", "currency", "terminal_version",
            "checks", "evidence_bytes", "evidence_sha256", "ingestion_summary",
        )
        if key in result
    }
    return {
        "command_id": str(command_id),
        "command_type": str(row.command_type),
        "status": str(row.command_status),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "completed_at": row.completed_at.isoformat() if row.completed_at else None,
        "error_code": row.error_code,
        "result": safe_result or None,
    }


@router.get("/agents/{agent_id}/commands/next")
def get_next_agent_command(
    agent_id: UUID,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    token = _require_agent_bearer(request.headers.get("authorization"))
    try:
        row = _execute_scalar(
            db,
            """
            SELECT command_id,workspace_id,provider_connection_id,command_type,command_payload,expires_at
            FROM public.ttl_windows_agent_claim_command_v1(CAST(:token_hash AS char(64)),:agent_id)
            """,
            {"token_hash": _sha256(token), "agent_id": str(agent_id)},
        )
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise _function_not_installed(exc) from exc
    _no_store(response)
    if row is None:
        return {"command": None}
    return {
        "command": {
            "command_id": str(row.command_id),
            "workspace_id": int(row.workspace_id),
            "provider_connection_id": row.provider_connection_id,
            "command_type": str(row.command_type),
            "payload": dict(row.command_payload),
            "expires_at": row.expires_at.isoformat(),
        }
    }


def _reject_sensitive_mt5_result(value: Any, *, account_ref: str) -> None:
    forbidden = {
        "password", "passwd", "secret", "access_token", "refresh_token", "api_key", "token",
        "terminal_path", "executable_path", "data_path", "config_path",
        "installation_directory", "commondata_path", "commondata_directory", "common_path",
        "process_id", "pid",
    }
    account_keys = {"login", "broker_account_id", "account_id", "account_number", "accountid", "accountnumber", "user_id"}
    if isinstance(value, dict):
        for key, item in value.items():
            normalized = str(key).casefold()
            if normalized in forbidden:
                raise HTTPException(status_code=422, detail={"code": "mt5_agent_result_contains_sensitive_field"})
            if normalized in account_keys and item not in (None, account_ref):
                raise HTTPException(status_code=422, detail={"code": "mt5_agent_result_contains_raw_account_identity"})
            _reject_sensitive_mt5_result(item, account_ref=account_ref)
    elif isinstance(value, list):
        for item in value:
            _reject_sensitive_mt5_result(item, account_ref=account_ref)


def _ingest_mt5_agent_evidence(
    *,
    db: Session,
    workspace_id: int,
    provider_connection_id: str,
    command_payload: dict[str, Any],
    result: dict[str, Any],
    agent_id: str,
) -> dict[str, Any]:
    """Translate Agent-native MT5 payload through the canonical Desktop -> UEA path."""
    evidence_payload = result.get("evidence_payload")
    if not isinstance(evidence_payload, dict):
        raise HTTPException(status_code=422, detail={"code": "mt5_agent_evidence_payload_missing"})
    account_ref = str(command_payload.get("account_ref") or "")
    _reject_sensitive_mt5_result(evidence_payload, account_ref=account_ref)
    connection_context = evidence_payload.get("connection_context")
    if not isinstance(connection_context, dict) or connection_context.get("account_ref") != account_ref:
        raise HTTPException(status_code=422, detail={"code": "mt5_agent_evidence_account_mismatch"})
    account = evidence_payload.get("account")
    categories = set(command_payload.get("evidence_categories") or [])
    if "account" in categories:
        if (
            not isinstance(account, dict)
            or account.get("login") != account_ref
            or account.get("broker_account_id") != account_ref
        ):
            raise HTTPException(status_code=422, detail={"code": "mt5_agent_evidence_account_mismatch"})
    elif account is not None:
        raise HTTPException(status_code=422, detail={"code": "mt5_agent_unselected_account_evidence"})
    canonical = json.dumps(evidence_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    expected_hash = str(result.get("evidence_sha256") or "")
    if not re.fullmatch(r"[0-9a-f]{64}", expected_hash) or not hmac.compare_digest(hashlib.sha256(canonical).hexdigest(), expected_hash):
        raise HTTPException(status_code=422, detail={"code": "mt5_agent_evidence_hash_mismatch"})

    from app.services.provider_connections.service import provider_connections_service
    from app.services.provider_source_context.service import provider_source_context_service
    from app.services.evidence_acquisition.desktop_trading_engine.translators import DesktopTranslator
    from app.services.evidence_acquisition.desktop_trading_engine.validators import validate_package
    from app.services.evidence_acquisition.desktop_trading_engine.raw_evidence_adapter import DesktopPackageRawEvidenceAdapter
    from app.services.universal_evidence_adapter.synchronization.synchronizer import UniversalEvidenceSynchronizer

    connection = provider_connections_service.persistence.get_for_workspace_readonly_in_session(
        db,
        workspace_id=int(workspace_id),
        connection_id=str(provider_connection_id),
    )
    if connection is None or str(connection.provider).strip().lower() not in {"metatrader 5", "metatrader5", "mt5"}:
        raise HTTPException(status_code=404, detail="MT5 Provider Connection not found.")
    active_binding = provider_source_context_service.get_connection_binding(
        workspace_id=int(workspace_id),
        provider_connection_id=str(provider_connection_id),
        db_session=db,
    )
    authorization = active_binding.get("authorization") if isinstance(active_binding, dict) else None
    saved_binding = authorization.get("desktop_agent_binding") if isinstance(authorization, dict) else None
    if not isinstance(saved_binding, dict):
        raise HTTPException(status_code=409, detail={"code": "mt5_agent_binding_missing"})
    saved_agent = saved_binding.get("agent") or {}
    saved_installation = saved_binding.get("installation") or {}
    saved_account = saved_binding.get("account") or {}
    stored_categories = list((connection.configuration or {}).get("evidence_categories") or [])
    if (
        str(saved_agent.get("agent_id")) != str(agent_id)
        or saved_installation.get("installation_id") != command_payload.get("installation_id")
        or saved_account.get("account_ref") != account_ref
        or stored_categories != list(command_payload.get("evidence_categories") or [])
        or str(getattr(connection.environment, "value", connection.environment)).lower() != str(command_payload.get("environment") or "").lower()
    ):
        raise HTTPException(status_code=409, detail={"code": "mt5_agent_binding_changed"})

    context = provider_source_context_service.get_for_provider_connection(
        workspace_id=int(workspace_id),
        provider_connection_id=str(provider_connection_id),
        db_session=db,
    )
    if context is None:
        raise HTTPException(
            status_code=409,
            detail={"code": "mt5_provider_source_context_missing"},
        )
    psc_id = str(context.psc_id)
    if str(active_binding.get("psc_id") or "") != psc_id:
        raise HTTPException(
            status_code=409,
            detail={"code": "mt5_agent_binding_context_mismatch"},
        )
    package = apply_mt5_evidence_scope(
        DesktopTranslator().translate(evidence_payload), categories
    )
    validate_package(package)
    raw_evidence = DesktopPackageRawEvidenceAdapter().adapt(
        package, workspace_id=int(workspace_id), provider_source_context_id=str(psc_id)
    )
    synchronizer = UniversalEvidenceSynchronizer()
    sync_result = synchronizer.synchronize_batch(raw_evidence)
    metrics = getattr(sync_result, "metrics", None)
    registered = int(getattr(metrics, "registered", 0) or 0)
    duplicates = int(getattr(metrics, "duplicates", 0) or 0)
    failed = int(getattr(metrics, "failed", 0) or 0)
    if failed > 0 or (registered + duplicates) < len(raw_evidence):
        raise HTTPException(status_code=502, detail={"code": "mt5_evidence_registration_incomplete"})

    from app.services.provider_connections.models import ConnectionStatus, ConnectionHealth
    connection.connected = True
    connection.verified = True
    completed_at = datetime.now(timezone.utc).replace(tzinfo=None)
    connection.status = ConnectionStatus.CONNECTED
    connection.health = ConnectionHealth.HEALTHY
    connection.connected = True
    connection.verified = True
    connection.statistics.synchronization_count += 1
    connection.statistics.successful_synchronizations += 1
    connection.statistics.evidence_packages += 1
    connection.statistics.last_synchronization = completed_at
    connection.updated_at = completed_at
    provider_connections_service.persistence.update_in_session(db, connection)
    return {
        "synchronization_id": str(getattr(sync_result, "synchronization_id", "")),
        "raw_evidence_count": len(raw_evidence),
        "registered": registered,
        "duplicates": duplicates,
        "failed": failed,
        "provider_source_context_id": str(psc_id),
    }


@router.post("/agents/{agent_id}/commands/{command_id}/result")
def submit_agent_command_result(
    agent_id: UUID,
    command_id: UUID,
    payload: AgentCommandResultPayload,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    token = _require_agent_bearer(request.headers.get("authorization"))
    result = dict(payload.result)
    raw_result = json.dumps(result, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(raw_result) > 3_670_016 or not isinstance(result.get("success"), bool):
        raise HTTPException(status_code=413, detail={"code": "agent_command_result_too_large_or_invalid"})

    try:
        command = _execute_scalar(
            db,
            """
            SELECT command_status,command_type,workspace_id,provider_connection_id,command_payload,expires_at
            FROM public.ttl_windows_agent_get_claimed_command_v1(CAST(:token_hash AS char(64)),:agent_id,:command_id)
            """,
            {"token_hash": _sha256(token), "agent_id": str(agent_id), "command_id": str(command_id)},
        )
        if command is None:
            db.rollback()
            raise HTTPException(status_code=404, detail={"code": "agent_command_not_found_or_claimed"})
        if command.command_status in {"completed", "failed"}:
            db.commit()
            _no_store(response)
            return {"accepted": True, "already_completed": True, "status": str(command.command_status)}
        command_payload = dict(command.command_payload)
        expected_operation = "verify" if command.command_type == "mt5.verify" else "acquire"
        if (
            result.get("operation") != expected_operation
            or result.get("account_ref") != command_payload.get("account_ref")
            or (
                result.get("success") is True
                and result.get("environment") != command_payload.get("environment")
            )
        ):
            db.rollback()
            raise HTTPException(status_code=422, detail={"code": "agent_command_result_contract_mismatch"})
        _reject_sensitive_mt5_result(result, account_ref=str(command_payload.get("account_ref") or ""))
        if result.get("success") is True and result.get("verified") is not True:
            db.rollback()
            raise HTTPException(status_code=422, detail={"code": "mt5_agent_verification_not_confirmed"})
        if result.get("success") is True and not re.fullmatch(r"Account ••••[A-Za-z0-9]{0,4}", str(result.get("account_label") or "")):
            db.rollback()
            raise HTTPException(status_code=422, detail={"code": "mt5_agent_account_label_invalid"})
        if command.command_type == "mt5.acquire":
            from app.core.rls_context import verified_agent_command_workspace_rls_scope
            from app.services.provider_connections.service import provider_connections_service
            from app.services.provider_connections.models import ConnectionStatus, ConnectionHealth

            with verified_agent_command_workspace_rls_scope(
                db,
                workspace_id=int(command.workspace_id),
            ):
                if result.get("success") is True:
                    ingestion = _ingest_mt5_agent_evidence(
                        db=db,
                        workspace_id=int(command.workspace_id),
                        provider_connection_id=str(command.provider_connection_id or ""),
                        command_payload=command_payload,
                        result=result,
                        agent_id=str(agent_id),
                    )
                    result.pop("evidence_payload", None)
                    result["ingestion_summary"] = ingestion
                else:
                    connection = provider_connections_service.persistence.get_for_workspace_readonly_in_session(
                        db,
                        workspace_id=int(command.workspace_id),
                        connection_id=str(command.provider_connection_id or ""),
                    )
                    if connection is not None:
                        connection.connected = False
                        connection.verified = False
                        failed_at = datetime.now(timezone.utc).replace(tzinfo=None)
                        connection.statistics.synchronization_count += 1
                        connection.statistics.failed_synchronizations += 1
                        connection.statistics.last_synchronization = failed_at
                        connection.status = ConnectionStatus.DISCONNECTED
                        connection.health = ConnectionHealth.ERROR
                        connection.updated_at = failed_at
                        provider_connections_service.persistence.update_in_session(db, connection)
        elif command.command_type == "mt5.verify":
            result.pop("evidence_payload", None)
        result_hash = hashlib.sha256(json.dumps(result, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()
        completed = _execute_scalar(
            db,
            """
            SELECT accepted,already_completed,command_type,workspace_id,provider_connection_id
            FROM public.ttl_windows_agent_complete_command_v1(
              CAST(:token_hash AS char(64)),:agent_id,:command_id,:success,CAST(:result_payload AS jsonb),CAST(:result_sha256 AS char(64)),:error_code
            )
            """,
            {
                "token_hash": _sha256(token), "agent_id": str(agent_id), "command_id": str(command_id),
                "success": bool(result.get("success")),
                "result_payload": json.dumps(result, sort_keys=True, separators=(",", ":"), ensure_ascii=False),
                "result_sha256": result_hash,
                "error_code": str(result.get("error_code") or "mt5_agent_operation_failed")[:96] if not result.get("success") else None,
            },
        )
        if completed is None or not bool(completed.accepted):
            db.rollback()
            raise HTTPException(status_code=409, detail={"code": "agent_command_result_not_accepted"})
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        raise _function_not_installed(exc) from exc
    except Exception as exc:
        db.rollback()
        _LOGGER.exception("MT5 Agent result processing failed: agent_id=%s command_id=%s error_type=%s", str(agent_id), str(command_id), type(exc).__name__)
        raise HTTPException(status_code=502, detail={"code": "mt5_agent_result_processing_failed"}) from exc
    _no_store(response)
    return {"accepted": True, "already_completed": bool(completed.already_completed), "status": "completed" if result.get("success") else "failed"}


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
    """Handle one authenticated, heartbeat and inventory-only outbound Agent session."""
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

            if len(raw.encode("utf-8")) > 32_768:
                await websocket.close(code=4400, reason="Message too large")
                return
            try:
                decoded = json.loads(raw)
                message_type = decoded.get("type") if isinstance(decoded, dict) else None
                if message_type == "heartbeat":
                    payload = AgentHeartbeatPayload.model_validate_json(raw)
                    health = payload.validated_health()
                    if payload.sent_at.tzinfo is None or payload.sent_at.utcoffset() is None:
                        raise ValueError("sent_at must include a timezone")
                    now = datetime.now(timezone.utc)
                    sent_at = payload.sent_at.astimezone(timezone.utc)
                    if not now - timedelta(minutes=5) <= sent_at <= now + timedelta(minutes=2):
                        raise ValueError("sent_at is outside permitted clock skew")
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
                    ack_type = "heartbeat.ack"
                    ack_sequence = payload.sequence
                elif message_type == "inventory.snapshot":
                    inventory_message = AgentInventoryMessage.model_validate_json(raw)
                    inventory_payload = _validate_inventory_projection(inventory_message.payload)
                    sent_at = inventory_message.sent_at.astimezone(timezone.utc)
                    if inventory_message.sent_at.tzinfo is None or inventory_message.sent_at.utcoffset() is None:
                        raise ValueError("sent_at must include a timezone")
                    now = datetime.now(timezone.utc)
                    if not now - timedelta(minutes=5) <= sent_at <= now + timedelta(minutes=2):
                        raise ValueError("sent_at is outside permitted clock skew")
                    canonical = json.dumps(inventory_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
                    inventory_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
                    try:
                        result = _execute_scalar(
                            db,
                            """
                            SELECT accepted, agent_revoked
                            FROM public.ttl_windows_agent_record_inventory_v1(
                                CAST(:token_hash AS char(64)), :agent_id, :message_id, :sequence,
                                :sent_at, CAST(:inventory_sha256 AS char(64)), CAST(:inventory_payload AS jsonb)
                            )
                            """,
                            {
                                "token_hash": _sha256(token),
                                "agent_id": str(agent_id),
                                "message_id": str(inventory_message.message_id),
                                "sequence": inventory_message.sequence,
                                "sent_at": sent_at,
                                "inventory_sha256": inventory_hash,
                                "inventory_payload": canonical,
                            },
                        )
                        if result is None or bool(result.agent_revoked):
                            db.rollback()
                            await websocket.close(code=4403, reason="Agent revoked")
                            return
                        if not bool(result.accepted):
                            db.rollback()
                            await websocket.close(code=4409, reason="Stale or replayed Agent inventory")
                            return
                        db.commit()
                    except SQLAlchemyError:
                        db.rollback()
                        await websocket.close(code=1011, reason="Agent inventory could not be persisted")
                        return
                    ack_type = "inventory.ack"
                    ack_sequence = inventory_message.sequence
                else:
                    raise ValueError("Unsupported Agent message type.")
            except (json.JSONDecodeError, ValidationError, ValueError, TypeError):
                await websocket.close(code=4400, reason="Unsupported Agent message")
                return

            await websocket.send_json({
                "schema_version": 1,
                "type": ack_type,
                "sequence": ack_sequence,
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


@router.post(
    "/agents/{agent_id}/provider-enrollments/{enrollment_id}/connector",
    status_code=201,
)
def register_agent_provider_enrollment_connector(
    agent_id: UUID,
    enrollment_id: UUID,
    payload: AgentProviderConnectorCreatePayload,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    """Register one enrollment-specific connector key from its already-paired Agent.

    The Agent bearer is never reused as a provider connector token. It proves
    the registered Agent identity; the workspace user and enrollment owner are
    then verified before TTL stores the new public key and issues a one-time
    Ed25519 pairing challenge.
    """
    if not bool(getattr(settings, "PROVIDER_ENROLLMENT_ENABLED", False)):
        raise HTTPException(
            status_code=503,
            detail={"code": "provider_enrollment_v2_not_enabled"},
        )

    token = _require_agent_bearer(request.headers.get("authorization"))
    token_hash = _sha256(token)
    try:
        agent = _execute_scalar(
            db,
            """
            SELECT workspace_id, created_by_user_id, agent_label, agent_version
              FROM public.ttl_windows_agent_authenticate_provider_enrollment_v1(
                    CAST(:agent_id AS uuid),
                    CAST(:token_hash AS char(64))
              )
            """,
            {"agent_id": str(agent_id), "token_hash": token_hash},
        )
        if agent is None:
            db.rollback()
            raise HTTPException(
                status_code=401,
                detail={"code": "agent_credential_invalid_or_workspace_access_revoked"},
                headers={"WWW-Authenticate": "Bearer"},
            )

        workspace_id = int(agent.workspace_id)
        owner_user_id = int(agent.created_by_user_id)
        if workspace_id <= 0 or owner_user_id <= 0:
            db.rollback()
            raise HTTPException(status_code=401, detail={"code": "agent_identity_invalid"})

        # The SECDEF verifier above binds the bearer to the exact active Agent
        # row and confirms its creator is still an active workspace member.
        # Only then may this request establish a human workspace RLS context.
        set_rls_workspace_context(
            db,
            user_id=owner_user_id,
            workspace_id=workspace_id,
        )
        result = provider_enrollment_service.attach_connector(
            db,
            workspace_id=workspace_id,
            enrollment_id=str(enrollment_id),
            user_id=owner_user_id,
            public_key=payload.public_key,
            software_name=payload.software_name,
            software_version=payload.software_version,
            device_label=payload.device_label,
        )
        db.commit()
        _no_store(response)
        return result
    except HTTPException:
        db.rollback()
        raise
    except ProviderEnrollmentError as exc:
        db.rollback()
        raise HTTPException(
            status_code=int(exc.http_status),
            detail={"code": exc.code, "message": exc.message},
        ) from None
    except SQLAlchemyError as exc:
        db.rollback()
        raise _function_not_installed(exc) from exc
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail={"code": "agent_provider_connector_registration_unavailable"},
        ) from None



@router.get("/agents/{agent_id}/provider-enrollments")
def list_agent_provider_enrollments(
    agent_id: UUID,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    """Return only connector-capable enrollments owned by the paired Agent creator."""
    if not bool(getattr(settings, "PROVIDER_ENROLLMENT_ENABLED", False)):
        raise HTTPException(status_code=503, detail={"code": "provider_enrollment_v2_not_enabled"})

    token = _require_agent_bearer(request.headers.get("authorization"))
    try:
        agent = _execute_scalar(
            db,
            """
            SELECT workspace_id, created_by_user_id
              FROM public.ttl_windows_agent_authenticate_provider_enrollment_v1(
                    CAST(:agent_id AS uuid),
                    CAST(:token_hash AS char(64))
              )
            """,
            {"agent_id": str(agent_id), "token_hash": _sha256(token)},
        )
        if agent is None:
            raise HTTPException(
                status_code=401,
                detail={"code": "agent_credential_invalid_or_workspace_access_revoked"},
                headers={"WWW-Authenticate": "Bearer"},
            )

        workspace_id = int(agent.workspace_id)
        owner_user_id = int(agent.created_by_user_id)
        if workspace_id <= 0 or owner_user_id <= 0:
            raise HTTPException(status_code=401, detail={"code": "agent_identity_invalid"})

        set_rls_workspace_context(db, user_id=owner_user_id, workspace_id=workspace_id)
        enrollments = provider_enrollment_service.list_agent_connector_enrollments(
            db,
            workspace_id=workspace_id,
            user_id=owner_user_id,
            limit=50,
        )
        _no_store(response)
        return {"schema_version": 1, "workspace_id": workspace_id, "enrollments": enrollments}
    except HTTPException:
        db.rollback()
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        raise _function_not_installed(exc) from exc
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail={"code": "agent_provider_enrollment_discovery_unavailable"},
        ) from None


# Mount only the Windows Agent endpoints required by the MT5 live path. The
# generic Provider Enrollment connector endpoints remain deliberately excluded
# until their separate certification/release gate is approved.
_MT5_LIVE_AGENT_ENDPOINTS = frozenset({
    "begin_device_authorization",
    "poll_device_authorization",
    "lookup_device_authorization",
    "approve_device_authorization",
    "get_workspace_agent_inventory",
    "enqueue_workspace_mt5_agent_command",
    "get_workspace_mt5_agent_command_status",
    "get_next_agent_command",
    "submit_agent_command_result",
    "create_agent_pairing_code",
    "list_workspace_agents",
    "revoke_workspace_agent",
    "redeem_agent_pairing_code",
    "issue_agent_stream_challenge",
    "agent_stream",
})
mt5_live_router = APIRouter(tags=["TTL Windows Agent MT5"])
mt5_live_router.routes.extend(
    route for route in router.routes
    if getattr(route, "name", "") in _MT5_LIVE_AGENT_ENDPOINTS
)
