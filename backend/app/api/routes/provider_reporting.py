from __future__ import annotations


from app.api.workspace_rls_scope import with_workspace_rls_context
from app.api.deps import get_current_user
from app.models.user import User
import logging
from datetime import datetime
from uuid import uuid4
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, Request
from sqlalchemy.orm import Session

from app.api.authorization_v2_deps import (
    require_v2_capability_and_optional_entitlement,
    require_optional_mapped_entitlement,
)
from app.api.acquisition_entitlement import (
    ensure_acquisition_adapter_access,
    entitlements_v2_enabled,
    is_acquisition_adapter_available,
)
from app.core.db import get_db
from app.services.artifact_integrity_v2.request_bootstrap import (
    BOOTSTRAP_CONTEXT_SESSION_INFO_KEY,
    get_provider_reporting_artifact_integrity_runtime,
)
from app.services.artifact_integrity_v2.producer_runtime import resolve_artifact_integrity_runtime
from app.services.authorization_v2.capabilities import (
    PROVIDER_REPORTING_READ,
    PROVIDER_REPORTING_MANAGE,
)
from pydantic import BaseModel, Field

from app.services.provider_reporting_engine.connection_service import (
    ProviderReportingConnectionService,
)
from app.services.provider_reporting_engine.artifact_integrity_bridge import (
    resolve_provider_reporting_artifact_classification,
)
from app.services.provider_connections.service import provider_connections_service
from app.services.provider_reporting_engine.models import (
    AcquisitionMethod,
    AuthenticationMethod,
)
from app.services.provider_reporting_engine.exceptions import (
    ConfigurationError,
    ProviderReportingError,
    ProviderReportingArtifactIntegrityError,
    UnsupportedAcquisitionMethodError,
    UnsupportedReportError,
)


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/workspaces/{workspace_id}/provider-reporting",
    tags=["Provider Reporting"],
)

_PROVIDER_REPORTING_READ = require_v2_capability_and_optional_entitlement(
    PROVIDER_REPORTING_READ, "feature.evidence.acquisition.engine.reporting"
)
_PROVIDER_REPORTING_MANAGE = require_v2_capability_and_optional_entitlement(
    PROVIDER_REPORTING_MANAGE, "feature.evidence.acquisition.engine.reporting"
)
_MANUAL_ACQUISITION_ACCESS = require_optional_mapped_entitlement(
    "feature.evidence.acquisition.manual",
    "operation",
    "provider_reporting.synchronize.manual_upload",
)


def _record_provider_reporting_notification(
    db: Session,
    *,
    workspace_id: int,
    reporting_connection_id: str,
    provider_id: str | None,
    report_id: str,
    result: Any,
    operation_id: str,
    failed: bool = False,
) -> None:
    """Best-effort notification after Provider Reporting outcome is known."""
    try:
        from app.services.provider_reporting_engine.notifications import (
            publish_provider_reporting_sync_notification,
        )

        published = publish_provider_reporting_sync_notification(
            db,
            workspace_id=int(workspace_id),
            reporting_connection_id=str(reporting_connection_id),
            provider_id=provider_id,
            report_id=report_id,
            result=result,
            failed=failed,
            operation_id=operation_id,
        )
        db.commit()
        logger.info(
            "Provider Reporting notification processed: workspace_id=%s event_type=%s outcome=%s result=%s",
            int(workspace_id),
            published.publication.source_event_type,
            published.outcome,
            published.publication.enqueue_result.result_code,
        )
    except Exception:
        db.rollback()
        logger.exception(
            "Provider Reporting outcome recorded but Notifications V2 publication failed: workspace_id=%s connection_id=%s",
            int(workspace_id),
            str(reporting_connection_id),
        )


def _ensure_reporting_adapter(db: Session, workspace_id: int, provider_code: str) -> None:
    ensure_acquisition_adapter_access(
        db, workspace_id=workspace_id, engine_key="reporting", provider_code=provider_code
    )


def _filter_reporting_items(db: Session, workspace_id: int, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not entitlements_v2_enabled():
        return rows
    return [
        row for row in rows
        if is_acquisition_adapter_available(
            db, workspace_id=workspace_id, engine_key="reporting", provider_code=row.get("provider_id") or row.get("provider")
        )
    ]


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
    dependencies=[Depends(_PROVIDER_REPORTING_READ)],
)
@with_workspace_rls_context
def capabilities(
    workspace_id: int,
    service: ProviderReportingConnectionService = Depends(
        get_provider_reporting_service
    ),
    db: Session = Depends(get_db),
):
    return {
        "workspace_id": workspace_id,
        "providers": _filter_reporting_items(db, workspace_id, service.capabilities()),
    }


@router.get(
    "/connections",
    summary="Provider Reporting Connections",
    dependencies=[Depends(_PROVIDER_REPORTING_READ)],
)
@with_workspace_rls_context
def connections(
    workspace_id: int,
    service: ProviderReportingConnectionService = Depends(
        get_provider_reporting_service
    ),
    db: Session = Depends(get_db),
):
    return {
        "workspace_id": workspace_id,
        "connections": _filter_reporting_items(
            db, workspace_id, service.list(workspace_id=workspace_id)
        ),
    }


