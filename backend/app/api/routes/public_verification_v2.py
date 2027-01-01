from __future__ import annotations

"""FastAPI routes for the public UCS verification gateway."""

from dataclasses import asdict
import logging
from time import perf_counter
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import get_ucs_service
from app.core.db import get_db
from app.services.workspace_settings_v2.public_trust_preferences import workspace_public_trust_preference_enabled, workspace_public_trust_preference_enabled_isolated
from app.core.rls_context import attach_verified_public_verification_rls_context
from app.services.artifact_integrity_v2.database import (
    ArtifactIntegrityDatabaseUnavailable,
    close_artifact_integrity_session,
    get_artifact_integrity_session,
)
from app.services.claim_operations_v2 import ClaimOperationsService
from app.services.artifact_integrity_v2.public_verification import (
    PublicArtifactVerificationUnavailable,
    resolve_public_artifact_integrity_projection_by_reference,
    resolve_public_artifact_integrity_projections,
)
from app.services.claim_operations_v2.public_verification import (
    PublicClaimVerificationService,
    PublicVerificationNotFound,
    PublicVerificationUnavailable,
)


router = APIRouter(tags=["Public Verification"])
logger = logging.getLogger(__name__)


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

    # Backward-compatible primary proof plus all independently authorized report proofs.
    artifact_integrity: dict[str, Any] | None = None
    artifact_integrity_proofs: list[dict[str, Any]] = Field(default_factory=list)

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
    request_started = perf_counter()
    verifier = PublicClaimVerificationService(db=db, ucs=ucs)

    resolve_started = perf_counter()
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

    resolve_ms = (perf_counter() - resolve_started) * 1000.0
    payload = asdict(record)
    workspace_locator = verifier._locate_snapshot(certificate_id)
    if workspace_locator is None or not workspace_public_trust_preference_enabled_isolated(
        workspace_id=int(workspace_locator[0]), preference="public_reports_and_certificates"
    ):
        raise HTTPException(status_code=404, detail="The requested TTL verification record could not be located.")
    public_artifact_proofs_enabled = workspace_public_trust_preference_enabled_isolated(
        workspace_id=int(workspace_locator[0]), preference="public_artifact_verification"
    )
    payload["notices"] = list(record.notices)
    integrity_session_acquire_ms = 0.0
    capability_transfer_ms = 0.0
    proof_projection_ms = 0.0
    integrity_session_cleanup_ms = 0.0
    artifact_integrity_started = perf_counter()
    try:
        # The canonical TVS resolver above establishes this exact public-only
        # capability on the Production Session. Transfer only that capability
        # to an independent AIV2 Session for registry/grant/signing-key reads.
        import os
        if os.getenv("TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE", "DISABLED").strip().upper() == "ENABLED" and public_artifact_proofs_enabled:
            integrity_db = None
            try:
                _integrity_stage_started = perf_counter()
                integrity_db = get_artifact_integrity_session()
                integrity_session_acquire_ms = (perf_counter() - _integrity_stage_started) * 1000.0
                _integrity_stage_started = perf_counter()
                attach_verified_public_verification_rls_context(
                    db,
                    integrity_db,
                    certificate_id=certificate_id,
                )
                capability_transfer_ms = (perf_counter() - _integrity_stage_started) * 1000.0
                _integrity_stage_started = perf_counter()
                payload["artifact_integrity_proofs"] = resolve_public_artifact_integrity_projections(
                    integrity_db, certificate_id=certificate_id,
                )
                # Preserve the original singular field for already deployed clients.
                proofs = payload["artifact_integrity_proofs"]
                payload["artifact_integrity"] = next(
                    (item for item in proofs if item.get("verification_status") == "VERIFIED"),
                    proofs[0] if proofs else None,
                )
                proof_projection_ms = (perf_counter() - _integrity_stage_started) * 1000.0
            finally:
                if integrity_db is not None:
                    _integrity_stage_started = perf_counter()
                    close_artifact_integrity_session(integrity_db)
                    integrity_session_cleanup_ms = (perf_counter() - _integrity_stage_started) * 1000.0
        else:
            payload["artifact_integrity"] = None
            payload["artifact_integrity_proofs"] = []
    except (PublicArtifactVerificationUnavailable, ArtifactIntegrityDatabaseUnavailable) as exc:
        raise HTTPException(
            status_code=503,
            detail="TTL artifact-integrity verification is temporarily unavailable.",
        ) from exc
    except (SQLAlchemyError, RuntimeError, ValueError) as exc:
        raise HTTPException(
            status_code=503,
            detail="TTL artifact-integrity verification is temporarily unavailable.",
        ) from exc

    artifact_integrity_ms = (perf_counter() - artifact_integrity_started) * 1000.0
    validation_started = perf_counter()
    response = PublicClaimVerificationResponse(**payload)
    validation_ms = (perf_counter() - validation_started) * 1000.0
    serialization_started = perf_counter()
    encoded_payload = jsonable_encoder(response.model_dump())
    serialization_ms = (perf_counter() - serialization_started) * 1000.0

    integrity_proofs = payload.get("artifact_integrity_proofs") or []
    has_verified_integrity_proof = any(
        item.get("verification_status") == "VERIFIED" for item in integrity_proofs
    )
    integrity_header = (
        "VERIFIED_PROOF" if has_verified_integrity_proof
        else "PROOF_NOT_VERIFIED" if integrity_proofs
        else "NO_PUBLIC_PROOF_GRANT"
    )
    response = JSONResponse(
        content=encoded_payload,
        headers={
            "Cache-Control": "no-store",
            "X-TTL-Verification-Role": "CANONICAL_PUBLIC_RECORD",
            "X-TTL-Artifact-Integrity": integrity_header,
            "X-TTL-Verification-Lifecycle": "LOCKED_PUBLIC_ONLY",
        },
    )
    logger = logging.getLogger("uvicorn.error")
    logger.info(
        "ttl.public_verification.performance endpoint=record resolve_ms=%.2f artifact_integrity_ms=%.2f integrity_session_acquire_ms=%.2f capability_transfer_ms=%.2f proof_projection_ms=%.2f session_cleanup_ms=%.2f validation_ms=%.2f serialization_ms=%.2f total_ms=%.2f response_bytes=%d",
        resolve_ms,
        artifact_integrity_ms,
        integrity_session_acquire_ms,
        capability_transfer_ms,
        proof_projection_ms,
        integrity_session_cleanup_ms,
        validation_ms,
        serialization_ms,
        (perf_counter() - request_started) * 1000.0,
        len(response.body),
    )
    return response


