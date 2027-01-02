"""
Trading Truth Layer (TTL)
Provider Connections API
Canonical API for the institutional
Provider Connections domain.
"""


from __future__ import annotations

import logging
import hmac
import re
import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from app.api.workspace_rls_scope import with_workspace_rls_context
from app.api.route_policy_dependencies import require_route_policy
from app.api.authorization_v2_deps import require_v2_capability_and_optional_entitlement, require_v2_optional_mapped_entitlement
from app.api.acquisition_entitlement import (
    ensure_acquisition_adapter_access,
    ensure_acquisition_engine_entitlement,
    entitlements_v2_enabled,
    is_acquisition_engine_entitled,
    normalize_engine_key,
    normalize_provider_code,
)
from app.services.authorization_v2.capabilities import EVIDENCE_ACQUISITION_READ, EVIDENCE_ACQUISITION_MANAGE
from app.services.entitlements_v2.contracts import EntitlementError
from typing import Any
from fastapi import APIRouter
from fastapi import Body
from fastapi import Depends
from fastapi import HTTPException
from fastapi import Header
from fastapi import Request
from fastapi.responses import JSONResponse, Response

from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import (
    get_current_user,
    require_workspace_member as _check_workspace_member,
    require_workspace_operator_or_owner as _check_workspace_operator,
)
from app.core.db import get_db
from app.core.config import settings
from app.models.user import User

from app.services.provider_connections.service import (
    ProviderConnectionsService,
    provider_connections_service,
)
from app.services.provider_connections.validation_evidence import (
    register_successful_provider_connection_validation,
)
from app.services.provider_connections.notifications import (
    publish_provider_connection_sync_notification,
)
from app.services.provider_connections.provider_dependencies import (
    ProviderDependencyUnavailable,
)
from app.services.provider_connections.credential_references import CredentialReferenceError
from app.services.provider_connections.desktop_agent_binding import (
    DesktopAgentBindingValidationError,
    build_desktop_agent_binding,
)
from app.services.provider_connections.enrollment_v2 import (
    ProviderEnrollmentError,
    provider_catalog,
    provider_enrollment_service,
)
from app.services.provider_connections.ctrader_oauth_authorization import (
    CTraderOAuthAuthorizationError,
    oauth_state_cookie_name,
)
from app.services.provider_connections.ctrader_enrollment import (
    ctrader_enrollment_adapter,
)
from app.services.provider_connections.native_connector_enrollment import (
    native_connector_enrollment_adapter,
)
from app.services.provider_connections.ctrader_token_lifecycle import (
    CTraderTokenLifecycleError,
    CTraderReauthorizationRequired,
    CTraderTokenRefreshUnavailable,
    DEFAULT_EXPIRES_IN_SECONDS,
)
from app.services.evidence_acquisition.desktop_trading_engine.adapters.ctrader_adapter import (
    CTraderAuthorizationError,
    CTraderSdkUnavailableError,
)
from app.services.evidence_acquisition.desktop_trading_engine.adapters.mt5_adapter import (
    MT5RuntimeUnavailableError,
)
from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges.mt5_bridge import MT5BridgeError

from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges.mt4_bridge import MT4BridgeError
from app.services.evidence_acquisition.provider_identity import (
    AmbiguousProviderIdentityError,
    TransportIdentity,
    resolve_provider_identity,
)
from app.services.evidence_acquisition.provider_runtime_capability import (
    evaluate_provider_runtime_readiness,
)
from app.services.evidence_acquisition.desktop_trading_engine.exceptions import SynchronizationError

from app.services.provider_connections.models import (
    DesktopConnectionCreateResponse,
    ProviderConnectionDetailResponse,
    DesktopConnectionVerificationResponse,
)


# ============================================================================
# Router
# ============================================================================


class CTraderOAuthTokenBootstrapRequest(BaseModel):
    """One-time secure bootstrap for an existing cTrader connection."""

    access_token: SecretStr = Field(min_length=1)
    refresh_token: SecretStr = Field(min_length=1)
    expires_in: int = Field(default=DEFAULT_EXPIRES_IN_SECONDS, ge=1, le=2_700_000)

class CTraderOAuthCompletionRequest(BaseModel):
    """Short-lived provider callback code and signed state; never logs secrets."""

    code: SecretStr = Field(min_length=1, max_length=4096)
    state: SecretStr = Field(min_length=1, max_length=4096)


class CTraderOAuthAccountSelectionRequest(BaseModel):
    ctid_trader_account_id: str = Field(min_length=1, max_length=40, pattern=r"^[0-9]+$")


class CTraderEnrollmentOAuthCompletionRequest(BaseModel):
    """Short-lived cTrader authorization code and enrollment-bound state."""

    code: SecretStr = Field(min_length=1, max_length=4096)
    state: SecretStr = Field(min_length=1, max_length=4096)


class CTraderEnrollmentAccountSelectionRequest(BaseModel):
    snapshot_id: str = Field(min_length=36, max_length=36)
    revision: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")
    account_ref: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")


class ProviderEnrollmentAccountSelectionRequest(BaseModel):
    """Human selection from a current direct-provider or native-connector snapshot."""

    snapshot_id: str = Field(min_length=36, max_length=36)
    revision: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")
    account_ref: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")


class NativeConnectorSyncIngestionRequest(BaseModel):
    """Workspace-authorized ingestion pointer to a completed connector command."""

    enrollment_id: str = Field(min_length=36, max_length=36)
    connector_id: str = Field(min_length=36, max_length=36)
    command_id: str = Field(min_length=36, max_length=36)


class ProviderEnrollmentCreateRequest(BaseModel):
    """Credential-free request to begin a temporary workspace enrollment."""

    provider_key: str = Field(min_length=2, max_length=64)
    connection_name: str = Field(min_length=1, max_length=160)
    environment: str = Field(min_length=3, max_length=16)
    synchronization_profile: str = Field(min_length=3, max_length=64)
    evidence_categories: list[str] = Field(min_length=1, max_length=20)
    metadata: dict[str, Any] = Field(default_factory=dict)




class DesktopAgentBindingRequest(BaseModel):
    """Opaque selection from the latest approved Windows Agent inventory."""

    agent_id: UUID
    installation_id: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")
    account_ref: str | None = Field(default=None, min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")
    inventory_sha256: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")
    replace_existing: bool = False

_LOGGER = logging.getLogger(__name__)


def _record_provider_sync_notification(
    db: Session,
    *,
    workspace_id: int,
    connection_id: str,
    connection_context: dict[str, Any],
    result: Any,
    operation_id: str,
    failed: bool = False,
) -> None:
    """Best-effort publication after the Provider Connections outcome is known."""
    try:
        notification_result = publish_provider_connection_sync_notification(
            db,
            workspace_id=int(workspace_id),
            connection_id=str(connection_id),
            provider=str(connection_context.get("provider") or "broker"),
            engine=str(connection_context.get("engine") or "unknown"),
            result=result,
            failed=failed,
            operation_id=operation_id,
        )
        db.commit()
        _LOGGER.info(
            "Provider synchronization notification processed: workspace_id=%s event_type=%s result=%s",
            int(workspace_id),
            notification_result.source_event_type,
            notification_result.enqueue_result.result_code,
        )
    except Exception:
        db.rollback()
        _LOGGER.exception(
            "Provider synchronization outcome recorded but Notifications V2 publication failed: workspace_id=%s connection_id=%s",
            int(workspace_id),
            str(connection_id),
        )


# Workspace access guards
def _require_workspace_member(
    workspace_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> None:
    """Authenticate every provider-connection request and enforce membership."""
    _check_workspace_member(workspace_id, current_user, db)


def _require_workspace_operator(
    workspace_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> None:
    """Restrict connection changes and source I/O to workspace operators/owners."""
    _check_workspace_operator(workspace_id, current_user, db)

_PROVIDER_CONNECTIONS_PAGE = require_v2_capability_and_optional_entitlement(
    EVIDENCE_ACQUISITION_READ, "feature.evidence.acquisition.provider_connections.access"
)
_DESKTOP_ENGINE_MANAGE = require_v2_capability_and_optional_entitlement(
    EVIDENCE_ACQUISITION_MANAGE, "feature.evidence.acquisition.engine.desktop_trading"
)
_GATEWAY_ENGINE_MANAGE = require_v2_capability_and_optional_entitlement(
    EVIDENCE_ACQUISITION_MANAGE, "feature.evidence.acquisition.engine.gateway"
)
_FINANCIAL_ENGINE_MANAGE = require_v2_capability_and_optional_entitlement(
    EVIDENCE_ACQUISITION_MANAGE, "feature.evidence.acquisition.engine.financial"
)
_STANDARD_CONNECTORS_MANAGE = require_v2_optional_mapped_entitlement(
    "feature.evidence.acquisition.standard_connectors",
    "operation",
    "provider_connections.standard_connector.create",
)

router = APIRouter(
    prefix="/workspaces/{workspace_id}/provider-connections",
    tags=["Provider Connections"],
    dependencies=[Depends(_require_workspace_member), Depends(_PROVIDER_CONNECTIONS_PAGE)],
)


def _connection_engine_key(connection: dict[str, Any]) -> str | None:
    return normalize_engine_key(connection.get("engine"))


def _validate_new_provider_identity(provider: str, *, engine_key: str) -> None:
    """Reject unknown, cross-engine and transport-only identities for new connections.

    Transport profiles remain usable by internal Gateway adapter composition,
    but they are not broker/provider identities and cannot own a workspace
    ProviderConnection. Historical rows are read using their persisted engine
    context and are intentionally not rewritten here.
    """
    try:
        identity = resolve_provider_identity(provider, engine_hint=engine_key)
    except AmbiguousProviderIdentityError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "provider_identity_ambiguous", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "provider_identity_invalid", "message": str(exc)},
        ) from exc

    if identity is None:
        try:
            unscoped_identity = resolve_provider_identity(provider)
        except AmbiguousProviderIdentityError:
            unscoped_identity = None
        if (
            unscoped_identity is not None
            and not isinstance(unscoped_identity, TransportIdentity)
            and unscoped_identity.engine_id != engine_key
        ):
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "provider_engine_mismatch",
                    "message": "The selected provider belongs to a different acquisition engine.",
                },
            )
        raise HTTPException(
            status_code=422,
            detail={
                "code": "provider_identity_unknown",
                "message": "The selected provider is not present in the TTL canonical identity contract for this engine.",
            },
        )
    if isinstance(identity, TransportIdentity):
        raise HTTPException(
            status_code=422,
            detail={
                "code": "provider_identity_is_transport",
                "message": (
                    f"{identity.display_name} is a Gateway transport profile, not a provider. "
                    "Select the provider that owns the connection instead."
                ),
            },
        )
    if identity.engine_id != engine_key:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "provider_engine_mismatch",
                "message": "The selected provider does not belong to the requested acquisition engine.",
            },
        )
    if identity.provider_id in {
        "ibkr_desktop_legacy",
        "trading_technologies_desktop_legacy",
        "bank",
    }:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "provider_legacy_identity_not_enrollable",
                "message": (
                    f"{identity.display_name} is retained for historical identity compatibility "
                    "and cannot be used to create a new provider connection."
                ),
            },
        )
    if identity.maturity == "planned":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "provider_implementation_pending",
                "message": (
                    f"{identity.display_name} is registered in the TTL roadmap, "
                    "but its provider integration has not reached connection-ready implementation."
                ),
            },
        )

    readiness = evaluate_provider_runtime_readiness(
        provider,
        engine_hint=engine_key,
    )
    if not readiness.get("new_connection_eligible", False):
        readiness_state = str(readiness.get("readiness_state") or "unknown")
        raise HTTPException(
            status_code=409,
            detail={
                "code": "provider_adapter_not_ready",
                "message": (
                    f"{identity.display_name} cannot be newly connected: "
                    f"adapter readiness is '{readiness_state}'."
                ),
                "readiness": readiness,
            },
        )


