from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse, Response
import logging
import re
from uuid import UUID
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.rls_context import set_rls_context
from app.services.artifact_integrity_v2.database import get_artifact_integrity_session, close_artifact_integrity_session
from app.core.rate_limit import limiter
from app.services.public_trust_layer_v2.services.publication_governance_service import resolve_recipient_content
from app.services.public_trust_layer_v2.services.recipient_file_access_service import consume_file_access_token, PTLFileAccessError
from app.services.workspace_settings_v2.public_trust_preferences import WorkspacePublicTrustPreferenceDisabled
from app.services.public_report_verification_v2.report_publication_approval import (
    PTLReportReviewConflict,
    PTLReportReviewNotFound,
    _load_review,
    _status_from_events,
)
from app.services.public_trust_layer_v2.services.artifact_errors import (
    PTLArtifactNotFound,
    PTLArtifactSourceUnavailable,
    PTLArtifactConflict,
    PTLArtifactValidationError,
)


router = APIRouter(tags=["Public Trust Layer Recipient Access"])
logger = logging.getLogger(__name__)


@router.get("/public-trust-layer/recipient-content")
@limiter.limit("60/minute")
def get_ptl_recipient_content(
    request: Request,
    recipient_token: str | None = Header(default=None, alias="X-PTL-Recipient-Token"),
    recipient_reference: str | None = Header(default=None, alias="X-PTL-Recipient-Reference"),
    db: Session = Depends(get_db),
):
    """Return only the approved disclosure projection for a matching bearer grant and, for non-public audiences, opaque recipient registry reference."""
    if not recipient_token:
        raise HTTPException(status_code=404, detail={"code": "ptl_recipient_content_unavailable", "message": "The requested disclosure is unavailable."})
    try:
        content = resolve_recipient_content(db, recipient_token, recipient_reference)
    except Exception as exc:
        # Never include bearer material or database details in the response.
        raise HTTPException(status_code=503, detail={"code": "ptl_recipient_access_unavailable", "message": "Recipient access is temporarily unavailable."}) from exc
    if content is None:
        raise HTTPException(status_code=404, detail={"code": "ptl_recipient_content_unavailable", "message": "The requested disclosure is unavailable."})
    return JSONResponse(
        content=content,
        headers={
            "Cache-Control": "private, no-store, max-age=0",
            "Pragma": "no-cache",
            "X-Robots-Tag": "noindex, nofollow",
            "Referrer-Policy": "no-referrer",
            "Vary": "X-PTL-Recipient-Token, X-PTL-Recipient-Reference",
        },
    )