@router.post(
    "/connections",
    response_model=ReportingConnectionResponse,
    summary="Create Provider Reporting Connection",
    dependencies=[Depends(_PROVIDER_REPORTING_MANAGE)],
)
@with_workspace_rls_context
def create_connection(
    workspace_id: int,
    request: CreateReportingConnectionRequest,
    service: ProviderReportingConnectionService = Depends(
        get_provider_reporting_service
    ),
    db: Session = Depends(get_db),
):
    try:
        if entitlements_v2_enabled():
            provider_connection = provider_connections_service.get_connection(
                workspace_id=workspace_id, connection_id=request.provider_connection_id
            )
            _ensure_reporting_adapter(db, workspace_id, str(provider_connection.get("provider") or ""))
        connection = service.create(
            workspace_id=workspace_id,
            provider_connection_id=request.provider_connection_id,
            acquisition_method=request.acquisition_method,
            authentication_method=request.authentication_method,
            provider_account_id=request.provider_account_id,
            credential_reference=request.credential_reference,
            authorized_scopes=request.authorized_scopes,
        )

        result = service.get(
            workspace_id=workspace_id,
            reporting_connection_id=connection.connection_id,
        )
        if entitlements_v2_enabled():
            _ensure_reporting_adapter(db, workspace_id, str(result.get("provider_id") or ""))
        return result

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
    dependencies=[Depends(_PROVIDER_REPORTING_READ)],
)
@with_workspace_rls_context
def get_connection(
    workspace_id: int,
    reporting_connection_id: str,
    service: ProviderReportingConnectionService = Depends(
        get_provider_reporting_service
    ),
    db: Session = Depends(get_db),
):
    try:
        result = service.get(
            workspace_id=workspace_id,
            reporting_connection_id=reporting_connection_id,
        )
        if entitlements_v2_enabled():
            _ensure_reporting_adapter(db, workspace_id, str(result.get("provider_id") or ""))
        return result

    except ProviderReportingError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc


@router.get(
    "/connections/{reporting_connection_id}/bridge/download",
    summary="Download Personalized MT4 Provider Reporting Bridge",
    dependencies=[Depends(_PROVIDER_REPORTING_MANAGE)],
)
@with_workspace_rls_context
def download_reporting_bridge(
    workspace_id: int,
    reporting_connection_id: str,
    service: ProviderReportingConnectionService = Depends(
        get_provider_reporting_service
    ),
    db: Session = Depends(get_db),
):
    """
    Generate and download the personalized MT4 Provider Reporting EA.

    The artifact is generated from the canonical Provider Connection's
    existing MT4 bridge pairing credential. No raw broker credentials or
    pairing tokens are returned through the JSON API.
    """
    try:
        if entitlements_v2_enabled():
            reporting_connection = service.get(
                workspace_id=workspace_id, reporting_connection_id=reporting_connection_id
            )
            _ensure_reporting_adapter(db, workspace_id, str(reporting_connection.get("provider_id") or ""))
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
    dependencies=[Depends(_PROVIDER_REPORTING_READ)],
)
@with_workspace_rls_context
def reports(
    workspace_id: int,
    reporting_connection_id: str,
    service: ProviderReportingConnectionService = Depends(
        get_provider_reporting_service
    ),
    db: Session = Depends(get_db),
):
    try:
        if entitlements_v2_enabled():
            reporting_connection = service.get(
                workspace_id=workspace_id, reporting_connection_id=reporting_connection_id
            )
            _ensure_reporting_adapter(db, workspace_id, str(reporting_connection.get("provider_id") or ""))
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
    dependencies=[Depends(_PROVIDER_REPORTING_MANAGE)],
)
@with_workspace_rls_context
def synchronize(
    workspace_id: int,
    reporting_connection_id: str,
    request: SynchronizeReportRequest,
    http_request: Request,
    current_user: User = Depends(get_current_user),
    service: ProviderReportingConnectionService = Depends(
        get_provider_reporting_service
    ),
    db: Session = Depends(get_db),
    artifact_integrity_runtime_binding: Any = Depends(
        get_provider_reporting_artifact_integrity_runtime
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

    operation_id = str(uuid4())
    sync_started = False
    reporting_connection = None
    try:
        # Preserve the original lookup boundary: the extra preflight lookup is
        # performed only when the acquisition entitlement gate is enabled.
        if entitlements_v2_enabled():
            reporting_connection = service.get(
                workspace_id=workspace_id, reporting_connection_id=reporting_connection_id
            )
            _ensure_reporting_adapter(db, workspace_id, str(reporting_connection.get("provider_id") or ""))
            if str(reporting_connection.get("acquisition_method") or "").strip().upper() == AcquisitionMethod.MANUAL_UPLOAD.value:
                _MANUAL_ACQUISITION_ACCESS(
                    workspace_id=workspace_id,
                    request=http_request,
                    current_user=current_user,
                    db=db,
                )
        try:
            artifact_integrity_runtime = resolve_artifact_integrity_runtime(
                db,
                workspace_id,
            )
        except Exception as exc:
            raise ProviderReportingArtifactIntegrityError(
                "The request-bound Provider Reporting Artifact Integrity runtime is unavailable."
            ) from exc

        artifact_integrity_classification = None
        if artifact_integrity_runtime is not None:
            if artifact_integrity_runtime_binding is not artifact_integrity_runtime:
                raise ProviderReportingArtifactIntegrityError(
                    "The Provider Reporting Artifact Integrity dependency did not resolve the exact bound runtime."
                )
            bootstrap_context = db.info.get(BOOTSTRAP_CONTEXT_SESSION_INFO_KEY)
            if (
                not isinstance(bootstrap_context, dict)
                or bootstrap_context.get("producer") != "PROVIDER_REPORTING"
                or bootstrap_context.get("actor_user_id") != current_user.id
                or bootstrap_context.get("workspace_id") != workspace_id
            ):
                raise ProviderReportingArtifactIntegrityError(
                    "The Provider Reporting Artifact Integrity runtime binding does not match the authorized actor/workspace."
                )
            artifact_integrity_classification = resolve_provider_reporting_artifact_classification()

        parameters = dict(request.parameters or {})

        sync_started = True
        result = service.synchronize(
            workspace_id=workspace_id,
            reporting_connection_id=reporting_connection_id,
            report_id=request.report_id,
            period_start=request.period_start,
            period_end=request.period_end,
            parameters=parameters,
            artifact_integrity_runtime=artifact_integrity_runtime,
            artifact_integrity_actor_user_id=(current_user.id if artifact_integrity_runtime is not None else None),
            artifact_integrity_classification=artifact_integrity_classification,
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
                "status=%s | error_count=%s",
                workspace_id,
                reporting_connection_id,
                request.report_id,
                status,
                (len(errors) if isinstance(errors, (list, tuple)) else 1),
            )

        logger.info(
            "Provider Reporting synchronization completed | "
            "workspace=%s | reporting_connection=%s | report_id=%s | status=%s",
            workspace_id,
            reporting_connection_id,
            request.report_id,
            status,
        )

        _record_provider_reporting_notification(
            db,
            workspace_id=workspace_id,
            reporting_connection_id=reporting_connection_id,
            provider_id=(reporting_connection or {}).get("provider_id") or (
                result.get("provider") if isinstance(result, dict) else None
            ),
            report_id=request.report_id,
            result=result,
            operation_id=operation_id,
        )
        return result

    except ProviderReportingArtifactIntegrityError as exc:
        if sync_started:
            _record_provider_reporting_notification(
                db,
                workspace_id=workspace_id,
                reporting_connection_id=reporting_connection_id,
                provider_id=(reporting_connection or {}).get("provider_id"),
                report_id=request.report_id,
                result={"status": "FAILED"},
                operation_id=operation_id,
                failed=True,
            )
        logger.error(
            "Provider Reporting Artifact Integrity closure failed | workspace=%s | reporting_connection=%s | error_type=%s",
            workspace_id,
            reporting_connection_id,
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=503,
            detail="Provider Report artifact preservation is unavailable; synchronization was not completed.",
        ) from exc

    except ProviderReportingError as exc:
        if sync_started:
            _record_provider_reporting_notification(
                db,
                workspace_id=workspace_id,
                reporting_connection_id=reporting_connection_id,
                provider_id=(reporting_connection or {}).get("provider_id"),
                report_id=request.report_id,
                result={"status": "FAILED"},
                operation_id=operation_id,
                failed=True,
            )
        logger.error(
            "Provider Reporting synchronization rejected | workspace=%s | "
            "reporting_connection=%s | report_id=%s | error_type=%s",
            workspace_id,
            reporting_connection_id,
            request.report_id,
            type(exc).__name__,
        )

        raise HTTPException(
            status_code=400,
            detail="Provider report synchronization could not be completed.",
        ) from exc

    except Exception as exc:
        if sync_started:
            _record_provider_reporting_notification(
                db,
                workspace_id=workspace_id,
                reporting_connection_id=reporting_connection_id,
                provider_id=(reporting_connection or {}).get("provider_id"),
                report_id=request.report_id,
                result={"status": "FAILED"},
                operation_id=operation_id,
                failed=True,
            )
        logger.error(
            "Provider Reporting synchronization failed | workspace=%s | "
            "reporting_connection=%s | report_id=%s | exception_type=%s",
            workspace_id,
            reporting_connection_id,
            request.report_id,
            type(exc).__name__,
        )

        raise HTTPException(
            status_code=502,
            detail="Provider report synchronization failed.",
        ) from exc