def _filtered_connections(service: ProviderConnectionsService, db: Session, workspace_id: int) -> list[dict[str, Any]]:
    rows = service.workspace_connections_readonly(workspace_id, db=db)
    if not entitlements_v2_enabled():
        return rows

    # Resolve each engine grant once per request, not once per connection row.
    # Adapter validation remains an operational gate for mutations and source I/O.
    entitled_by_engine = {
        engine_key: is_acquisition_engine_entitled(
            db, workspace_id=workspace_id, engine_key=engine_key
        )
        for engine_key in sorted({
            _connection_engine_key(row)
            for row in rows
            if _connection_engine_key(row)
        })
    }
    return [
        row for row in rows
        if entitled_by_engine.get(_connection_engine_key(row) or "", False)
    ]


def _connection_evidence_package_count(connections: list[dict[str, Any]]) -> int:
    """Sum persisted evidence-package counters from the read-only projection."""
    total = 0
    for connection in connections:
        value = connection.get("evidence_packages", 0)
        if isinstance(value, bool):
            continue
        try:
            count = int(value or 0)
        except (TypeError, ValueError):
            continue
        if count > 0:
            total += count
    return total


def _configured_provider_type_count(connections: list[dict[str, Any]]) -> int:
    """Count distinct provider types represented by persisted connection rows.

    This is a configuration/visibility metric, not an operational adapter
    readiness metric. Adapter readiness remains separately reported by
    available_acquisition_providers and enforced for operational actions.
    """
    provider_types: set[str] = set()
    for connection in connections:
        provider_code = normalize_provider_code(connection.get("provider"), engine_key=connection.get("engine"))
        if provider_code:
            provider_types.add(provider_code)
    return len(provider_types)


def _ensure_connection_read_access(
    db: Session,
    workspace_id: int,
    service: ProviderConnectionsService,
    connection_id: str,
) -> dict[str, Any]:
    """Allow reading a persisted connection with its engine grant alone."""
    connection = service.get_connection(
        workspace_id=workspace_id,
        connection_id=connection_id,
        db=db,
    )
    engine_key = _connection_engine_key(connection)
    if not engine_key:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "acquisition_connection_engine_unknown",
                "message": "The persisted provider connection has no recognized engine.",
            },
        )
    if entitlements_v2_enabled() and not is_acquisition_engine_entitled(
        db,
        workspace_id=workspace_id,
        engine_key=engine_key,
    ):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "acquisition_engine_entitlement_denied",
                "message": "The workspace does not have an effective entitlement for this connection engine.",
            },
        )
    return connection


def _ensure_connection_engine_entitlement(
    db: Session,
    workspace_id: int,
    service: ProviderConnectionsService,
    connection_id: str,
) -> dict[str, Any]:
    """Require the workspace engine grant for connection lifecycle actions.

    Verification and credential onboarding must be reachable before adapter
    certification; synchronization/acquisition uses the strict helper below.
    """
    connection = service.get_connection(
        workspace_id=workspace_id,
        connection_id=connection_id,
        db=db,
    )
    engine_key = _connection_engine_key(connection)
    if not engine_key:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "acquisition_connection_engine_unknown",
                "message": "The persisted provider connection has no recognized engine.",
            },
        )
    ensure_acquisition_engine_entitlement(
        db,
        workspace_id=workspace_id,
        engine_key=engine_key,
        provider_code=connection.get("provider"),
    )
    return connection


def _ensure_connection_engine(
    db: Session,
    workspace_id: int,
    service: ProviderConnectionsService,
    connection_id: str,
) -> dict[str, Any]:
    """Require the full certified-adapter gate before acquisition/sync."""
    connection = service.get_connection(
        workspace_id=workspace_id,
        connection_id=connection_id,
        db=db,
    )
    engine_key = _connection_engine_key(connection)
    if not engine_key:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "acquisition_connection_engine_unknown",
                "message": "The persisted provider connection has no recognized engine.",
            },
        )
    provider_code = connection.get("provider")
    normalized_provider = normalize_provider_code(provider_code, engine_key=engine_key)
    # Bind the native MT4 synchronization path to its certified source-attested
    # adapter key. Do not rely on provider-candidate discovery when the provider
    # has a single canonical native adapter and exact commercial mapping.
    adapter_key = (
        "mt4_adapter"
        if engine_key == "desktop_trading" and normalized_provider == "mt4"
        else "mt5_adapter"
        if engine_key == "desktop_trading" and normalized_provider == "mt5"
        else None
    )
    ensure_acquisition_adapter_access(
        db,
        workspace_id=workspace_id,
        engine_key=engine_key,
        provider_code=provider_code,
        adapter_key=adapter_key,
    )
    return connection


# ============================================================================
# Request Models
# ============================================================================

class DesktopConnectionRequest(BaseModel):
    provider: str
    connection_name: str
    environment: str
    synchronization_profile: str
    evidence_categories: list[str]
    # Use a server-side secret reference for new MT5 connections. The legacy
    # credentials field stays available for non-MT5 provider compatibility.
    credentials: dict[str, Any] = Field(default_factory=dict)
    credential_reference: str | None = None


class FinancialConnectionRequest(BaseModel):
    """
    Provider-neutral Financial connection request.
    Provider secrets are resolved from a server-side credential reference.
    The API never returns credential material.
    """
    provider: str
    connection_name: str
    environment: str
    synchronization_profile: str = "institutional"
    evidence_categories: list[str] = Field(default_factory=list)
    credentials: dict[str, Any] = Field(default_factory=dict)
    credential_reference: str | None = None



class GatewayConnectionRequest(BaseModel):
    """
    Canonical request contract shared by Gateway test/create operations.
    Provider secrets are resolved by the service from a server-side reference.
    """
    provider: str
    connection_name: str
    environment: str
    synchronization_profile: str
    evidence_categories: list[str] = Field(default_factory=list)
    credentials: dict[str, Any] = Field(default_factory=dict)
    credential_reference: str | None = None



def get_provider_connections_service(
) -> ProviderConnectionsService:
    """
    Canonical Provider Connections Service.
    """
    return provider_connections_service


# ============================================================================
# Overview
# ============================================================================
@router.get(
    "/overview",
    summary="Provider Connections Overview",
)

@with_workspace_rls_context
def overview(
    workspace_id: int,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
    db: Session = Depends(get_db),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.overview.read")),
):

    visible_connections = _filtered_connections(service, db, workspace_id)
    return service.overview(workspace_id, connections=visible_connections)


# ============================================================================
# Engines
# ============================================================================
@router.get(
    "/engines",
    summary="Provider Connection Engines",
)

@with_workspace_rls_context
def engines(
    workspace_id: int,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
    db: Session = Depends(get_db),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.engines.read")),
):

    readonly_connections = service.workspace_connections_readonly(workspace_id, db=db)
    rows = service.engines(workspace_id, connections=readonly_connections)
    if not entitlements_v2_enabled():
        return rows
    visible = []
    for row in rows:
        engine_key = normalize_engine_key(row.get("engine") or row.get("id") or row.get("name"))
        if not engine_key:
            continue
        if not is_acquisition_engine_entitled(
            db, workspace_id=workspace_id, engine_key=engine_key
        ):
            continue
        visible.append(row)
    return visible


# ============================================================================
# Connections
# ============================================================================
@router.get(
    "/connections",
    summary="Provider Connections",
)

@with_workspace_rls_context
def connections(
    workspace_id: int,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
    db: Session = Depends(get_db),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.connections.read")),
):

    return _filtered_connections(service, db, workspace_id)


# ============================================================================
# Activity
# ============================================================================

@router.get(
    "/activity",
    summary="Provider Connection Activity",
)

@with_workspace_rls_context
def activity(
    workspace_id: int,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
    db: Session = Depends(get_db),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.activity.read")),
):

    rows = _filtered_connections(service, db, workspace_id)
    return {
        "total": len(rows),
        "connected": sum(bool(row.get("connected")) for row in rows),
        "disconnected": sum(not bool(row.get("connected")) for row in rows),
        "failed": sum(str(row.get("status") or "").lower() == "failed" for row in rows),
        "synchronizing": sum(str(row.get("status") or "").lower() == "synchronizing" for row in rows),
    }


# ============================================================================
# Provider Enrollment V2 — common temporary enrollment control plane
# ============================================================================

def _require_provider_enrollment_enabled() -> None:
    if not bool(getattr(settings, "PROVIDER_ENROLLMENT_ENABLED", False)):
        raise HTTPException(
            status_code=503,
            detail={
                "code": "provider_enrollment_v2_not_enabled",
                "message": "Provider Enrollment V2 is not enabled for this deployment.",
            },
        )


def _provider_enrollment_error(exc: ProviderEnrollmentError) -> HTTPException:
    return HTTPException(
        status_code=int(exc.http_status),
        detail={"code": exc.code, "message": exc.message},
    )


@router.get(
    "/enrollments/catalog",
    dependencies=[
        Depends(_require_workspace_member),
        Depends(_DESKTOP_ENGINE_MANAGE),
    ],
    summary="Get Provider Enrollment V2 provider capabilities",
)
@with_workspace_rls_context
def get_provider_enrollment_catalog(
    workspace_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.verify.manage")),
):
    _require_provider_enrollment_enabled()
    try:
        ensure_acquisition_engine_entitlement(
            db,
            workspace_id=int(workspace_id),
            engine_key="desktop_trading",
        )
        return {"providers": provider_catalog()}
    except EntitlementError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from None


