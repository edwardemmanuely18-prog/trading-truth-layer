from __future__ import annotations

import logging
import os
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.services.workspace_settings_v2.public_trust_preferences import workspace_public_trust_preference_enabled

from app.services.artifact_integrity_v2.database import (
    ArtifactIntegrityDatabaseUnavailable,
    close_artifact_integrity_session,
    get_artifact_integrity_session,
)
from app.services.public_report_verification_v2.contracts import (
    PublicReportVerificationResponse,
    PublicReportVerificationContractError,
)
from app.services.public_report_verification_v2.verification_urls import configured_public_report_verification_origin
from app.services.public_report_verification_v2.qr_codes import (
    PublicReportVerificationQRError,
    build_public_report_verification_qr_png,
)
from app.services.public_report_verification_v2.service import (
    PublicReportVerificationUnavailable,
    public_report_verification_enabled,
    resolve_public_report_verification,
)

router = APIRouter(tags=["Public Report Verification V2"])
logger = logging.getLogger("uvicorn.error")


@router.get(
    "/public/verify/report/{report_id}",
    response_model=PublicReportVerificationResponse,
)
def get_public_report_verification_v2(report_id: str, db: Session = Depends(get_db)) -> JSONResponse:
    """Resolve one published, immutable V2 report version and its AIV2 proof."""
    integrity_db = None
    try:
        if not public_report_verification_enabled():
            raise HTTPException(status_code=404, detail="The public report was not found.")
        integrity_db = get_artifact_integrity_session()
        try:
            result = resolve_public_report_verification(integrity_db, report_id=report_id, include_workspace_id=True)
        except PublicReportVerificationContractError as exc:
            raise HTTPException(status_code=404, detail="The public report was not found.") from exc
        if result is None:
            raise HTTPException(status_code=404, detail="The public report was not found.")
        workspace_id = result.pop("_workspace_id", None)
        if workspace_id is None or not workspace_public_trust_preference_enabled(db, workspace_id=int(workspace_id), preference="public_reports_and_certificates"):
            raise HTTPException(status_code=404, detail="The public report was not found.")
        if not workspace_public_trust_preference_enabled(db, workspace_id=int(workspace_id), preference="public_artifact_verification"):
            result["artifact_integrity"] = {
                "verification_status": "NOT_VERIFIED",
                "signature_valid": None,
                "signing_key_trusted_at_issuance": None,
                "signature_algorithm": None,
                "manifest_sha256": None,
                "content_sha256": None,
                "byte_length": None,
                "media_type": None,
                "artifact_status": "UNRESOLVED",
            }
        response = PublicReportVerificationResponse(**result)
        return JSONResponse(
            content=jsonable_encoder(response.model_dump()),
            headers={
                "Cache-Control": "no-store",
                "X-TTL-Verification-Role": "PUBLIC_REPORT_REGISTRY_V2",
                "X-TTL-Artifact-Integrity": response.artifact_integrity.verification_status,
            },
        )
    except HTTPException:
        raise
    except (PublicReportVerificationUnavailable, ArtifactIntegrityDatabaseUnavailable) as exc:
        logger.warning("ttl.public_report_verification_v2.unavailable reason=%s", type(exc).__name__)
        raise HTTPException(
            status_code=503,
            detail="TTL public report verification is temporarily unavailable.",
        ) from exc
    except (SQLAlchemyError, RuntimeError, ValueError, ValidationError) as exc:
        logger.exception("ttl.public_report_verification_v2.failed reason=%s", type(exc).__name__)
        raise HTTPException(
            status_code=503,
            detail="TTL public report verification is temporarily unavailable.",
        ) from exc
    finally:
        if integrity_db is not None:
            close_artifact_integrity_session(integrity_db)


@router.get("/public/verify/report/{report_id}/qr")
def get_public_report_verification_qr_v2(report_id: str, db: Session = Depends(get_db)) -> Response:
    """Return a QR locator only for an exact currently published V2 report.

    The route re-resolves the report and its linked AIV2 proof before
    rendering. The QR is not a signature, publication credential or
    document-access grant. V1 /report routes and claim verification are
    intentionally separate.
    """
    integrity_db = None
    try:
        if not public_report_verification_enabled():
            raise HTTPException(status_code=404, detail="The public report was not found.")
        integrity_db = get_artifact_integrity_session()
        try:
            result = resolve_public_report_verification(integrity_db, report_id=report_id, include_workspace_id=True)
        except PublicReportVerificationContractError as exc:
            raise HTTPException(status_code=404, detail="The public report was not found.") from exc
        if result is None:
            raise HTTPException(status_code=404, detail="The public report was not found.")
        workspace_id = result.pop("_workspace_id", None)
        if workspace_id is None or not workspace_public_trust_preference_enabled(db, workspace_id=int(workspace_id), preference="public_reports_and_certificates"):
            raise HTTPException(status_code=404, detail="The public report was not found.")

        public_origin = configured_public_report_verification_origin()
        if not public_origin:
            raise HTTPException(
                status_code=503,
                detail="TTL public report verification QR is temporarily unavailable.",
            )
        png = build_public_report_verification_qr_png(public_origin, report_id)
        return Response(
            content=png,
            media_type="image/png",
            headers={
                "Cache-Control": "no-store",
                "X-TTL-QR-Role": "PUBLIC_REPORT_VERIFICATION_LOCATOR_V2",
                "X-TTL-QR-Proof": "NOT_CRYPTOGRAPHIC_PROOF",
            },
        )
    except HTTPException:
        raise
    except (
        PublicReportVerificationUnavailable,
        ArtifactIntegrityDatabaseUnavailable,
        PublicReportVerificationQRError,
        SQLAlchemyError,
        RuntimeError,
        ValueError,
    ) as exc:
        logger.warning("ttl.public_report_verification_v2.qr_unavailable reason=%s", type(exc).__name__)
        raise HTTPException(
            status_code=503,
            detail="TTL public report verification QR is temporarily unavailable.",
        ) from exc
    finally:
        if integrity_db is not None:
            close_artifact_integrity_session(integrity_db)
