from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from app.services.provider_reporting_engine.connection_service import (
    ProviderReportingConnectionService,
)
from app.services.provider_reporting_engine.models import (
    AcquisitionMethod,
    AuthenticationMethod,
)
from app.services.provider_reporting_engine.exceptions import (
    ConfigurationError,
    ProviderReportingError,
    UnsupportedAcquisitionMethodError,
    UnsupportedReportError,
)


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/workspaces/{workspace_id}/provider-reporting",
    tags=["Provider Reporting"],
)


def get_provider_reporting_service() -> ProviderReportingConnectionService:
    return ProviderReportingConnectionService()


class CreateReportingConnectionRequest(BaseModel):
    provider_connection_id: str = Field(min_length=1)
    acquisition_method: AcquisitionMethod
    authentication_method: AuthenticationMethod
    provider_account_id: str | None = None
    credential_reference: str | None = None
    authorized_scopes: list[str] = Field(default_factory=list)


class SynchronizeReportRequest(BaseModel):
    report_id: str = Field(min_length=1)
    period_start: datetime | None = None
    period_end: datetime | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)


class ReportingConnectionResponse(BaseModel):
    connection_id: str
    provider_connection_id: str
    workspace_id: int
    provider_id: str
    provider_account_id: str | None
    acquisition_method: str
    authentication_method: str
    authorized_scopes: list[str]
    status: str
    health: str
    capability_snapshot: dict[str, Any]
    created_at: str
    updated_at: str
    last_successful_sync: str | None
    last_sync: dict[str, Any] | None


@router.get(
    "/capabilities",
    summary="Provider Reporting Capabilities",
)
def capabilities(
    workspace_id: int,
    service: ProviderReportingConnectionService = Depends(
        get_provider_reporting_service
    ),
):
    return {
        "workspace_id": workspace_id,
        "providers": service.capabilities(),
    }


@router.get(
    "/connections",
    summary="Provider Reporting Connections",
)
def connections(
    workspace_id: int,
    service: ProviderReportingConnectionService = Depends(
        get_provider_reporting_service
    ),
):
    return {
        "workspace_id": workspace_id,
        "connections": service.list(
            workspace_id=workspace_id
        ),
    }


@router.post(
    "/connections",
    response_model=ReportingConnectionResponse,
    summary="Create Provider Reporting Connection",
)
def create_connection(
    workspace_id: int,
    request: CreateReportingConnectionRequest,
    service: ProviderReportingConnectionService = Depends(
        get_provider_reporting_service
    ),
):
    try:
        connection = service.create(
            workspace_id=workspace_id,
            provider_connection_id=request.provider_connection_id,
            acquisition_method=request.acquisition_method,
            authentication_method=request.authentication_method,
            provider_account_id=request.provider_account_id,
            credential_reference=request.credential_reference,
            authorized_scopes=request.authorized_scopes,
        )

        return service.get(
            workspace_id=workspace_id,
            reporting_connection_id=connection.connection_id,
        )

    except ProviderReportingError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc

    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc


@router.get(
    "/connections/{reporting_connection_id}",
    summary="Get Provider Reporting Connection",
)
def get_connection(
    workspace_id: int,
    reporting_connection_id: str,
    service: ProviderReportingConnectionService = Depends(
        get_provider_reporting_service
    ),
):
    try:
        return service.get(
            workspace_id=workspace_id,
            reporting_connection_id=reporting_connection_id,
        )

    except ProviderReportingError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc


@router.get(
    "/connections/{reporting_connection_id}/bridge/download",
    summary="Download Personalized MT4 Provider Reporting Bridge",
)
def download_reporting_bridge(
    workspace_id: int,
    reporting_connection_id: str,
    service: ProviderReportingConnectionService = Depends(
        get_provider_reporting_service
    ),
):
    """
    Generate and download the personalized MT4 Provider Reporting EA.

    The artifact is generated from the canonical Provider Connection's
    existing MT4 bridge pairing credential. No raw broker credentials or
    pairing tokens are returned through the JSON API.
    """
    try:
        filename, content, media_type = service.build_reporting_bridge_artifact(
            workspace_id=workspace_id,
            reporting_connection_id=reporting_connection_id,
        )

        return Response(
            content=content,
            media_type=media_type,
            headers={
                "Content-Disposition": (
                    f'attachment; filename="{filename}"'
                ),
                "Cache-Control": "no-store",
                "Pragma": "no-cache",
            },
        )

    except ProviderReportingError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc

    except (KeyError, ConfigurationError) as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc


@router.get(
    "/connections/{reporting_connection_id}/reports",
    summary="Get Reports For Reporting Connection",
)
def reports(
    workspace_id: int,
    reporting_connection_id: str,
    service: ProviderReportingConnectionService = Depends(
        get_provider_reporting_service
    ),
):
    try:
        return {
            "workspace_id": workspace_id,
            "connection_id": reporting_connection_id,
            "reports": service.reports(
                workspace_id=workspace_id,
                reporting_connection_id=reporting_connection_id,
            ),
        }

    except ProviderReportingError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc


@router.post(
    "/connections/{reporting_connection_id}/synchronize",
    summary="Synchronize Provider Report",
)
def synchronize(
    workspace_id: int,
    reporting_connection_id: str,
    request: SynchronizeReportRequest,
    service: ProviderReportingConnectionService = Depends(
        get_provider_reporting_service
    ),
):
    logger.info(
        "Provider Reporting synchronization requested | "
        "workspace=%s | reporting_connection=%s | report_id=%s | "
        "period_start=%s | period_end=%s",
        workspace_id,
        reporting_connection_id,
        request.report_id,
        request.period_start,
        request.period_end,
    )

    try:
        parameters = dict(request.parameters or {})

        result = service.synchronize(
            workspace_id=workspace_id,
            reporting_connection_id=reporting_connection_id,
            report_id=request.report_id,
            period_start=request.period_start,
            period_end=request.period_end,
            parameters=parameters,
        )

        status = (
            result.get("status")
            if isinstance(result, dict)
            else getattr(result, "status", None)
        )

        errors = (
            result.get("errors")
            if isinstance(result, dict)
            else getattr(result, "errors", None)
        )

        if errors:
            logger.error(
                "Provider Reporting synchronization returned errors | "
                "workspace=%s | reporting_connection=%s | report_id=%s | "
                "status=%s | errors=%s",
                workspace_id,
                reporting_connection_id,
                request.report_id,
                status,
                errors,
            )

        logger.info(
            "Provider Reporting synchronization completed | "
            "workspace=%s | reporting_connection=%s | report_id=%s | status=%s",
            workspace_id,
            reporting_connection_id,
            request.report_id,
            status,
        )

        return result

    except ProviderReportingError as exc:
        logger.exception(
            "Provider Reporting synchronization failed with a controlled "
            "ProviderReportingError | workspace=%s | reporting_connection=%s | "
            "report_id=%s",
            workspace_id,
            reporting_connection_id,
            request.report_id,
        )

        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc

    except Exception as exc:
        logger.exception(
            "Provider Reporting synchronization failed unexpectedly | "
            "workspace=%s | reporting_connection=%s | report_id=%s | "
            "exception_type=%s | message=%s",
            workspace_id,
            reporting_connection_id,
            request.report_id,
            type(exc).__name__,
            str(exc),
        )

        raise HTTPException(
            status_code=502,
            detail=(
                "Provider report synchronization failed at the backend "
                f"exception boundary: {type(exc).__name__}: {exc}"
            ),
        ) from exc