@router.post(
    "/enrollments",
    dependencies=[
        Depends(_require_workspace_operator),
        Depends(_DESKTOP_ENGINE_MANAGE),
    ],
    summary="Create a temporary Provider Enrollment V2 record",
    status_code=201,
)
@with_workspace_rls_context
def create_provider_enrollment(
    workspace_id: int,
    enrollment_request: ProviderEnrollmentCreateRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=8, max_length=128),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.verify.manage")),
):
    _require_provider_enrollment_enabled()
    try:
        ensure_acquisition_engine_entitlement(
            db,
            workspace_id=int(workspace_id),
            engine_key="desktop_trading",
            provider_code=enrollment_request.provider_key,
        )
        result = provider_enrollment_service.create_enrollment(
            db,
            workspace_id=int(workspace_id),
            user_id=int(current_user.id),
            provider_key=enrollment_request.provider_key,
            connection_name=enrollment_request.connection_name,
            environment=enrollment_request.environment,
            synchronization_profile=enrollment_request.synchronization_profile,
            evidence_categories=enrollment_request.evidence_categories,
            idempotency_key=idempotency_key,
            metadata=enrollment_request.metadata,
        )
        db.commit()
        return result
    except ProviderEnrollmentError as exc:
        db.rollback()
        raise _provider_enrollment_error(exc) from None
    except EntitlementError as exc:
        db.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from None
    except Exception:
        db.rollback()
        raise


@router.get(
    "/enrollments",
    dependencies=[
        Depends(_require_workspace_operator),
        Depends(_DESKTOP_ENGINE_MANAGE),
    ],
    summary="List temporary Provider Enrollment V2 records",
)
@with_workspace_rls_context
def list_provider_enrollments(
    workspace_id: int,
    limit: int = 50,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.verify.manage")),
):
    _require_provider_enrollment_enabled()
    bounded_limit = max(1, min(int(limit), 100))
    try:
        results = provider_enrollment_service.list_enrollments(
            db,
            workspace_id=int(workspace_id),
            limit=bounded_limit,
        )
        return {"enrollments": results}
    except ProviderEnrollmentError as exc:
        raise _provider_enrollment_error(exc) from None


@router.get(
    "/enrollments/{enrollment_id}",
    dependencies=[
        Depends(_require_workspace_operator),
        Depends(_DESKTOP_ENGINE_MANAGE),
    ],
    summary="Get one temporary Provider Enrollment V2 record",
)
@with_workspace_rls_context
def get_provider_enrollment(
    workspace_id: int,
    enrollment_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.verify.manage")),
):
    _require_provider_enrollment_enabled()
    try:
        return provider_enrollment_service.get_enrollment(
            db,
            workspace_id=int(workspace_id),
            enrollment_id=str(enrollment_id),
        )
    except ProviderEnrollmentError as exc:
        raise _provider_enrollment_error(exc) from None


@router.post(
    "/enrollments/{enrollment_id}/cancel",
    dependencies=[
        Depends(_require_workspace_operator),
        Depends(_DESKTOP_ENGINE_MANAGE),
    ],
    summary="Cancel a temporary Provider Enrollment V2 record",
)
@with_workspace_rls_context
def cancel_provider_enrollment(
    workspace_id: int,
    enrollment_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.verify.manage")),
):
    _require_provider_enrollment_enabled()
    try:
        result = provider_enrollment_service.cancel_enrollment(
            db,
            workspace_id=int(workspace_id),
            user_id=int(current_user.id),
            enrollment_id=str(enrollment_id),
        )
        db.commit()
        return result
    except ProviderEnrollmentError as exc:
        db.rollback()
        raise _provider_enrollment_error(exc) from None
    except Exception:
        db.rollback()
        raise




# ============================================================================



# cTrader Provider Enrollment V2 OAuth and account binding
# ============================================================================

def _require_ctrader_enrollment_context(
    db: Session,
    *,
    workspace_id: int,
    enrollment_id: str,
) -> None:
    enrollment = provider_enrollment_service.get_enrollment(
        db,
        workspace_id=int(workspace_id),
        enrollment_id=str(enrollment_id),
    )
    if enrollment.get("provider_key") != "ctrader":
        raise HTTPException(
            status_code=422,
            detail={"code": "provider_mismatch", "message": "This enrollment is not a cTrader enrollment."},
        )


@router.post(
    "/enrollments/{enrollment_id}/ctrader/oauth/start",
    dependencies=[Depends(_require_workspace_operator), Depends(_DESKTOP_ENGINE_MANAGE)],
    summary="Start cTrader OAuth for a temporary Provider Enrollment",
)
@with_workspace_rls_context
def start_ctrader_enrollment_authorization(
    workspace_id: int,
    enrollment_id: str,
    response: Response,
    http_request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.verify.manage")),
):
    _require_provider_enrollment_enabled()
    try:
        ensure_acquisition_engine_entitlement(
            db,
            workspace_id=int(workspace_id),
            engine_key="desktop_trading",
            provider_code="ctrader",
        )
        _require_ctrader_enrollment_context(db, workspace_id=workspace_id, enrollment_id=enrollment_id)
        result = ctrader_enrollment_adapter.start_authorization(
            db,
            workspace_id=int(workspace_id),
            enrollment_id=str(enrollment_id),
            user_id=int(current_user.id),
            browser_origin=http_request.headers.get("origin"),
        )
        authorization_url = str(result.get("authorization_url") or "")
        if not authorization_url.startswith("https://id.ctrader.com/"):
            raise HTTPException(status_code=503, detail={"code": "ctrader_oauth_url_invalid", "message": "TTL could not create a valid cTrader authorization URL."})
        from urllib.parse import parse_qs, urlparse
        state_value = (parse_qs(urlparse(authorization_url).query).get("state") or [None])[0]
        if not state_value:
            raise HTTPException(status_code=503, detail={"code": "ctrader_oauth_state_missing", "message": "TTL could not create a secure cTrader authorization state."})
        cookie_secure = bool(result.pop("_oauth_cookie_secure", True))
        response.set_cookie(
            key=oauth_state_cookie_name(f"enrollment:{enrollment_id}"),
            value=state_value,
            max_age=600,
            secure=cookie_secure,
            httponly=True,
            samesite="lax",
            path="/",
        )
        db.commit()
        return result
    except ProviderEnrollmentError as exc:
        db.rollback()
        raise _provider_enrollment_error(exc) from None
    except CTraderOAuthAuthorizationError as exc:
        db.rollback()
        raise HTTPException(status_code=503 if exc.retryable else 409, detail={"code": exc.code, "message": exc.message}) from None
    except EntitlementError as exc:
        db.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from None
    except PermissionError as exc:
        db.rollback()
        raise HTTPException(status_code=403, detail={"code": "ctrader_oauth_actor_mismatch", "message": str(exc)}) from None


@router.post(
    "/enrollments/{enrollment_id}/ctrader/oauth/complete",
    dependencies=[Depends(_require_workspace_operator), Depends(_DESKTOP_ENGINE_MANAGE)],
    summary="Complete cTrader OAuth for a temporary Provider Enrollment",
)
@with_workspace_rls_context
def complete_ctrader_enrollment_authorization(
    workspace_id: int,
    enrollment_id: str,
    oauth_request: CTraderEnrollmentOAuthCompletionRequest,
    http_request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.verify.manage")),
):
    _require_provider_enrollment_enabled()
    try:
        ensure_acquisition_engine_entitlement(
            db,
            workspace_id=int(workspace_id),
            engine_key="desktop_trading",
            provider_code="ctrader",
        )
        _require_ctrader_enrollment_context(db, workspace_id=workspace_id, enrollment_id=enrollment_id)
        cookie_key = oauth_state_cookie_name(f"enrollment:{enrollment_id}")
        cookie_state = http_request.cookies.get(cookie_key)
        submitted_state = oauth_request.state.get_secret_value()
        if not cookie_state or not hmac.compare_digest(submitted_state, cookie_state):
            raise HTTPException(
                status_code=409,
                detail={"code": "ctrader_oauth_state_mismatch", "message": "The cTrader callback does not match the initiating enrollment browser session. Restart authorization."},
            )
        result = ctrader_enrollment_adapter.complete_authorization(
            db,
            workspace_id=int(workspace_id),
            enrollment_id=str(enrollment_id),
            user_id=int(current_user.id),
            code=oauth_request.code.get_secret_value(),
            state=submitted_state,
        )
        cookie_secure = bool(result.pop("_oauth_cookie_secure", True))
        response.delete_cookie(
            key=cookie_key,
            secure=cookie_secure,
            httponly=True,
            samesite="lax",
            path="/",
        )
        db.commit()
        return result
    except ProviderEnrollmentError as exc:
        db.rollback()
        raise _provider_enrollment_error(exc) from None
    except CTraderOAuthAuthorizationError as exc:
        # The adapter marks a consumed callback failed/expired and clears its
        # state digest before raising. Commit that one-time consumption within
        # this workspace-scoped transaction so callback replay is impossible.
        db.commit()
        raise HTTPException(status_code=503 if exc.retryable else 409, detail={"code": exc.code, "message": exc.message}) from None
    except EntitlementError as exc:
        db.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from None
    except PermissionError as exc:
        db.rollback()
        raise HTTPException(status_code=403, detail={"code": "ctrader_oauth_actor_mismatch", "message": str(exc)}) from None


@router.post(
    "/enrollments/{enrollment_id}/ctrader/accounts/discover",
    dependencies=[Depends(_require_workspace_operator), Depends(_DESKTOP_ENGINE_MANAGE)],
    summary="Discover accounts granted to a cTrader enrollment",
)
@with_workspace_rls_context
def discover_ctrader_enrollment_accounts(
    workspace_id: int,
    enrollment_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.verify.manage")),
):
    _require_provider_enrollment_enabled()
    try:
        ensure_acquisition_engine_entitlement(db, workspace_id=int(workspace_id), engine_key="desktop_trading", provider_code="ctrader")
        _require_ctrader_enrollment_context(db, workspace_id=workspace_id, enrollment_id=enrollment_id)
        result = ctrader_enrollment_adapter.discover_accounts(
            db,
            workspace_id=int(workspace_id),
            enrollment_id=str(enrollment_id),
            user_id=int(current_user.id),
        )
        db.commit()
        return result
    except ProviderEnrollmentError as exc:
        db.rollback()
        raise _provider_enrollment_error(exc) from None
    except EntitlementError as exc:
        db.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from None
    except CTraderOAuthAuthorizationError as exc:
        db.rollback()
        raise HTTPException(status_code=503 if exc.retryable else 409, detail={"code": exc.code, "message": exc.message}) from None


