"""
Trading Truth Layer (TTL)
Provider Connections API
Canonical API for the institutional
Provider Connections domain.
"""


from __future__ import annotations

import logging
import hmac
from uuid import uuid4

from app.api.workspace_rls_scope import with_workspace_rls_context
from app.api.route_policy_dependencies import require_route_policy
from app.api.authorization_v2_deps import require_v2_capability_and_optional_entitlement, require_v2_optional_mapped_entitlement
from app.api.acquisition_entitlement import (
    ensure_acquisition_adapter_access,
    entitlements_v2_enabled,
    is_acquisition_engine_entitled,
    normalize_engine_key,
    normalize_provider_code,
    available_acquisition_providers,
)
from app.services.authorization_v2.capabilities import EVIDENCE_ACQUISITION_READ, EVIDENCE_ACQUISITION_MANAGE
from app.services.entitlements_v2.contracts import EntitlementError
from dataclasses import asdict, is_dataclass
from typing import Any
from fastapi import APIRouter
from fastapi import Body
from fastapi import Depends
from fastapi import HTTPException
from fastapi import Request
from fastapi.responses import JSONResponse, Response

from pydantic import BaseModel, Field, SecretStr
from sqlalchemy.orm import Session

from app.api.deps import (
    get_current_user,
    require_workspace_member as _check_workspace_member,
    require_workspace_operator_or_owner as _check_workspace_operator,
)
from app.core.db import get_db
from app.models.user import User

