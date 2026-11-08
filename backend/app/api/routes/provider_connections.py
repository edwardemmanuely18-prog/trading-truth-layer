"""
Trading Truth Layer (TTL)
Provider Connections API
Canonical API for the institutional
Provider Connections domain.
"""


from __future__ import annotations

from typing import Any
from fastapi import APIRouter
from fastapi import Depends
from fastapi import HTTPException
from fastapi.responses import Response

from pydantic import BaseModel, Field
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
from app.services.provider_connections.credential_references import CredentialReferenceError

from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges.mt4_bridge import MT4BridgeError

from app.services.provider_connections.models import (
    DesktopConnectionCreateResponse,
    ProviderConnectionDetailResponse,
    DesktopConnectionVerificationResponse,
)


# ============================================================================
# Router
# ============================================================================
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

router = APIRouter(
    prefix="/workspaces/{workspace_id}/provider-connections",
    tags=["Provider Connections"],
    dependencies=[Depends(_require_workspace_member)],
)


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

def overview(
    workspace_id: int,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
):

    return service.overview(
        workspace_id,
    )


# ============================================================================
# Engines
# ============================================================================
@router.get(
    "/engines",
    summary="Provider Connection Engines",
)

def engines(
    workspace_id: int,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
):

    return service.engines(workspace_id)



# ============================================================================
# Connections
# ============================================================================
@router.get(
    "/connections",
    summary="Provider Connections",
)

def connections(
    workspace_id: int,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
):

    return service.connections(
        workspace_id,
    )


# ============================================================================
# Activity
# ============================================================================

@router.get(
    "/activity",
    summary="Provider Connection Activity",
)

def activity(
    workspace_id: int,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
):

    return service.activity(workspace_id)


# ============================================================================
# Connection Detail
# ============================================================================
@router.get(
    "/{connection_id}",
    response_model=ProviderConnectionDetailResponse,
    summary="Provider Connection Detail",
)

def get_connection(
    workspace_id: int,
    connection_id: str,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
):

    try:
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
    dependencies=[Depends(_require_workspace_operator)],
    summary="Test Desktop Provider Connection",
)

def test_desktop_connection(
    workspace_id: int,
    request: DesktopConnectionRequest,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
):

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
    except CredentialReferenceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post(
    "/desktop/create",
    dependencies=[Depends(_require_workspace_operator)],
    response_model=DesktopConnectionCreateResponse,
    summary="Create Desktop Provider Connection",
)

def create_desktop_connection(
    workspace_id: int,
    request: DesktopConnectionRequest,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
):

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
        )
    except CredentialReferenceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

# ============================================================================
# Desktop Bridge Artifact
# ============================================================================
@router.get(
    "/{connection_id}/bridge/download",
    summary="Download Provider Desktop Bridge Artifact",
)

def download_desktop_bridge(
    workspace_id: int,
    connection_id: str,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
):

    """Return a connection-scoped downloadable bridge artifact.
    LOCAL_BRIDGE providers such as NinjaTrader intentionally reuse their
    installed native bridge and do not use this artifact route.
    """
    try:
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
    dependencies=[Depends(_require_workspace_operator)],
    summary="Test Financial Provider Connection",
)

def test_financial_connection(
    workspace_id: int,
    request: FinancialConnectionRequest,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
):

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
    dependencies=[Depends(_require_workspace_operator)],
    summary="Create Financial Provider Connection",
)

def create_financial_connection(
    workspace_id: int,
    request: FinancialConnectionRequest,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
):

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


# ============================================================================
# Gateway Engine
# ============================================================================

@router.post(
    "/gateway/test",
    dependencies=[Depends(_require_workspace_operator)],
    summary="Test Gateway Provider Connection",
)

def test_gateway_connection(
    workspace_id: int,
    request: GatewayConnectionRequest,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
):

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
    dependencies=[Depends(_require_workspace_operator)],
    summary="Create Gateway Provider Connection",
)

def create_gateway_connection(
    workspace_id: int,
    request: GatewayConnectionRequest,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
):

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
        )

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


# ============================================================================
# Synchronization
# ============================================================================

@router.post(
    "/{connection_id}/synchronize",
    dependencies=[Depends(_require_workspace_operator)],
    summary="Synchronize Provider Connection",
)

def synchronize_connection(
    workspace_id: int,
    connection_id: str,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
):
    """
    Trigger institutional evidence acquisition for an
    authenticated provider connection.
    """
    try:
        return service.synchronize_connection(
            workspace_id=workspace_id,
            connection_id=connection_id,
        )

    except MT4BridgeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


# ============================================================================
# Desktop Verification
# ============================================================================

@router.post(
    "/{connection_id}/verify",
    dependencies=[Depends(_require_workspace_operator)],
    summary="Verify Provider Connection",
)

def verify_provider_connection(
    workspace_id: int,
    connection_id: str,
    service: ProviderConnectionsService = Depends(
        get_provider_connections_service,
    ),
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


# ============================================================================
# Public Exports
# ============================================================================
__all__ = [
    "router",
]
