from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse, Response
import re
from uuid import UUID
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.rls_context import set_rls_context
from app.services.artifact_integrity_v2.database import get_artifact_integrity_session, close_artifact_integrity_session
from app.core.rate_limit import limiter
from app.services.public_trust_layer_v2.services.publication_governance_service import resolve_recipient_content
from app.services.public_trust_layer_v2.services.recipient_file_access_service import consume_file_access_token, PTLFileAccessError
from app.services.public_report_verification_v2.report_publication_approval import (
    PTLReportReviewConflict,
    get_published_report_distribution_binding_v2,
)
from app.services.public_trust_layer_v2.services.artifact_service import load_recipient_artifact_bytes, PTLArtifactNotFound, PTLArtifactSourceUnavailable, PTLArtifactConflict, PTLArtifactValidationError


router = APIRouter(tags=["Public Trust Layer Recipient Access"])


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
        raise HTTPException(
            status_code=404,
            detail={"code": "ptl_recipient_file_unavailable", "message": "The requested file is unavailable."},
        )

    integrity_db = None
    try:
        # Redemption validates the hashed bearer token and exact recipient
        # reference, consumes the grant and opens a transaction-local workspace
        # scope. The token can be replayed only if this transaction is rolled back.
        grant = consume_file_access_token(
            db, token=recipient_file_token, recipient_reference=recipient_reference
        )
        if grant is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "ptl_recipient_file_unavailable", "message": "The requested file is unavailable."},
            )

        # AIV2 is stored in its own database. Only after the bearer resolver has
        # authenticated recipient+grant+workspace do we establish that exact
        # workspace as a read-only RLS context in the independent AIV2 session.
        # Direct published-report distribution grants remain subordinate to
        # the report-publication lifecycle. Re-resolve the full immutable
        # review chain and current public registry state on every redemption.
        if grant.get("publication_review_id"):
            binding = get_published_report_distribution_binding_v2(
                db,
                workspace_id=int(grant["workspace_id"]),
                review_id=grant["publication_review_id"],
            )
            if (
                str(binding["ptl_artifact_id"]) != str(grant["artifact_id"])
                or int(binding["ptl_artifact_version"]) != int(grant["artifact_version"])
                or binding["report_type"] != "ALLOCATOR_DUE_DILIGENCE_REPORT"
            ):
                raise PTLFileAccessError(
                    "The published report no longer authorizes this exact private artifact version."
                )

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
    except (PTLFileAccessError, PTLArtifactNotFound, PTLArtifactConflict, PTLArtifactValidationError, PTLArtifactSourceUnavailable) as exc:
        db.rollback()
        raise HTTPException(
            status_code=404,
            detail={"code": "ptl_recipient_file_unavailable", "message": "The requested file is unavailable."},
        ) from exc
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail={"code": "ptl_recipient_file_unavailable", "message": "Recipient file access is temporarily unavailable."},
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