@router.get("/public/verify/artifact/{verification_id}")
def get_public_artifact_verification_by_reference(
    verification_id: UUID,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Verify one PTL report artifact by its opaque, artifact-specific QR reference.

    This route deliberately does not resolve a TVS claim or expose restricted IIS
    reports. A valid reference grants read-only access to one active public proof
    projection and its exact AIV2 signature metadata only.
    """
    integrity_db = None
    try:
        integrity_db = get_artifact_integrity_session()
        proof = resolve_public_artifact_integrity_projection_by_reference(
            integrity_db, verification_id=verification_id, include_workspace_id=True,
        )
        if proof is None:
            raise HTTPException(status_code=404, detail="The artifact verification proof was not found.")
        proof_workspace_id = proof.pop("_workspace_id", None)
        if proof_workspace_id is None or not workspace_public_trust_preference_enabled(db, workspace_id=int(proof_workspace_id), preference="public_artifact_verification"):
            raise HTTPException(status_code=404, detail="The artifact verification proof was not found.")
        response = JSONResponse(
            content=jsonable_encoder({
                "verification_id": str(verification_id),
                "artifact_integrity": proof,
            }),
            headers={
                "Cache-Control": "no-store",
                "X-TTL-Verification-Role": "PUBLIC_ARTIFACT_PROOF",
                "X-TTL-Artifact-Integrity": str(proof.get("verification_status") or "NOT_VERIFIED"),
                "X-TTL-Document-Access": "NOT_AUTHORIZED",
            },
        )
        return response
    except HTTPException:
        raise
    except (PublicArtifactVerificationUnavailable, ArtifactIntegrityDatabaseUnavailable) as exc:
        raise HTTPException(
            status_code=503,
            detail="TTL artifact-integrity verification is temporarily unavailable.",
        ) from exc
    except (SQLAlchemyError, RuntimeError, ValueError) as exc:
        raise HTTPException(
            status_code=503,
            detail="TTL artifact-integrity verification is temporarily unavailable.",
        ) from exc
    finally:
        if integrity_db is not None:
            close_artifact_integrity_session(integrity_db)


@router.get(
    "/public/verify/ucs/{certificate_id}/qr",
)
def get_public_ucs_verification_qr(
    certificate_id: str,
    db: Session = Depends(get_db),
    ucs: ClaimOperationsService = Depends(get_ucs_service),
) -> Response:
    """Return the QR locator for a locked/public verification record."""
    request_started = perf_counter()
    verifier = PublicClaimVerificationService(db=db, ucs=ucs)

    eligibility_started = perf_counter()
    try:
        verifier.validate_public_locator(certificate_id)
        workspace_locator = verifier._locate_snapshot(certificate_id)
        if workspace_locator is None or not workspace_public_trust_preference_enabled_isolated(
            workspace_id=int(workspace_locator[0]), preference="public_reports_and_certificates"
        ):
            raise PublicVerificationNotFound("The requested TTL verification record could not be located.")
        eligibility_ms = (perf_counter() - eligibility_started) * 1000.0
        qr_started = perf_counter()
        png = verifier.build_qr_png(certificate_id)
        qr_generation_ms = (perf_counter() - qr_started) * 1000.0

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

    response = Response(
        content=png,
        media_type="image/png",
        headers={
            "Cache-Control": "public, max-age=300, s-maxage=600",
            "X-TTL-QR-Role": "LOCATOR",
            "X-TTL-QR-Proof": "NOT_CRYPTOGRAPHIC_PROOF",
        },
    )
    logger = logging.getLogger("uvicorn.error")
    logger.info(
        "ttl.public_verification.performance endpoint=qr eligibility_ms=%.2f qr_generation_ms=%.2f total_ms=%.2f response_bytes=%d",
        eligibility_ms,
        qr_generation_ms,
        (perf_counter() - request_started) * 1000.0,
        len(response.body),
    )
    return response


__all__ = [
    "router",
    "PublicClaimVerificationResponse",
]
