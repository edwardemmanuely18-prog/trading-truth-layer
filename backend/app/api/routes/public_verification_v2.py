from __future__ import annotations

"""FastAPI routes for the public UCS verification gateway."""

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.api.deps import get_ucs_service
from app.core.db import get_db
from app.services.claim_operations_v2 import ClaimOperationsService
from app.services.claim_operations_v2.public_verification import (
    PublicClaimVerificationService,
    PublicVerificationNotFound,
    PublicVerificationUnavailable,
)


router = APIRouter(tags=["Public Verification"])


class PublicClaimVerificationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    certificate_id: str
    verification_record_status: str
    artifact_verification_status: str

    claim: dict[str, Any]
    lifecycle: dict[str, Any]
    scope: dict[str, Any]
    evidence_basis: dict[str, Any]
    verification: dict[str, Any]
    public_trust: dict[str, Any]
    artifact: dict[str, Any]
    qr_gateway: dict[str, Any]

    # Canonical claim-specific analytical outputs.
    claim_outputs: dict[str, Any]

    # Public-safe Claim Intelligence projection from the exact locked Plane B snapshot.
    claim_intelligence: dict[str, Any]

    # Public-safe institutional relationship topology projection from the exact snapshot.
    relationships: dict[str, Any]

    # Canonical Governance history for the exact locked claim version.
    governance_history: dict[str, Any]

    notices: list[str]


@router.get(
    "/public/verify/ucs/{certificate_id}",
    response_model=PublicClaimVerificationResponse,
)
def get_public_ucs_verification(
    certificate_id: str,
    db: Session = Depends(get_db),
    ucs: ClaimOperationsService = Depends(get_ucs_service),
) -> PublicClaimVerificationResponse:
    """Resolve a public UCS verification record by certificate identity."""
    verifier = PublicClaimVerificationService(db=db, ucs=ucs)

    try:
        record = verifier.resolve(certificate_id)

    except PublicVerificationNotFound as exc:
        # Do not reveal whether a non-public claim exists.
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc

    except PublicVerificationUnavailable as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc

    except OperationalError as exc:
        raise HTTPException(
            status_code=503,
            detail="TTL public verification service is temporarily unavailable.",
        ) from exc

    payload = asdict(record)
    payload["notices"] = list(record.notices)

    response = PublicClaimVerificationResponse(**payload)
    encoded_payload = jsonable_encoder(response.model_dump())

    return JSONResponse(
        content=encoded_payload,
        headers={
            "Cache-Control": "public, max-age=30, s-maxage=60",
            "X-TTL-Verification-Role": "CANONICAL_PUBLIC_RECORD",
            "X-TTL-Verification-Lifecycle": "LOCKED_PUBLIC_ONLY",
        },
    )


@router.get(
    "/public/verify/ucs/{certificate_id}/qr",
)
def get_public_ucs_verification_qr(
    certificate_id: str,
    db: Session = Depends(get_db),
    ucs: ClaimOperationsService = Depends(get_ucs_service),
) -> Response:
    """Return the QR locator for a locked/public verification record."""
    verifier = PublicClaimVerificationService(db=db, ucs=ucs)

    try:
        verifier.resolve(certificate_id)
        png = verifier.build_qr_png(certificate_id)

    except PublicVerificationNotFound as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc

    except PublicVerificationUnavailable as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc

    except OperationalError as exc:
        raise HTTPException(
            status_code=503,
            detail="TTL public verification service is temporarily unavailable.",
        ) from exc

    return Response(
        content=png,
        media_type="image/png",
        headers={
            "Cache-Control": "public, max-age=300, s-maxage=600",
            "X-TTL-QR-Role": "LOCATOR",
            "X-TTL-QR-Proof": "NOT_CRYPTOGRAPHIC_PROOF",
        },
    )


__all__ = [
    "router",
    "PublicClaimVerificationResponse",
]