@router.post(
    "/enrollments/{enrollment_id}/ctrader/accounts/select",
    dependencies=[Depends(_require_workspace_operator), Depends(_DESKTOP_ENGINE_MANAGE)],
    summary="Select one account from a cTrader enrollment discovery snapshot",
)
@with_workspace_rls_context
def select_ctrader_enrollment_account(
    workspace_id: int,
    enrollment_id: str,
    selection: CTraderEnrollmentAccountSelectionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.verify.manage")),
):
    _require_provider_enrollment_enabled()
    try:
        _require_ctrader_enrollment_context(db, workspace_id=workspace_id, enrollment_id=enrollment_id)
        result = ctrader_enrollment_adapter.select_account(
            db,
            workspace_id=int(workspace_id),
            enrollment_id=str(enrollment_id),
            user_id=int(current_user.id),
            snapshot_id=selection.snapshot_id,
            revision=selection.revision,
            account_ref=selection.account_ref,
        )
        db.commit()
        return result
    except ProviderEnrollmentError as exc:
        db.rollback()
        raise _provider_enrollment_error(exc) from None


@router.post(
    "/enrollments/{enrollment_id}/accounts/select",
    dependencies=[Depends(_require_workspace_operator), Depends(_DESKTOP_ENGINE_MANAGE)],
    summary="Select an account from a direct or native Provider Enrollment snapshot",
)
@with_workspace_rls_context
def select_provider_enrollment_account(
    workspace_id: int,
    enrollment_id: str,
    selection: ProviderEnrollmentAccountSelectionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.verify.manage")),
):
    _require_provider_enrollment_enabled()
    try:
        ensure_acquisition_engine_entitlement(
            db,
            workspace_id=int(workspace_id),
            engine_key="desktop_trading",
            provider_code=provider_enrollment_service.get_enrollment(
                db,
                workspace_id=int(workspace_id),
                enrollment_id=str(enrollment_id),
            ).get("provider_key"),
        )
        result = provider_enrollment_service.select_account(
            db,
            workspace_id=int(workspace_id),
            enrollment_id=str(enrollment_id),
            user_id=int(current_user.id),
            snapshot_id=selection.snapshot_id,
            revision=selection.revision,
            account_ref=selection.account_ref,
        )
        db.commit()
        return result
    except ProviderEnrollmentError as exc:
        db.rollback()
        raise _provider_enrollment_error(exc) from None
    except EntitlementError as exc:
        db.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from None


@router.post(
    "/enrollments/{enrollment_id}/finalize",
    dependencies=[Depends(_require_workspace_operator), Depends(_DESKTOP_ENGINE_MANAGE)],
    summary="Finalize an authorized and selected cTrader enrollment into a Provider Connection",
)
@with_workspace_rls_context
def finalize_ctrader_enrollment(
    workspace_id: int,
    enrollment_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.verify.manage")),
):
    _require_provider_enrollment_enabled()
    try:
        enrollment = provider_enrollment_service.get_enrollment(
            db,
            workspace_id=int(workspace_id),
            enrollment_id=str(enrollment_id),
        )
        provider_key = str(enrollment.get("provider_key") or "").strip().lower()
        ensure_acquisition_engine_entitlement(
            db,
            workspace_id=int(workspace_id),
            engine_key="desktop_trading",
            provider_code=provider_key,
        )
        if provider_key == "ctrader":
            # Preserve the existing cTrader OAuth-specific authorization gate.
            _require_ctrader_enrollment_context(
                db,
                workspace_id=workspace_id,
                enrollment_id=enrollment_id,
            )
            result = ctrader_enrollment_adapter.finalize(
                db,
                workspace_id=int(workspace_id),
                enrollment_id=str(enrollment_id),
                user_id=int(current_user.id),
            )
        else:
            descriptor = next(
                (
                    item for item in provider_catalog()
                    if str(item.get("provider_key") or "").strip().lower() == provider_key
                ),
                {},
            )
            if (
                descriptor.get("authorization_method") != "native_connector"
                or descriptor.get("connector_required") is not True
            ):
                raise HTTPException(
                    status_code=404,
                    detail={
                        "code": "provider_not_in_live_release",
                        "message": "This provider does not use the native desktop connector finalization flow.",
                    },
                )
            # Native local connectors use the shared opaque-account binding
            # adapter; provider availability remains controlled by the catalog.
            result = native_connector_enrollment_adapter.finalize(
                db,
                workspace_id=int(workspace_id),
                enrollment_id=str(enrollment_id),
                user_id=int(current_user.id),
            )
        db.commit()
        return result
    except ProviderEnrollmentError as exc:
        db.rollback()
        raise _provider_enrollment_error(exc) from None
    except EntitlementError as exc:
        db.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from None



def _project_desktop_agent_binding(
    detail: dict[str, Any],
    psc_binding: Any,
) -> dict[str, Any]:
    """Expose only the privacy-minimized Agent binding from active PSC authorization."""
    projected = dict(detail)
    projected["desktop_agent_binding"] = None
    if isinstance(psc_binding, dict):
        authorization = psc_binding.get("authorization")
        if isinstance(authorization, dict):
            binding = authorization.get("desktop_agent_binding")
            if isinstance(binding, dict):
                projected["desktop_agent_binding"] = dict(binding)
    return projected


# ============================================================================
# Connection Detail
# ============================================================================
@router.get(
    "/{connection_id}",
    response_model=ProviderConnectionDetailResponse,
    summary="Provider Connection Detail",
)

@with_workspace_rls_context
def get_connection(
    workspace_id: int,
    connection_id: str,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
    db: Session = Depends(get_db),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.connection.read")),
):

    try:
        if entitlements_v2_enabled():
            detail = _ensure_connection_read_access(
                db, workspace_id, service, connection_id
            )
        else:
            detail = service.get_connection(
                workspace_id=workspace_id,
                connection_id=connection_id,
                db=db,
            )

        # Read only the public-safe discovery projection from the canonical PSC
        # binding. Provider credentials and credential references are excluded.
        from app.services.provider_source_context.service import provider_source_context_service
        psc_binding = provider_source_context_service.get_connection_binding(
            workspace_id=int(workspace_id),
            provider_connection_id=str(connection_id),
            db_session=db,
        )
        return _project_desktop_agent_binding(detail, psc_binding)

    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail="Provider connection not found",
        ) from exc


# ============================================================================
# Desktop Trading Engine
# ============================================================================

@router.post(
    "/desktop/test",
    dependencies=[Depends(_require_workspace_operator), Depends(_DESKTOP_ENGINE_MANAGE)],
    summary="Test Desktop Provider Connection",
)

@with_workspace_rls_context
def test_desktop_connection(
    workspace_id: int,
    request: DesktopConnectionRequest,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
    db: Session = Depends(get_db),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.desktop_test.manage")),
):
    _validate_new_provider_identity(request.provider, engine_key="desktop_trading")
    ensure_acquisition_engine_entitlement(db, workspace_id=workspace_id, engine_key="desktop_trading", provider_code=request.provider)


    try:
        return service.test_desktop_connection(
            workspace_id=workspace_id,
            provider=request.provider,
            connection_name=request.connection_name,
            environment=request.environment,
            synchronization_profile=request.synchronization_profile,
            evidence_categories=request.evidence_categories,
            credentials=request.credentials,
            credential_reference=request.credential_reference,
        )
    except ProviderDependencyUnavailable as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.as_detail()) from exc
    except CredentialReferenceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post(
    "/desktop/create",
    dependencies=[Depends(_require_workspace_operator), Depends(_DESKTOP_ENGINE_MANAGE), Depends(_STANDARD_CONNECTORS_MANAGE)],
    response_model=DesktopConnectionCreateResponse,
    summary="Create Desktop Provider Connection",
)

@with_workspace_rls_context
def create_desktop_connection(
    workspace_id: int,
    request: DesktopConnectionRequest,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
    db: Session = Depends(get_db),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.desktop_create.manage")),
    current_user: User = Depends(get_current_user),
):
    _validate_new_provider_identity(request.provider, engine_key="desktop_trading")
    ensure_acquisition_engine_entitlement(db, workspace_id=workspace_id, engine_key="desktop_trading", provider_code=request.provider)


    try:
        return service.create_desktop_connection(
            workspace_id=workspace_id,
            provider=request.provider,
            connection_name=request.connection_name,
            environment=request.environment,
            synchronization_profile=request.synchronization_profile,
            evidence_categories=request.evidence_categories,
            credentials=request.credentials,
            credential_reference=request.credential_reference,
            db=db,
            actor_user_id=int(current_user.id),
        )
    except EntitlementError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": exc.message}) from exc
    except ProviderDependencyUnavailable as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.as_detail()) from exc
    except CredentialReferenceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=409, detail={"code": "provider_connection_create_conflict", "message": str(exc)}) from exc


# ============================================================================
@router.get(
    "/{connection_id}/bridge/download",
    summary="Download Provider Desktop Bridge Artifact",
    dependencies=[Depends(require_v2_capability_and_optional_entitlement(EVIDENCE_ACQUISITION_MANAGE, "feature.evidence.acquisition.provider_connections.manage"))],
)

@with_workspace_rls_context
def download_desktop_bridge(
    workspace_id: int,
    connection_id: str,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
    db: Session = Depends(get_db),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.bridge_download.read")),
):

    """Return a connection-scoped downloadable bridge artifact.
    LOCAL_BRIDGE providers such as NinjaTrader intentionally reuse their
    installed native bridge and do not use this artifact route.
    """
    try:
        if entitlements_v2_enabled():
            _ensure_connection_engine_entitlement(db, workspace_id, service, connection_id)
        filename, content, media_type = service.download_desktop_bridge(
            workspace_id=workspace_id,
            connection_id=connection_id,
        )
        return Response(
            content=content,
            media_type=media_type,
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-store",
            },
        )

    except ProviderDependencyUnavailable as exc:
        raise HTTPException(
            status_code=int(exc.status_code),
            detail=exc.as_detail(),
        ) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except NotImplementedError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ============================================================================
# Financial Engine
# ============================================================================

@router.post(
    "/financial/test",
    dependencies=[Depends(_require_workspace_operator), Depends(_FINANCIAL_ENGINE_MANAGE)],
    summary="Test Financial Provider Connection",
)

