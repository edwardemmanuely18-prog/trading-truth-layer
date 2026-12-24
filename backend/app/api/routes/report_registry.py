from __future__ import annotations

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
)

from fastapi.responses import (
    JSONResponse,
    StreamingResponse,
)

from fastapi.responses import HTMLResponse

from app.services.report_registry.verification_page import (
    build_verification_page,
)

from app.api.deps import get_current_user
from app.models.user import User
from app.services.authorization.context.workspace_context_builder import WorkspaceContextBuilder
from app.services.authorization.engine.authorization_service import AuthorizationService
from app.services.authorization.engine.authorization_exceptions import AuthorizationError
from app.services.authorization.registry.capability_catalog import REPORT_READ
from app.services.entitlements import enforce_workspace_page_access

from io import BytesIO

from sqlalchemy.orm import Session

from app.core.db import get_db

from app.services.report_registry.repositories.report_registry_repository import (
    ReportRegistryRepository,
)

from app.services.report_registry.storage import (
    load_report,
    report_exists,
)

router = APIRouter(
    tags=["Report Registry"],
)



def _is_public_report(report) -> bool:
    """Only an explicit public designation grants unauthenticated access."""
    metadata = report.metadata_json or {}
    if "public_access" in metadata:
        return metadata.get("public_access") is True
    # Legacy public claim reports recorded claim visibility in metadata before
    # the explicit public_access reservation flag existed.
    return (
        str(metadata.get("visibility") or "").strip().upper() == "PUBLIC"
        and str(report.report_type or "").upper() == "CLAIM"
    )




# ==========================================================
# Public Verification
# ==========================================================

@router.get(
    "/report/{report_id}",
)
def verify_report(
    report_id: str,
    db: Session = Depends(get_db),
):

    repository = ReportRegistryRepository(
        db,
    )

    report = repository.get_by_report_id(
        report_id,
    )

    if report is None or not _is_public_report(report):

        raise HTTPException(

            status_code=404,

            detail="Report not found.",

        )

    html = build_verification_page(
        report,
    )

    return HTMLResponse(
        content=html,
    )


@router.get(
    "/report/{report_id}/private",
)
def verify_private_report(
    report_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Verify a restricted report after workspace authorization."""
    repository = ReportRegistryRepository(db)
    report = repository.get_by_report_id(report_id)
    if report is None or _is_public_report(report):
        raise HTTPException(status_code=404, detail="Report not found.")

    context = WorkspaceContextBuilder.build(
        db=db,
        workspace_id=report.workspace_id,
        current_user=current_user,
    )
    try:
        AuthorizationService.require_capability(context.access, REPORT_READ)
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    enforce_workspace_page_access(
        workspace_id=report.workspace_id,
        db=db,
        page="report_center",
        action="verify a private registered report",
    )
    return HTMLResponse(
        content=build_verification_page(report, include_download=False),
    )


# ==========================================================
# Download
# ==========================================================

@router.get(
    "/report/{report_id}/download",
)
def download_report(
    report_id: str,
    db: Session = Depends(get_db),
):

    repository = ReportRegistryRepository(
        db,
    )

    report = repository.get_by_report_id(
        report_id,
    )

    if report is None or not _is_public_report(report):

        raise HTTPException(

            status_code=404,

            detail="Report not found.",

        )

    if not report_exists(

        storage_key=report.storage_key,

    ):

        raise HTTPException(

            status_code=404,

            detail="Stored PDF not found.",

        )

    repository.register_download(
        report_id,
    )

    pdf = load_report(

        storage_key=report.storage_key,

    )

    return StreamingResponse(

        BytesIO(pdf),

        media_type="application/pdf",

        headers={

            "Content-Disposition":
                f'inline; filename="{report.file_name}"',

        },

    )


# ==========================================================
# Machine API
# ==========================================================

@router.get(
    "/api/report/{report_id}",
)
def report_api(
    report_id: str,
    db: Session = Depends(get_db),
):

    repository = ReportRegistryRepository(
        db,
    )

    report = repository.get_by_report_id(
        report_id,
    )

    if report is None or not _is_public_report(report):

        raise HTTPException(

            status_code=404,

            detail="Report not found.",

        )

    return {

        "report_id": report.report_id,

        "type": report.report_type,

        "status": report.status,

        "workspace_id": report.workspace_id,

        "sha256": report.sha256,

        "verification_url": report.verification_url,

        "metadata": report.metadata_json,

    }