@router.get("/public-trust-layer/recipient-file")
@limiter.limit("10/minute")
def get_ptl_recipient_file(
    request: Request,
    recipient_file_token: str | None = Header(default=None, alias="X-PTL-Recipient-File-Token"),
    recipient_reference: str | None = Header(default=None, alias="X-PTL-Recipient-Reference"),
    db: Session = Depends(get_db),
):
    """Redeem one recipient-bound file capability and return one exact private artifact."""
    if not recipient_file_token or not recipient_reference:
        logger.warning("PTL recipient download denied: stage=credential_headers reason=missing_required_header")
        raise HTTPException(
            status_code=404,
            detail={"code": "ptl_recipient_file_credentials_unavailable", "message": "The recipient credentials could not be accepted."},
        )

    integrity_db = None
    grant = None
    stage = "CREDENTIAL_REDEMPTION"
    try:
        # Redemption validates the hashed bearer token and exact recipient
        # reference, consumes the grant and opens a transaction-local workspace
        # scope. The token can be replayed only if this transaction is rolled back.
        grant = consume_file_access_token(
            db, token=recipient_file_token, recipient_reference=recipient_reference
        )
        if grant is None:
            logger.warning("PTL recipient download denied: stage=%s reason=token_or_recipient_reference_not_accepted", stage)
            raise HTTPException(
                status_code=404,
                detail={"code": "ptl_recipient_file_credentials_unavailable", "message": "The recipient credentials could not be accepted. They may be incorrect, expired, revoked or already redeemed."},
            )

        stage = "PUBLICATION_LEDGER"
        # The database bearer resolver consumes only an active direct grant
        # and rechecks the publication registry. Re-verify the complete
        # immutable publication-review event hash chain here before private
        # bytes are read; this remains in the same transaction so any failure
        # rolls the provisional consumption back.
        try:
            review_id = UUID(str(grant.get("publication_review_id") or ""))
            review, review_events = _load_review(
                db,
                workspace_id=int(grant["workspace_id"]),
                review_id=review_id,
            )
        except (ValueError, PTLReportReviewConflict, PTLReportReviewNotFound) as exc:
            raise PTLFileAccessError("The bound report publication approval ledger is unavailable or invalid.") from exc

        if (
            len(review_events) != 3
            or _status_from_events(review_events) != "APPROVED_FOR_PUBLICATION"
            or str(review["review_id"]) != str(grant["publication_review_id"])
            or str(review["public_report_id"]) == ""
            or str(review["source_type"]) != "ALLOCATOR_DUE_DILIGENCE_REPORT"
            or str(review["report_type"]) != "ALLOCATOR_DUE_DILIGENCE_REPORT"
            or str(review["ptl_artifact_id"]) != str(grant["artifact_id"])
            or int(review["ptl_artifact_version"]) != int(grant["artifact_version"])
        ):
            raise PTLFileAccessError("The report no longer satisfies its exact publication approval chain.")

        stage = "REPORT_PUBLICATION_STATE"
        live_state = db.execute(text("""
            SELECT
              EXISTS (
                SELECT 1 FROM public.ttl_public_report_registry_events_v2
                 WHERE workspace_id=:workspace_id
                   AND report_id=:report_id AND event_type='PUBLISHED'
              ) AS published,
              EXISTS (
                SELECT 1 FROM public.ttl_public_report_registry_events_v2
                 WHERE workspace_id=:workspace_id
                   AND report_id=:report_id AND event_type='REVOKED'
              ) AS revoked
        """), {
            "workspace_id": int(grant["workspace_id"]),
            "report_id": str(review["public_report_id"]),
        }).mappings().one()
        if live_state["published"] is not True or live_state["revoked"] is True:
            raise PTLFileAccessError("The report is no longer actively published for private distribution.")

        # Compare the report review's AIV2 binding with the exact source
        # artifact row as a second check before the independent signature proof.
        stage = "ARTIFACT_BINDING"
        artifact_row = db.execute(text("""
            SELECT artifact_type, classification, intended_audience, purpose_code,
                   artifact_status, publication_authorized, external_access_enabled,
                   integrity_artifact_id, integrity_artifact_version,
                   integrity_manifest_sha256, media_type, file_name
              FROM public.ttl_ptl_artifacts_v2
             WHERE workspace_id=:workspace_id
               AND artifact_id=:artifact_id
               AND artifact_version=:artifact_version
             LIMIT 2
        """), {
            "workspace_id": int(grant["workspace_id"]),
            "artifact_id": str(grant["artifact_id"]),
            "artifact_version": int(grant["artifact_version"]),
        }).mappings().all()
        if len(artifact_row) != 1:
            raise PTLFileAccessError("The exact PTL artifact version is not available.")
        artifact = artifact_row[0]
        if (
            str(artifact["artifact_type"]) != "ALLOCATOR_DUE_DILIGENCE_REPORT"
            or str(artifact["classification"]) not in {"CONFIDENTIAL", "RESTRICTED"}
            or str(artifact["intended_audience"]) != "ALLOCATOR"
            or str(artifact["purpose_code"]) != "ALLOCATOR_DUE_DILIGENCE"
            or str(artifact["artifact_status"]) != "GENERATED_INTERNAL_PREVIEW"
            or artifact["publication_authorized"] is not False
            or artifact["external_access_enabled"] is not False
            or str(artifact["media_type"]).lower() != "application/pdf"
            or not str(artifact["file_name"]).lower().endswith(".pdf")
            or str(review["source_classification"]) != str(artifact["classification"])
            or str(review["integrity_artifact_id"]) != str(artifact["integrity_artifact_id"])
            or int(review["integrity_artifact_version"]) != int(artifact["integrity_artifact_version"])
            or str(review["integrity_manifest_sha256"]).lower() != str(artifact["integrity_manifest_sha256"]).lower()
        ):
            raise PTLFileAccessError("The report artifact no longer matches its approved AIV2 publication binding.")

        # AIV2 is stored in its own database. Only after the bearer resolver has
        # authenticated recipient+grant+workspace do we establish that exact
        # workspace as a read-only RLS context in the independent AIV2 session.
        stage = "AIV2_VERIFICATION"
        integrity_db = get_artifact_integrity_session()
        set_rls_context(
            integrity_db,
            user_id=None,
            workspace_id=int(grant["workspace_id"]),
            api_client_id=None,
        )

        provider_factory = getattr(
            request.app.state, "ttl_artifact_integrity_provider_factory_v2", None
        )
        immutable_store = getattr(provider_factory, "immutable_store", None)
        stage = "PRIVATE_OBJECT_READ"
        from app.services.public_trust_layer_v2.services.artifact_service import load_recipient_artifact_bytes

        metadata, content = load_recipient_artifact_bytes(
            db,
            workspace_id=int(grant["workspace_id"]),
            artifact_id=grant["artifact_id"] if isinstance(grant["artifact_id"], UUID) else UUID(str(grant["artifact_id"])),
            artifact_version=int(grant["artifact_version"]),
            integrity_session=integrity_db,
            shared_store=immutable_store,
        )

        # Consumption + DOWNLOAD_CONSUMED event + verified private read are
        # committed together. On any failure, rollback leaves the grant unused.
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except PTLArtifactSourceUnavailable as exc:
        logger.warning(
            "PTL recipient download failed: stage=%s error_type=%s workspace_id=%s request_id=%s",
            stage, type(exc).__name__,
            grant.get("workspace_id") if grant else None,
            grant.get("request_id") if grant else None,
        )
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail={
                "code": "ptl_recipient_file_integrity_unavailable",
                "message": "Recipient credentials may be valid, but trusted file verification or private storage retrieval could not be completed. The failed transaction was rolled back; contact the issuer before retrying.",
            },
        ) from exc
    except WorkspacePublicTrustPreferenceDisabled as exc:
        db.rollback()
        raise HTTPException(
            status_code=404,
            detail={"code": "ptl_recipient_file_credentials_unavailable", "message": "The requested recipient file is unavailable."},
        ) from exc
    except (PTLArtifactNotFound, PTLArtifactConflict, PTLArtifactValidationError, PTLFileAccessError) as exc:
        logger.warning(
            "PTL recipient download blocked: stage=%s error_type=%s workspace_id=%s request_id=%s",
            stage, type(exc).__name__,
            grant.get("workspace_id") if grant else None,
            grant.get("request_id") if grant else None,
        )
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail={
                "code": "ptl_recipient_file_authorization_unavailable",
                "message": "The credentials were accepted, but the exact report or recipient authorization no longer satisfies the publication checks. The failed transaction was rolled back; contact the issuer.",
            },
        ) from exc
    except Exception as exc:
        logger.exception(
            "PTL recipient download failed unexpectedly: stage=%s workspace_id=%s request_id=%s",
            stage,
            grant.get("workspace_id") if grant else None,
            grant.get("request_id") if grant else None,
        )
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail={"code": "ptl_recipient_file_unavailable", "message": "Recipient file access is temporarily unavailable. The failed transaction was rolled back; contact the issuer before retrying."},
        ) from exc
    finally:
        if integrity_db is not None:
            close_artifact_integrity_session(integrity_db)

    filename = re.sub(r"[^A-Za-z0-9._-]", "_", str(metadata.get("file_name") or "ptl-artifact.bin"))[:180]
    return Response(
        content=content,
        media_type=str(metadata.get("media_type") or "application/octet-stream"),
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store, max-age=0",
            "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "X-Robots-Tag": "noindex, nofollow",
            "Vary": "X-PTL-Recipient-File-Token, X-PTL-Recipient-Reference",
            "X-PTL-Publication-Authorized": "false",
            "X-PTL-External-Access": "disabled",
        },
    )