@with_workspace_rls_context
def test_financial_connection(
    workspace_id: int,
    request: FinancialConnectionRequest,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
    db: Session = Depends(get_db),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.financial_test.manage")),
):
    _validate_new_provider_identity(request.provider, engine_key="financial")
    ensure_acquisition_adapter_access(db, workspace_id=workspace_id, engine_key="financial", provider_code=request.provider)


    """
    Execute a real Financial provider test.
    The provider must authenticate and produce valid Financial Engine
    evidence. Test results are not published to the durable UEA registry.
    """
    try:
        return service.test_financial_connection(
            workspace_id=workspace_id,
            provider=request.provider,
            connection_name=request.connection_name,
            environment=request.environment,
            synchronization_profile=request.synchronization_profile,
            evidence_categories=request.evidence_categories,
            credentials=request.credentials,
            credential_reference=request.credential_reference,
        )

    except CredentialReferenceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc

    except (ValueError, RuntimeError) as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc

    except NotImplementedError as exc:
        raise HTTPException(
            status_code=501,
            detail=str(exc),
        ) from exc


@router.post(
    "/financial/create",
    dependencies=[Depends(_require_workspace_operator), Depends(_FINANCIAL_ENGINE_MANAGE), Depends(_STANDARD_CONNECTORS_MANAGE)],
    summary="Create Financial Provider Connection",
)

@with_workspace_rls_context
def create_financial_connection(
    workspace_id: int,
    request: FinancialConnectionRequest,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
    db: Session = Depends(get_db),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.financial_create.manage")),
    current_user: User = Depends(get_current_user),
):
    _validate_new_provider_identity(request.provider, engine_key="financial")
    ensure_acquisition_adapter_access(db, workspace_id=workspace_id, engine_key="financial", provider_code=request.provider)


    """
    Create a Financial Provider Connection after successful provider testing.
    """
    try:
        return service.create_financial_connection(
            workspace_id=workspace_id,
            provider=request.provider,
            connection_name=request.connection_name,
            environment=request.environment,
            synchronization_profile=request.synchronization_profile,
            evidence_categories=request.evidence_categories,
            credentials=request.credentials,
            credential_reference=request.credential_reference,
            db=db,
            actor_user_id=int(current_user.id),
        )

    except CredentialReferenceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except EntitlementError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": exc.message}) from exc

    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc

    except (ValueError, RuntimeError) as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc

    except NotImplementedError as exc:
        raise HTTPException(
            status_code=501,
            detail=str(exc),
        ) from exc


# ============================================================================
# Gateway Engine
# ============================================================================

@router.post(
    "/gateway/test",
    dependencies=[Depends(_require_workspace_operator), Depends(_GATEWAY_ENGINE_MANAGE)],
    summary="Test Gateway Provider Connection",
)

@with_workspace_rls_context
def test_gateway_connection(
    workspace_id: int,
    request: GatewayConnectionRequest,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
    db: Session = Depends(get_db),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.gateway_test.manage")),
):
    _validate_new_provider_identity(request.provider, engine_key="gateway")
    ensure_acquisition_engine_entitlement(db, workspace_id=workspace_id, engine_key="gateway", provider_code=request.provider)


    """
    Execute the Gateway provider connection test workflow.
    The service is responsible for routing the request through the Gateway
    Engine, provider adapter, connection/verification boundary and canonical
    evidence acquisition pipeline.
    Provider credentials are intentionally not logged here.
    """
    try:
        return service.test_gateway_connection(
            workspace_id=workspace_id,
            provider=request.provider,
            connection_name=request.connection_name,
            environment=request.environment,
            synchronization_profile=request.synchronization_profile,
            evidence_categories=request.evidence_categories,
            credentials=request.credentials,
            credential_reference=request.credential_reference,
        )

    except CredentialReferenceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ProviderDependencyUnavailable as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.as_detail()) from exc
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc

    except NotImplementedError as exc:
        raise HTTPException(
            status_code=501,
            detail=str(exc),
        ) from exc


@router.post(
    "/gateway/create",
    dependencies=[Depends(_require_workspace_operator), Depends(_GATEWAY_ENGINE_MANAGE), Depends(_STANDARD_CONNECTORS_MANAGE)],
    summary="Create Gateway Provider Connection",
)

@with_workspace_rls_context
def create_gateway_connection(
    workspace_id: int,
    request: GatewayConnectionRequest,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
    db: Session = Depends(get_db),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.gateway_create.manage")),
    current_user: User = Depends(get_current_user),
):
    _validate_new_provider_identity(request.provider, engine_key="gateway")
    ensure_acquisition_engine_entitlement(db, workspace_id=workspace_id, engine_key="gateway", provider_code=request.provider)


    """
    Create a Gateway provider connection after the Gateway test workflow has
    succeeded.
    Persistence and runtime registration remain Provider Connections Service
    responsibilities. This route does not create or manage provider-native
    sessions directly.
    """
    try:
        return service.create_gateway_connection(
            workspace_id=workspace_id,
            provider=request.provider,
            connection_name=request.connection_name,
            environment=request.environment,
            synchronization_profile=request.synchronization_profile,
            evidence_categories=request.evidence_categories,
            credentials=request.credentials,
            credential_reference=request.credential_reference,
            db=db,
            actor_user_id=int(current_user.id),
        )

    except CredentialReferenceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except EntitlementError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": exc.message}) from exc
    except ProviderDependencyUnavailable as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.as_detail()) from exc
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc

    except NotImplementedError as exc:
        raise HTTPException(
            status_code=501,
            detail=str(exc),
        ) from exc

    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=409, detail={"code": "provider_connection_create_conflict", "message": str(exc)}) from exc



# ============================================================================
# Provider Connection Deletion
# ============================================================================
@router.delete(
    "/{connection_id}",
    dependencies=[Depends(_require_workspace_operator), Depends(require_v2_capability_and_optional_entitlement(EVIDENCE_ACQUISITION_MANAGE, "feature.evidence.acquisition.provider_connections.manage"))],
    summary="Delete Provider Connection",
)
@with_workspace_rls_context
def delete_provider_connection(
    workspace_id: int,
    connection_id: str,
    service: ProviderConnectionsService = Depends(get_provider_connections_service),
    db: Session = Depends(get_db),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.delete.manage")),
    current_user: User = Depends(get_current_user),
):
    """Delete one workspace-owned provider resource and release capacity.

    Provider Source Context is retained as institutional history; only active
    connection bindings are deactivated. External runtime cleanup is retryable
    after the canonical provider row has been committed as deleted.
    """
    try:
        result = service.delete_connection(
            workspace_id=int(workspace_id),
            connection_id=str(connection_id),
            db=db,
            actor_user_id=int(current_user.id),
        )
    except RuntimeError as exc:
        if "synchronization_in_progress" in str(exc):
            raise HTTPException(
                status_code=409,
                detail={"code": "provider_connection_synchronization_in_progress", "message": str(exc)},
            ) from exc
        raise HTTPException(
            status_code=409,
            detail={"code": "provider_connection_delete_conflict", "message": str(exc)},
        ) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Provider connection not found") from exc

    cleanup_complete = bool(
        result.get("runtime_cleanup_complete")
        and result.get("provider_source_context_cleanup_complete")
    )
    if not cleanup_complete:
        return JSONResponse(status_code=202, content={**result, "cleanup_status": "pending_retry"})
    return {**result, "cleanup_status": "complete"}

# ============================================================================
# Synchronization
# ============================================================================

@router.post(
    "/{connection_id}/desktop-agent-binding",
    dependencies=[
        Depends(_require_workspace_operator),
        Depends(_DESKTOP_ENGINE_MANAGE),
        Depends(_STANDARD_CONNECTORS_MANAGE),
    ],
    summary="Bind an approved Windows Agent installation/account to a Desktop Provider Connection",
)
@with_workspace_rls_context
def bind_desktop_agent_connection(
    workspace_id: int,
    connection_id: str,
    payload: DesktopAgentBindingRequest,
    service: ProviderConnectionsService = Depends(get_provider_connections_service),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.desktop_create.manage")),
):
    """Atomically bind a privacy-minimized Agent selection through canonical PSC."""
    try:
        from app.services.provider_source_context.service import provider_source_context_service
        from app.services.provider_source_context.models.enums import ProvenanceStatus

        connection = service.get_connection(
            workspace_id=int(workspace_id),
            connection_id=str(connection_id),
            db=db,
        )
        if str(connection.get("engine") or "").strip().lower() != "desktop_trading_engine":
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "desktop_agent_binding_engine_mismatch",
                    "message": "A Windows Agent can only be bound to a Desktop Trading Engine Provider Connection.",
                },
            )

        agent_inventory = db.execute(
            text(
                """
                SELECT
                    a.agent_id,
                    a.agent_label,
                    a.agent_status,
                    a.last_seen_at,
                    i.inventory_sha256,
                    i.collected_at,
                    i.received_at,
                    i.inventory_payload
                FROM public.ttl_windows_agents_v2 a
                JOIN public.ttl_windows_agent_inventory_v2 i
                  ON i.workspace_id = a.workspace_id
                 AND i.agent_id = a.agent_id
                WHERE a.workspace_id = :workspace_id
                  AND a.agent_id = :agent_id
                """
            ),
            {
                "workspace_id": int(workspace_id),
                "agent_id": str(payload.agent_id),
            },
        ).mappings().first()
        if agent_inventory is None:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "desktop_agent_inventory_unavailable",
                    "message": "The approved computer has no current inventory snapshot. Keep the Agent running and reload its inventory.",
                },
            )

        binding = build_desktop_agent_binding(
            connection_provider=str(connection.get("provider") or ""),
            connection_environment=str(connection.get("environment") or ""),
            agent_row=agent_inventory,
            inventory_row=agent_inventory,
            installation_id=payload.installation_id,
            account_ref=payload.account_ref,
            expected_inventory_sha256=payload.inventory_sha256,
            bound_by_user_id=int(current_user.id),
        )

        context = provider_source_context_service.get_for_provider_connection(
            workspace_id=int(workspace_id),
            provider_connection_id=str(connection_id),
            db_session=db,
        )
        if context is None:
            context = provider_source_context_service.create_from_provider_connection(
                workspace_id=int(workspace_id),
                provider_connection_id=str(connection_id),
                created_by=str(current_user.id),
            )

        now = datetime.now(timezone.utc)
        provenance = replace(
            context.provenance,
            status=ProvenanceStatus.PARTIAL,
            acquisition_methods=tuple(
                sorted(set(context.provenance.acquisition_methods) | {"TTL_WINDOWS_AGENT_DISCOVERY"})
            ),
            observed_at=now,
            notes=(
                "Windows Agent discovery identifies the approved computer, terminal installation and opaque account reference. "
                "It is discovery provenance only; provider authentication, verification and acquisition remain with the canonical Provider Connections service and engine adapter."
            ),
        )
        reason = "Windows Agent installation/account selection bound to the canonical Provider Connection."
        context, psc_binding = provider_source_context_service.bind_desktop_agent_with_provenance(
            context=context,
            provider_connection_id=str(connection_id),
            provenance=provenance,
            authorization={"desktop_agent_binding": binding},
            actor_id=str(current_user.id),
            reason=reason,
            notes="Privacy-minimized Windows Agent discovery reference; no provider credentials are stored here.",
            replace_existing=payload.replace_existing,
            db_session=db,
        )
        # The runtime role has SELECT-only access to Agent identity/inventory.
        # The opaque account/install references and inventory digest are validated
        # above; acquisition revalidates the active binding against the fresh Agent
        # snapshot before any evidence is accepted.
        db.commit()
        return {
            "connection_id": str(connection_id),
            "psc_id": context.psc_id,
            "psc_binding_id": psc_binding.binding_id,
            "bound": True,
            "binding": binding,
        }
    except DesktopAgentBindingValidationError as exc:
        db.rollback()
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
    except HTTPException:
        db.rollback()
        raise
    except KeyError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail="Provider connection not found.") from exc
    except RuntimeError as exc:
        db.rollback()
        code = str(exc)
        if code in {"desktop_agent_binding_already_exists", "psc_version_conflict"}:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": code,
                    "message": (
                        "This Provider Connection already has another Agent binding. Confirm replacement and retry."
                        if code == "desktop_agent_binding_already_exists"
                        else "The Provider Source Context changed while this binding was being saved. Reload the connection and retry."
                    ),
                },
            ) from exc
        _LOGGER.exception(
            "Desktop Agent binding transaction failed: workspace_id=%s connection_id=%s",
            int(workspace_id),
            str(connection_id),
        )
        raise HTTPException(
            status_code=503,
            detail={
                "code": "desktop_agent_binding_storage_unavailable",
                "message": "TTL could not save the Windows Agent selection. No provider credentials or verification state were changed.",
            },
        ) from exc
    except (SQLAlchemyError, ValueError) as exc:
        db.rollback()
        _LOGGER.exception(
            "Desktop Agent connection binding failed: workspace_id=%s connection_id=%s",
            int(workspace_id),
            str(connection_id),
        )
        raise HTTPException(
            status_code=503,
            detail={
                "code": "desktop_agent_binding_storage_unavailable",
                "message": "TTL could not save the Windows Agent selection. No provider credentials or verification state were changed.",
            },
        ) from exc