from app.services.provider_connections.service import (
    ProviderConnectionsService,
    provider_connections_service,
)
from app.services.provider_connections.notifications import (
    publish_provider_connection_sync_notification,
)
from app.services.provider_connections.provider_dependencies import (
    ProviderDependencyUnavailable,
)
from app.services.provider_connections.credential_references import CredentialReferenceError
from app.services.provider_connections.ctrader_oauth_authorization import (
    CTraderOAuthAuthorizationError,
    oauth_state_cookie_name,
)
from app.services.provider_connections.ctrader_token_lifecycle import (
    CTraderTokenLifecycleError,
    CTraderReauthorizationRequired,
    CTraderTokenRefreshUnavailable,
    DEFAULT_EXPIRES_IN_SECONDS,
)
from app.services.evidence_acquisition.desktop_trading_engine.adapters.ctrader_adapter import (
    CTraderAuthorizationError,
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges.mt4_bridge import MT4BridgeError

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
        provider_code = normalize_provider_code(connection.get("provider"))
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


def _ensure_connection_engine(db: Session, workspace_id: int, service: ProviderConnectionsService, connection_id: str) -> dict[str, Any]:
    connection = service.get_connection(workspace_id=workspace_id, connection_id=connection_id)
    engine_key = _connection_engine_key(connection)
    if not engine_key:
        raise HTTPException(status_code=403, detail={"code": "acquisition_connection_engine_unknown", "message": "The persisted provider connection has no recognized engine."})
    ensure_acquisition_adapter_access(
        db, workspace_id=workspace_id, engine_key=engine_key, provider_code=connection.get("provider")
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
    Provider-specific credentials are interpreted by the Financial Engine.
    The API never returns credential material.
    """
    provider: str
    connection_name: str
    environment: str
    synchronization_profile: str = "institutional"
    evidence_categories: list[str] = []
    credentials: dict[str, Any]



class GatewayConnectionRequest(BaseModel):
    """
    Canonical request contract shared by Gateway test/create operations.
    The Gateway route layer remains provider-neutral. Provider-specific
    interpretation belongs to ProviderConnectionsService and the Gateway
    Engine.

    """
    provider: str
    connection_name: str
    environment: str
    synchronization_profile: str
    evidence_categories: list[str]
    credentials: dict[str, Any]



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
    overview = service.overview(workspace_id, connections=visible_connections)
    if not entitlements_v2_enabled():
        return overview
    data = asdict(overview) if is_dataclass(overview) else dict(overview)
    engine_aliases = {
        "desktop": "desktop_trading",
        "gateway": "gateway",
        "financial": "financial",
    }
    original_engines = data.get("engines") or {}
    visible_engines: dict[str, dict[str, Any]] = {}
    for display_key, engine_key in engine_aliases.items():
        if not is_acquisition_engine_entitled(
            db, workspace_id=workspace_id, engine_key=engine_key
        ):
            continue
        # The provider count reports operationally validated adapters; zero
        # must not suppress read-only visibility of an entitled engine.
        providers = available_acquisition_providers(
            db, workspace_id=workspace_id, engine_key=engine_key
        )
        rows = [
            row for row in visible_connections
            if normalize_engine_key(row.get("engine")) == engine_key
        ]
        configured = len(rows)
        active = sum(bool(row.get("connected")) for row in rows)
        healthy = sum(str(row.get("health") or "").lower() == "healthy" for row in rows)
        synchronizing = sum(str(row.get("status") or "").lower() == "synchronizing" for row in rows)
        previous = dict(original_engines.get(display_key) or {})
        visible_engines[display_key] = {
            "name": previous.get("name", display_key),
            "display_name": previous.get("display_name", display_key.replace("_", " ").title()),
            "supported_providers": len(providers),
            "configured_provider_types": _configured_provider_type_count(rows),
            "operational_ready": bool(providers) and engine_key != "financial",
            "operational_status": (
                "reserved"
                if engine_key == "financial"
                else "ready" if providers else "pending"
            ),
            "configured_connections": configured,
            "active_connections": active,
            "synchronizing_connections": synchronizing,
            "healthy_connections": healthy,
            "initialized": configured > 0,
            "running": active > 0,
            "healthy": configured > 0 and healthy == configured,
        }
    data["engines"] = visible_engines
    summary = dict(data.get("summary") or {})
    summary["supported_providers"] = sum(int(item["supported_providers"]) for item in visible_engines.values())
    summary["configured_provider_types"] = _configured_provider_type_count(visible_connections)
    summary["configured_connections"] = sum(int(item["configured_connections"]) for item in visible_engines.values())
    summary["evidence_packages"] = _connection_evidence_package_count(visible_connections)
    summary["verified_connections"] = sum(
        bool(row.get("verified")) for row in visible_connections
    )
    summary["healthy_connections"] = sum(int(item["healthy_connections"]) for item in visible_engines.values())
    summary["synchronizing"] = sum(int(item["synchronizing_connections"]) for item in visible_engines.values())
    data["summary"] = summary
    return data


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
        # An entitled engine remains visible while its adapter catalogue is
        # pending; supported_providers continues to reflect validated adapters.
        provider_codes = available_acquisition_providers(
            db, workspace_id=workspace_id, engine_key=engine_key
        )
        engine_connections = [
            connection
            for connection in readonly_connections
            if normalize_engine_key(connection.get("engine")) == engine_key
        ]
        visible.append({
            **row,
            "supported_providers": len(provider_codes),
            "configured_provider_types": _configured_provider_type_count(engine_connections),
            "operational_ready": bool(provider_codes) and engine_key != "financial",
            "operational_status": (
                "reserved"
                if engine_key == "financial"
                else "ready" if provider_codes else "pending"
            ),
        })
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
            return _ensure_connection_read_access(
                db, workspace_id, service, connection_id
            )
        return service.get_connection(
            workspace_id=workspace_id,
            connection_id=connection_id,
        )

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
    ensure_acquisition_adapter_access(db, workspace_id=workspace_id, engine_key="desktop_trading", provider_code=request.provider)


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
    ensure_acquisition_adapter_access(db, workspace_id=workspace_id, engine_key="desktop_trading", provider_code=request.provider)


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
# Desktop Bridge Artifact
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
            _ensure_connection_engine(db, workspace_id, service, connection_id)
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
        )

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
            db=db,
            actor_user_id=int(current_user.id),
        )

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
    ensure_acquisition_adapter_access(db, workspace_id=workspace_id, engine_key="gateway", provider_code=request.provider)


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
        )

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
    ensure_acquisition_adapter_access(db, workspace_id=workspace_id, engine_key="gateway", provider_code=request.provider)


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
            db=db,
            actor_user_id=int(current_user.id),
        )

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
    "/{connection_id}/synchronize",
    dependencies=[Depends(_require_workspace_operator), Depends(require_v2_capability_and_optional_entitlement(EVIDENCE_ACQUISITION_MANAGE, "feature.evidence.acquisition.provider_connections.manage"))],
    summary="Synchronize Provider Connection",
)

@with_workspace_rls_context
def synchronize_connection(
    workspace_id: int,
    connection_id: str,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
    db: Session = Depends(get_db),
    _route_policy: Any = Depends(require_route_policy("workspace.provider_connections.synchronize.manage")),
):
    """
    Trigger institutional evidence acquisition for an
    authenticated provider connection.
    """
    if entitlements_v2_enabled():
        _ensure_connection_engine(db, workspace_id, service, connection_id)

    # Capture only non-secret connection metadata before acquisition. The
    # authenticated workspace operator is derived from verified RLS context.
    connection_context = service.get_connection(
        workspace_id=int(workspace_id),
        connection_id=str(connection_id),
    )
    operation_id = str(uuid4())

    try:
        synchronization_result = service.synchronize_connection(
            workspace_id=workspace_id,
            connection_id=connection_id,
        )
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
        raise HTTPException(status_code=409, detail=str(exc)) from exc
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
    Execute verification through the engine that owns the
    persisted Provider Connection.
    """
    try:
        connection = service.get_connection(
            workspace_id=workspace_id,
            connection_id=connection_id,
        )
        if ctrader_tokens is not None:
            if str(connection.get("provider", "")).strip().lower() != "ctrader":
                raise HTTPException(status_code=400, detail="OAuth token bootstrap is supported only for cTrader connections.")
            service.set_ctrader_oauth_tokens(
                workspace_id=int(workspace_id),
                connection_id=str(connection_id),
                access_token=ctrader_tokens.access_token.get_secret_value(),
                refresh_token=ctrader_tokens.refresh_token.get_secret_value(),
                expires_in=int(ctrader_tokens.expires_in),
                user_id=int(current_user.id),
            )
        if entitlements_v2_enabled():
            _ensure_connection_engine(db, workspace_id, service, connection_id)

        engine = str(
            connection.get(
                "engine",
                "",
            )
        ).strip().lower()

        if engine in {
            "gateway",
            "gateway_trading_engine",
        }:

            return service.verify_gateway_connection(
                workspace_id=workspace_id,
                connection_id=connection_id,
            )

        if engine in {
            "desktop",
            "desktop_trading_engine",
        }:

            return service.verify_desktop_connection(
                workspace_id=workspace_id,
                connection_id=connection_id,
            )

        if engine in {
            "financial",
            "financial_engine",
        }:

            return service.verify_financial_connection(
                workspace_id=workspace_id,
                connection_id=connection_id,
            )

        raise HTTPException(
            status_code=400,
            detail=(
                "Unsupported provider connection engine: "
                f"{engine or 'unknown'}"
            ),
        )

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


# ==========================================================================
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
        connection = service.get_connection(workspace_id=workspace_id, connection_id=connection_id)
        ensure_acquisition_adapter_access(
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
        connection = service.get_connection(workspace_id=workspace_id, connection_id=connection_id)
        ensure_acquisition_adapter_access(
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
        connection = service.get_connection(workspace_id=workspace_id, connection_id=connection_id)
        ensure_acquisition_adapter_access(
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
        connection = service.get_connection(workspace_id=workspace_id, connection_id=connection_id)
        ensure_acquisition_adapter_access(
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