# ============================================================================
# Synchronization
# ============================================================================

def _enqueue_mt5_agent_acquisition(
    *,
    workspace_id: int,
    connection_id: str,
    connection: Any,
    service: ProviderConnectionsService,
    db: Session,
    actor_user_id: int,
) -> JSONResponse:
    """Queue a native Agent acquisition instead of starting MT5 in the hosted API."""
    from app.api.acquisition_entitlement import (
        MT5_WINDOWS_AGENT_ADAPTER_KEY,
        ensure_acquisition_adapter_access,
    )
    from app.mt5_evidence_scope import MT5_EVIDENCE_CATEGORIES

    # Keep the generic Provider Connections synchronization action subject to
    # the same certification gate as the dedicated MT5 Agent acquire endpoint.
    ensure_acquisition_adapter_access(
        db,
        workspace_id=int(workspace_id),
        engine_key="desktop_trading",
        provider_code="mt5",
        adapter_key=MT5_WINDOWS_AGENT_ADAPTER_KEY,
    )

    from app.services.provider_source_context.service import provider_source_context_service
    from app.services.provider_connections.models import ConnectionStatus

    active_binding = provider_source_context_service.get_connection_binding(
        workspace_id=int(workspace_id),
        provider_connection_id=str(connection_id),
        db_session=db,
    )
    authorization = active_binding.get("authorization") if isinstance(active_binding, dict) else None
    saved_binding = authorization.get("desktop_agent_binding") if isinstance(authorization, dict) else None
    if not isinstance(saved_binding, dict):
        raise HTTPException(
            status_code=409,
            detail={"code": "mt5_agent_binding_missing", "message": "Bind an approved Windows Agent, MT5 installation and account before synchronizing."},
        )
    saved_agent = saved_binding.get("agent") or {}
    saved_installation = saved_binding.get("installation") or {}
    saved_account = saved_binding.get("account") or {}
    saved_inventory = saved_binding.get("inventory") or {}
    agent_id = str(saved_agent.get("agent_id") or "")
    installation_id = str(saved_installation.get("installation_id") or "")
    account_ref = str(saved_account.get("account_ref") or "")
    saved_inventory_sha256 = str(saved_inventory.get("sha256") or "")
    if not all((agent_id, installation_id, account_ref, saved_inventory_sha256)):
        raise HTTPException(status_code=409, detail={"code": "mt5_agent_binding_incomplete"})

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
        {"workspace_id": int(workspace_id), "agent_id": agent_id},
    ).mappings().first()
    if row is None:
        raise HTTPException(status_code=409, detail={"code": "mt5_agent_inventory_unavailable"})
    # The Agent periodically publishes fresh inventory snapshots. The saved
    # binding hash is provenance for the original selection, not a permanent
    # pin; revalidate the same opaque installation/account against the latest
    # snapshot and send that current hash to the command queue.
    inventory_sha256 = str(row["inventory_sha256"] or "")
    if not re.fullmatch(r"[0-9a-f]{64}", inventory_sha256):
        raise HTTPException(status_code=409, detail={"code": "mt5_agent_inventory_hash_invalid"})
    try:
        current_binding = build_desktop_agent_binding(
            connection_provider="MetaTrader 5",
            connection_environment=str(getattr(connection.environment, "value", connection.environment)),
            agent_row=row,
            inventory_row=row,
            installation_id=installation_id,
            account_ref=account_ref,
            expected_inventory_sha256=inventory_sha256,
            bound_by_user_id=int(actor_user_id),
        )
    except DesktopAgentBindingValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc)}) from exc
    readiness = current_binding.get("provider_readiness") or {}
    current_account = current_binding.get("account") or {}
    if readiness.get("status") != "native_session_attached" or current_account.get("connection_state") != "connected":
        raise HTTPException(
            status_code=409,
            detail={"code": "mt5_native_session_not_ready", "message": "The approved Agent has not confirmed a connected, consented MT5 terminal session. Open MT5, enable local read-only discovery and refresh Agent inventory."},
        )
    environment = str(getattr(connection.environment, "value", connection.environment)).lower()
    if environment not in {"demo", "live"}:
        raise HTTPException(status_code=422, detail={"code": "mt5_connection_environment_invalid"})
    if str(current_account.get("environment") or "") != environment:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "mt5_environment_not_verified",
                "message": "The selected MT5 account environment does not exactly match the persisted Demo/Live connection.",
            },
        )
    categories = list(dict.fromkeys(connection.configuration.get("evidence_categories") or []))
    if not categories or set(categories) - MT5_EVIDENCE_CATEGORIES:
        raise HTTPException(status_code=422, detail={"code": "mt5_evidence_scope_invalid"})
    command_payload = {
        "provider_key": "mt5",
        "installation_id": installation_id,
        "account_ref": account_ref,
        "inventory_sha256": inventory_sha256,
        "environment": environment,
        "evidence_categories": categories,
        "history_days": 30,
    }
    try:
        queued = db.execute(
            text(
                """
                SELECT command_id,command_status,expires_at
                FROM public.ttl_windows_agent_enqueue_command_v1(
                  :workspace_id,:agent_id,:provider_connection_id,:command_type,
                  CAST(:command_payload AS jsonb),:expires_at
                )
                """
            ),
            {
                "workspace_id": int(workspace_id),
                "agent_id": agent_id,
                "provider_connection_id": str(connection_id),
                "command_type": "mt5.acquire",
                "command_payload": json.dumps(command_payload, sort_keys=True, separators=(",", ":")),
                "expires_at": datetime.now(timezone.utc) + timedelta(minutes=5),
            },
        ).mappings().first()
        if queued is None:
            db.rollback()
            raise HTTPException(status_code=503, detail={"code": "mt5_agent_command_unavailable"})
        connection.status = ConnectionStatus.SYNCHRONIZING
        connection.connected = False
        connection.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
        service.persistence.update_in_session(db, connection)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(status_code=503, detail={"code": "mt5_agent_command_storage_unavailable"}) from exc

    return JSONResponse(
        status_code=202,
        content={
            "synchronization_id": str(queued["command_id"]),
            "command_id": str(queued["command_id"]),
            "command_status": str(queued["command_status"]),
            "provider": "MetaTrader 5",
            "connection_id": str(connection_id),
            "pending": True,
            "message": "MT5 acquisition was queued for the approved Windows Agent. The connection will be marked healthy only after canonical evidence registration completes.",
            "expires_at": queued["expires_at"].isoformat() if queued.get("expires_at") else None,
        },
    )


def _provider_sync_root_cause(exc: BaseException) -> BaseException:
    """Unwrap UEA synchronization wrappers to the original provider failure."""
    current: BaseException = exc
    seen: set[int] = set()
    for _ in range(6):
        if id(current) in seen:
            break
        seen.add(id(current))
        cause = getattr(current, "cause", None) or current.__cause__ or current.__context__
        if not isinstance(cause, BaseException):
            break
        current = cause
    return current


def _provider_sync_http_exception(exc: BaseException) -> HTTPException:
    """Translate a provider/UEA failure into a stable API response."""
    cause = _provider_sync_root_cause(exc)
    if isinstance(cause, MT5BridgeError):
        code = str(cause).split(":", 1)[0].strip()
        if code == "MT5_TERMINAL_NOT_CONNECTED":
            return HTTPException(
                status_code=409,
                detail={
                    "code": "mt5_terminal_not_connected",
                    "message": (
                        "The MT5 terminal is not currently online for this connection. "
                        "Keep the authenticated terminal open with its personalized TTLBridge "
                        "Expert Advisor attached, then retry synchronization."
                    ),
                },
            )
        return HTTPException(
            status_code=503,
            detail={
                "code": "mt5_bridge_unavailable",
                "message": "The MT5 bridge could not complete the requested operation. Retry after the terminal reconnects.",
            },
        )
    if isinstance(cause, MT4BridgeError):
        return HTTPException(
            status_code=409,
            detail={
                "code": "mt4_bridge_unavailable",
                "message": "The MT4 terminal could not complete the requested operation. Check that the authenticated terminal and Expert Advisor are running.",
            },
        )
    return HTTPException(
        status_code=503,
        detail={
            "code": "provider_synchronization_failed",
            "message": "Provider synchronization could not complete. Check the connection and retry.",
        },
    )


@router.post(
    "/{connection_id}/synchronize",
    dependencies=[Depends(_require_workspace_operator), Depends(require_v2_capability_and_optional_entitlement(EVIDENCE_ACQUISITION_MANAGE, "feature.evidence.acquisition.provider_connections.manage"))],
    summary="Synchronize Provider Connection",
)

@with_workspace_rls_context
def synchronize_connection(
    workspace_id: int,
    connection_id: str,
    native_ingestion: NativeConnectorSyncIngestionRequest | None = Body(default=None),
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.synchronize.manage")),
):
    """
    Trigger institutional evidence acquisition for an
    authenticated provider connection.
    """
    # Resolve the persisted connection through the caller's verified workspace
    # RLS session before selecting a runtime path. Native connectors must never
    # fall through to a hosted desktop adapter.
    request_session_getter = getattr(
        service.persistence,
        "get_for_workspace_readonly_in_session",
        None,
    )
    persisted_connection = (
        request_session_getter(
            db,
            workspace_id=int(workspace_id),
            connection_id=str(connection_id),
        )
        if callable(request_session_getter)
        else service.persistence.get(
            str(connection_id),
            workspace_id=int(workspace_id),
        )
    )
    if persisted_connection is None:
        raise HTTPException(status_code=404, detail={"code": "provider_connection_not_found"})

    configuration = dict(getattr(persisted_connection, "configuration", {}) or {})
    if isinstance(configuration.get("native_connector_enrollment"), dict):
        if native_ingestion is None:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "native_connector_ingestion_reference_required",
                    "message": "Native connector synchronization requires the completed enrollment, connector and command references.",
                },
            )
        try:
            if entitlements_v2_enabled():
                _ensure_connection_engine(db, workspace_id, service, connection_id)
            ingestion = native_connector_enrollment_adapter.ingest_completed_sync_command(
                db,
                workspace_id=int(workspace_id),
                enrollment_id=native_ingestion.enrollment_id,
                connector_id=native_ingestion.connector_id,
                command_id=native_ingestion.command_id,
                provider_connection_id=str(connection_id),
                user_id=int(current_user.id),
            )
            db.commit()
            return ingestion
        except ProviderEnrollmentError as exc:
            db.rollback()
            raise _provider_enrollment_error(exc) from None
        except EntitlementError as exc:
            db.rollback()
            raise HTTPException(status_code=403, detail=str(exc)) from None
    connection_context = service.get_connection(
        workspace_id=int(workspace_id),
        connection_id=str(connection_id),
        db=db,
    )
    operation_id = str(uuid4())



    if entitlements_v2_enabled():
        _ensure_connection_engine(db, workspace_id, service, connection_id)

    try:
        synchronization_result = service.synchronize_connection(
            workspace_id=workspace_id,
            connection_id=connection_id,
        )
    except MT5BridgeError as exc:
        _record_provider_sync_notification(
            db,
            workspace_id=workspace_id,
            connection_id=connection_id,
            connection_context=connection_context,
            result={"synchronization_id": operation_id},
            operation_id=operation_id,
            failed=True,
        )
        raise _provider_sync_http_exception(exc) from None
    except MT4BridgeError as exc:
        _record_provider_sync_notification(
            db,
            workspace_id=workspace_id,
            connection_id=connection_id,
            connection_context=connection_context,
            result={"synchronization_id": operation_id},
            operation_id=operation_id,
            failed=True,
        )
        raise _provider_sync_http_exception(exc) from None
    except SynchronizationError as exc:
        _record_provider_sync_notification(
            db,
            workspace_id=workspace_id,
            connection_id=connection_id,
            connection_context=connection_context,
            result={"synchronization_id": operation_id},
            operation_id=operation_id,
            failed=True,
        )
        raise _provider_sync_http_exception(exc) from None
    except CTraderReauthorizationRequired as exc:
        _record_provider_sync_notification(
            db,
            workspace_id=workspace_id,
            connection_id=connection_id,
            connection_context=connection_context,
            result={"synchronization_id": operation_id},
            operation_id=operation_id,
            failed=True,
        )
        raise HTTPException(
            status_code=409,
            detail={"code": "ctrader_reauthorization_required", "message": str(exc)},
        ) from None
    except CTraderAuthorizationError as exc:
        _record_provider_sync_notification(
            db,
            workspace_id=workspace_id,
            connection_id=connection_id,
            connection_context=connection_context,
            result={"synchronization_id": operation_id},
            operation_id=operation_id,
            failed=True,
        )
        raise HTTPException(
            status_code=409,
            detail={"code": "ctrader_account_authorization_failed", "message": str(exc)},
        ) from None
    except CTraderTokenRefreshUnavailable as exc:
        _record_provider_sync_notification(
            db,
            workspace_id=workspace_id,
            connection_id=connection_id,
            connection_context=connection_context,
            result={"synchronization_id": operation_id},
            operation_id=operation_id,
            failed=True,
        )
        raise HTTPException(
            status_code=503,
            detail={"code": "ctrader_token_refresh_unavailable", "message": str(exc)},
        ) from None
    except CTraderTokenLifecycleError as exc:
        _record_provider_sync_notification(
            db,
            workspace_id=workspace_id,
            connection_id=connection_id,
            connection_context=connection_context,
            result={"synchronization_id": operation_id},
            operation_id=operation_id,
            failed=True,
        )
        raise HTTPException(
            status_code=503,
            detail={"code": "ctrader_token_lifecycle_unavailable", "message": str(exc)},
        ) from None
    except Exception:
        _record_provider_sync_notification(
            db,
            workspace_id=workspace_id,
            connection_id=connection_id,
            connection_context=connection_context,
            result={"synchronization_id": operation_id},
            operation_id=operation_id,
            failed=True,
        )
        raise

    # Provider synchronization is complete and persisted by the source domain.
    # Notification publication is a separate, best-effort request transaction:
    # it cannot turn a successful provider sync into a failed API response.
    _record_provider_sync_notification(
        db,
        workspace_id=workspace_id,
        connection_id=connection_id,
        connection_context=connection_context,
        result=synchronization_result,
        operation_id=operation_id,
    )
    return synchronization_result


# ============================================================================
# Desktop Verification
# ============================================================================

@router.post(
    "/{connection_id}/verify",
    dependencies=[Depends(_require_workspace_operator), Depends(require_v2_capability_and_optional_entitlement(EVIDENCE_ACQUISITION_MANAGE, "feature.evidence.acquisition.provider_connections.manage"))],
    summary="Verify Provider Connection",
)

@with_workspace_rls_context
def verify_provider_connection(
    workspace_id: int,
    connection_id: str,
    ctrader_tokens: CTraderOAuthTokenBootstrapRequest | None = Body(default=None),
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.verify.manage")),
):

    """
    Execute provider connectivity verification through the engine that owns
    the persisted Provider Connection. Evidence acquisition remains a separate
    synchronization operation.
    """
    try:
        connection = service.get_connection(
            workspace_id=workspace_id,
            connection_id=connection_id,
            db=db,
        )
        engine = str(
            connection.get(
                "engine",
                "",
            )
        ).strip().lower()

        # Desktop and Gateway verification establish provider connectivity;
        # they do not acquire evidence. Require the workspace's effective engine
        # grant here, before adapter certification. Explicit synchronization
        # keeps the strict validated-engine/adapter/source-attestation gate.
        # Financial remains reserved and retains the strict gate.
        if entitlements_v2_enabled():
            if engine in {
                "desktop",
                "desktop_trading_engine",
                "gateway",
                "gateway_trading_engine",
            }:
                _ensure_connection_engine_entitlement(
                    db, workspace_id, service, connection_id
                )
            else:
                _ensure_connection_engine(
                    db, workspace_id, service, connection_id
                )

        # Authorize before accepting optional token-bootstrap material so a
        # denied request cannot mutate provider credentials or token state.
        if ctrader_tokens is not None:
            if engine not in {"desktop", "desktop_trading_engine"} or str(connection.get("provider", "")).strip().lower() != "ctrader":
                raise HTTPException(status_code=400, detail="OAuth token bootstrap is supported only for cTrader Desktop connections.")
            service.set_ctrader_oauth_tokens(
                workspace_id=int(workspace_id),
                connection_id=str(connection_id),
                access_token=ctrader_tokens.access_token.get_secret_value(),
                refresh_token=ctrader_tokens.refresh_token.get_secret_value(),
                expires_in=int(ctrader_tokens.expires_in),
                user_id=int(current_user.id),
            )

        if engine in {
            "gateway",
            "gateway_trading_engine",
        }:
            verification_result = service.verify_gateway_connection(
                workspace_id=workspace_id,
                connection_id=connection_id,
            )
        elif engine in {
            "desktop",
            "desktop_trading_engine",
        }:
            verification_result = service.verify_desktop_connection(
                workspace_id=workspace_id,
                connection_id=connection_id,
            )
        elif engine in {
            "financial",
            "financial_engine",
        }:
            verification_result = service.verify_financial_connection(
                workspace_id=workspace_id,
                connection_id=connection_id,
            )
        else:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Unsupported provider connection engine: "
                    f"{engine or 'unknown'}"
                ),
            )

        # A successful provider-native validation must immediately project its
        # credential-free authentication proof into the canonical Evidence
        # Registry. Claim verification must not depend on a manual reconciliation
        # action or on a later synchronization run.
        try:
            evidence_projection = register_successful_provider_connection_validation(
                db,
                workspace_id=int(workspace_id),
                connection_id=str(connection_id),
                validation_result=verification_result,
            )
            if evidence_projection.get("status") == "registered":
                db.commit()
        except Exception as exc:
            db.rollback()
            _LOGGER.exception(
                "Provider validation succeeded but canonical authentication evidence projection failed: workspace_id=%s connection_id=%s",
                int(workspace_id),
                str(connection_id),
            )
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "provider_validation_evidence_projection_failed",
                    "message": "Provider validation completed, but its canonical authentication evidence could not be persisted. Claim verification remains blocked until the evidence projection succeeds.",
                },
            ) from exc

        if isinstance(verification_result, dict):
            verification_result["validation_evidence"] = evidence_projection
        return verification_result

    except CTraderReauthorizationRequired as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "ctrader_reauthorization_required", "message": str(exc)},
        ) from None
    except CTraderAuthorizationError as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "ctrader_account_authorization_failed", "message": str(exc)},
        ) from None
    except CTraderTokenRefreshUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "ctrader_token_refresh_unavailable", "message": str(exc)},
        ) from None
    except CTraderTokenLifecycleError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "ctrader_token_lifecycle_unavailable", "message": str(exc)},
        ) from None
    except PermissionError:
        raise HTTPException(
            status_code=403,
            detail={"code": "ctrader_authorization_owner_mismatch", "message": "Only the member who owns this cTrader authorization may replace its token pair."},
        ) from None
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail="Provider connection not found",
        ) from exc
    except ProviderDependencyUnavailable as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.as_detail(),
        ) from exc
    except CTraderSdkUnavailableError as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "ctrader_sdk_unavailable",
                "message": str(exc),
            },
        ) from None
    except MT5RuntimeUnavailableError as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "mt5_desktop_runtime_unavailable",
                "message": str(exc),
            },
        ) from None


    except MT5BridgeError as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "mt5_bridge_unavailable",
                "message": str(exc),
            },
        ) from None

    except MT4BridgeError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc

    except NotImplementedError as exc:
        raise HTTPException(
            status_code=501,
            detail=str(exc),
        ) from exc

    except RuntimeError as exc:
        if str(exc) == "provider_connection_synchronization_in_progress":
            raise HTTPException(
                status_code=409,
                detail="Provider connection synchronization is in progress.",
            ) from exc
        raise


# Multi-tenant cTrader OAuth authorization
# ==========================================================================

@router.post(
    "/{connection_id}/ctrader/oauth/start",
    dependencies=[Depends(_require_workspace_operator), Depends(_DESKTOP_ENGINE_MANAGE)],
    summary="Start customer-specific cTrader OAuth authorization",
)
@with_workspace_rls_context
def start_ctrader_oauth_authorization(
    workspace_id: int,
    connection_id: str,
    response: Response,
    http_request: Request,
    service: ProviderConnectionsService = Depends(get_provider_connections_service),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.verify.manage")),
):
    try:
        connection = service.get_connection(workspace_id=workspace_id, connection_id=connection_id, db=db)
        ensure_acquisition_engine_entitlement(
            db, workspace_id=workspace_id, engine_key="desktop_trading", provider_code=connection.get("provider")
        )
        result = service.begin_ctrader_oauth_authorization(
            workspace_id=int(workspace_id),
            connection_id=str(connection_id),
            user_id=int(current_user.id),
            browser_origin=http_request.headers.get("origin"),
        )
        authorization_url = str(result.get("authorization_url") or "")
        if not authorization_url.startswith("https://id.ctrader.com/"):
            raise HTTPException(status_code=503, detail={"code": "ctrader_oauth_url_invalid", "message": "TTL could not create a valid cTrader authorization URL."})
        from urllib.parse import parse_qs, urlparse
        state_value = (parse_qs(urlparse(authorization_url).query).get("state") or [None])[0]
        if not state_value:
            raise HTTPException(status_code=503, detail={"code": "ctrader_oauth_state_missing", "message": "TTL could not create a secure cTrader authorization state."})
        cookie_secure = bool(result.pop("_oauth_cookie_secure", True))
        response.set_cookie(
            key=oauth_state_cookie_name(connection_id), value=state_value, max_age=600,
            secure=cookie_secure, httponly=True, samesite="lax", path="/",
        )
        return result
    except CTraderOAuthAuthorizationError as exc:
        raise HTTPException(status_code=503 if exc.retryable else 409, detail={"code": exc.code, "message": exc.message}) from None
    except CTraderTokenRefreshUnavailable:
        raise HTTPException(status_code=503, detail={"code": "ctrader_token_refresh_unavailable", "message": "cTrader authorization is temporarily unavailable. Retry later."}) from None
    except CTraderTokenLifecycleError:
        raise HTTPException(status_code=503, detail={"code": "ctrader_token_lifecycle_unavailable", "message": "TTL could not securely access the cTrader token configuration."}) from None
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail={"code": "ctrader_oauth_actor_mismatch", "message": str(exc)}) from None
    except KeyError:
        raise HTTPException(status_code=404, detail="cTrader Provider Connection was not found in this workspace.") from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "ctrader_oauth_configuration_invalid", "message": str(exc)}) from None


@router.post(
    "/{connection_id}/ctrader/oauth/complete",
    dependencies=[Depends(_require_workspace_operator), Depends(_DESKTOP_ENGINE_MANAGE)],
    summary="Complete customer-specific cTrader OAuth authorization",
)
@with_workspace_rls_context
def complete_ctrader_oauth_authorization(
    workspace_id: int,
    connection_id: str,
    oauth_request: CTraderOAuthCompletionRequest,
    http_request: Request,
    response: Response,
    service: ProviderConnectionsService = Depends(get_provider_connections_service),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.verify.manage")),
):
    try:
        connection = service.get_connection(workspace_id=workspace_id, connection_id=connection_id, db=db)
        ensure_acquisition_engine_entitlement(
            db, workspace_id=workspace_id, engine_key="desktop_trading", provider_code=connection.get("provider")
        )
        cookie_state = http_request.cookies.get(oauth_state_cookie_name(connection_id))
        submitted_state = oauth_request.state.get_secret_value()
        if not cookie_state or not hmac.compare_digest(submitted_state, cookie_state):
            raise HTTPException(
                status_code=409,
                detail={"code": "ctrader_oauth_state_mismatch", "message": "The cTrader callback does not match the initiating browser session. Restart authorization from this workspace."},
            )
        result = service.complete_ctrader_oauth_authorization(
            workspace_id=int(workspace_id), connection_id=str(connection_id), user_id=int(current_user.id),
            code=oauth_request.code.get_secret_value(), state=submitted_state,
        )
        cookie_secure = bool(result.pop("_oauth_cookie_secure", True))
        response.delete_cookie(
            key=oauth_state_cookie_name(connection_id), secure=cookie_secure, httponly=True,
            samesite="lax", path="/",
        )
        return result
    except CTraderOAuthAuthorizationError as exc:
        raise HTTPException(status_code=503 if exc.retryable else 409, detail={"code": exc.code, "message": exc.message}) from None
    except CTraderTokenRefreshUnavailable:
        raise HTTPException(status_code=503, detail={"code": "ctrader_token_refresh_unavailable", "message": "cTrader authorization is temporarily unavailable. Retry later."}) from None
    except CTraderTokenLifecycleError:
        raise HTTPException(status_code=503, detail={"code": "ctrader_token_lifecycle_unavailable", "message": "TTL could not securely store the cTrader token pair."}) from None
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail={"code": "ctrader_oauth_actor_mismatch", "message": str(exc)}) from None
    except KeyError:
        raise HTTPException(status_code=404, detail="cTrader Provider Connection was not found in this workspace.") from None


@router.get(
    "/{connection_id}/ctrader/oauth/accounts",
    dependencies=[Depends(_require_workspace_operator), Depends(_DESKTOP_ENGINE_MANAGE)],
    summary="List accounts granted to the current cTrader authorization",
)
@with_workspace_rls_context
def list_ctrader_oauth_accounts(
    workspace_id: int,
    connection_id: str,
    service: ProviderConnectionsService = Depends(get_provider_connections_service),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.verify.manage")),
):
    try:
        connection = service.get_connection(workspace_id=workspace_id, connection_id=connection_id, db=db)
        ensure_acquisition_engine_entitlement(
            db, workspace_id=workspace_id, engine_key="desktop_trading", provider_code=connection.get("provider")
        )
        return {"accounts": service.list_ctrader_authorized_accounts(
            workspace_id=int(workspace_id), connection_id=str(connection_id), user_id=int(current_user.id)
        )}
    except CTraderOAuthAuthorizationError as exc:
        raise HTTPException(status_code=503 if exc.retryable else 409, detail={"code": exc.code, "message": exc.message}) from None
    except CTraderTokenRefreshUnavailable:
        raise HTTPException(status_code=503, detail={"code": "ctrader_token_refresh_unavailable", "message": "cTrader token refresh is temporarily unavailable."}) from None
    except CTraderTokenLifecycleError:
        raise HTTPException(status_code=503, detail={"code": "ctrader_token_lifecycle_unavailable", "message": "TTL could not securely load the cTrader token bundle."}) from None
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail={"code": "ctrader_oauth_actor_mismatch", "message": str(exc)}) from None
    except KeyError:
        raise HTTPException(status_code=404, detail="cTrader Provider Connection was not found in this workspace.") from None


@router.post(
    "/{connection_id}/ctrader/oauth/accounts/select",
    dependencies=[Depends(_require_workspace_operator), Depends(_DESKTOP_ENGINE_MANAGE)],
    summary="Bind one granted cTrader trading account to this connection",
)
@with_workspace_rls_context
def select_ctrader_oauth_account(
    workspace_id: int,
    connection_id: str,
    oauth_request: CTraderOAuthAccountSelectionRequest,
    service: ProviderConnectionsService = Depends(get_provider_connections_service),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.verify.manage")),
):
    try:
        connection = service.get_connection(workspace_id=workspace_id, connection_id=connection_id, db=db)
        ensure_acquisition_engine_entitlement(
            db, workspace_id=workspace_id, engine_key="desktop_trading", provider_code=connection.get("provider")
        )
        return service.select_ctrader_authorized_account(
            workspace_id=int(workspace_id), connection_id=str(connection_id),
            user_id=int(current_user.id), account_id=oauth_request.ctid_trader_account_id,
        )
    except CTraderOAuthAuthorizationError as exc:
        raise HTTPException(status_code=503 if exc.retryable else 409, detail={"code": exc.code, "message": exc.message}) from None
    except CTraderTokenRefreshUnavailable:
        raise HTTPException(status_code=503, detail={"code": "ctrader_token_refresh_unavailable", "message": "cTrader token refresh is temporarily unavailable."}) from None
    except CTraderTokenLifecycleError:
        raise HTTPException(status_code=503, detail={"code": "ctrader_token_lifecycle_unavailable", "message": "TTL could not securely load the cTrader token bundle."}) from None
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail={"code": "ctrader_oauth_actor_mismatch", "message": str(exc)}) from None
    except KeyError:
        raise HTTPException(status_code=404, detail="cTrader Provider Connection was not found in this workspace.") from None


# ============================================================================
# Public Exports
# ============================================================================
__all__ = [
    "router",
]


