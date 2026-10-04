from __future__ import annotations

"""Public, token-scoped IEAN external participant API."""

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import hash_token
from app.models.external_participant import ExternalParticipant
from app.models.iean_evidence_request import IEANEvidenceRequest
from app.services.administration_v2.iean.errors import IEANError
from app.services.administration_v2.iean.invitation_service import InvitationService
from app.services.administration_v2.iean.submission_service import SubmissionService


router = APIRouter(prefix="/external/iean", tags=["IEAN External"])


class SubmissionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_token: str = Field(min_length=20, max_length=256)
    payload: dict[str, Any]


class SessionContextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_token: str = Field(min_length=20, max_length=256)


class ExternalSubmissionPayload(BaseModel):
    model_config = ConfigDict(extra="allow")


def _external_error(exc: IEANError) -> HTTPException:
    text = str(exc).lower()
    if "revoked" in text:
        return HTTPException(status_code=410, detail=str(exc))
    if "expired" in text:
        return HTTPException(status_code=410, detail=str(exc))
    if "authorization" in text or "scope" in text or "not active" in text:
        return HTTPException(status_code=403, detail=str(exc))
    return HTTPException(status_code=400, detail=str(exc))


def _invitation_context(db: Session, invitation_token: str) -> dict[str, Any]:
    invitation = InvitationService(db).resolve(invitation_token)

    request = (
        db.query(IEANEvidenceRequest)
        .filter(IEANEvidenceRequest.request_id == invitation.request_id)
        .first()
    )
    if request is None:
        raise HTTPException(
            status_code=404,
            detail="IEAN evidence request unavailable.",
        )

    participant = (
        db.query(ExternalParticipant)
        .filter(
            ExternalParticipant.participant_id == invitation.participant_id,
            ExternalParticipant.workspace_id == request.workspace_id,
        )
        .first()
    )
    if participant is None:
        raise HTTPException(
            status_code=404,
            detail="IEAN participant unavailable.",
        )

    # The stored request scope is the authoritative IEAN scope envelope.
    # Expose it under the public contract's scope_metadata key.
    scope_metadata = dict(request.scope_json or {})

    # Subject reference is part of the governed request scope when present.
    subject_reference = scope_metadata.get("subject_reference")

    return {
        "invitation_id": invitation.invitation_id,
        "request_id": request.request_id,
        "workspace_id": request.workspace_id,
        "claim_id": request.claim_id,
        "claim_version": request.claim_version,
        "evidence_class": request.evidence_class,
        "subject_reference": subject_reference,
        "scope_metadata": scope_metadata,
        "purpose": request.purpose,
        "instructions": request.instructions,
        "period_start": (
            request.period_start.isoformat() if request.period_start else None
        ),
        "period_end": (
            request.period_end.isoformat() if request.period_end else None
        ),
        "status": invitation.status,
        "request_status": request.status,
        "expires_at": invitation.expires_at.isoformat(),
        "participant": {
            "participant_id": participant.participant_id,
            "name": participant.display_name,
            "organization": participant.organization_name,
            "participant_type": participant.participant_type,
            "identity_assurance_level": participant.identity_assurance_level,
        },
    }


@router.get("/{token}")
def get_external_iean_context(
    token: str,
    db: Session = Depends(get_db),
):
    try:
        payload = _invitation_context(db, token)
    except IEANError as exc:
        raise _external_error(exc) from exc

    return JSONResponse(
        content=payload,
        headers={
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "X-TTL-IEAN-Role": "EXTERNAL_SCOPED_PARTICIPATION",
        },
    )


@router.post("/{token}/accept")
def accept_external_iean_invitation(
    token: str,
    db: Session = Depends(get_db),
):
    try:
        result = InvitationService(db).accept(token)
        context = _invitation_context(db, token)
    except IEANError as exc:
        raise _external_error(exc) from exc

    return JSONResponse(
        content={
            **result,
            "context": context,
        },
        headers={
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "X-TTL-IEAN-Role": "EXTERNAL_SCOPED_PARTICIPATION",
        },
    )


@router.post("/session/context")
def get_external_session_context(
    payload: SessionContextRequest,
    db: Session = Depends(get_db),
):
    try:
        context = SubmissionService(db).get_submission_context(
            payload.session_token
        )
    except IEANError as exc:
        raise _external_error(exc) from exc

    return JSONResponse(
        content=context,
        headers={
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
        },
    )


@router.post("/sessions/{request_id}/submissions")
def start_external_submission(
    request_id: str,
    x_iean_session_token: str = Header(
        ...,
        alias="X-IEAN-Session-Token",
    ),
    db: Session = Depends(get_db),
):
    try:
        submission = SubmissionService(db).start(
            session_token_hash=hash_token(x_iean_session_token),
            request_id=request_id,
        )
    except IEANError as exc:
        raise _external_error(exc) from exc

    return JSONResponse(
        content={
            "submission_id": submission.submission_id,
            "request_id": submission.request_id,
            "status": submission.status,
        },
        headers={
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
        },
    )


@router.post(
    "/sessions/{request_id}/submissions/{submission_id}/finalize"
)
def finalize_external_submission(
    request_id: str,
    submission_id: str,
    payload: ExternalSubmissionPayload,
    x_iean_session_token: str = Header(
        ...,
        alias="X-IEAN-Session-Token",
    ),
    db: Session = Depends(get_db),
):
    try:
        submission = SubmissionService(db).finalize(
            session_token_hash=hash_token(x_iean_session_token),
            submission_id=submission_id,
            payload=payload.model_dump(),
        )

        if submission.request_id != request_id:
            raise HTTPException(
                status_code=409,
                detail="Submission/request mismatch.",
            )
    except HTTPException:
        raise
    except IEANError as exc:
        raise _external_error(exc) from exc

    return JSONResponse(
        content={
            "submission_id": submission.submission_id,
            "request_id": submission.request_id,
            "status": submission.status,
            "assurance_state": submission.assurance_state,
            "content_hash": submission.content_hash,
            "canonicalization_state": submission.canonicalization_state,
            "canonical_evidence_id": submission.canonical_evidence_id,
        },
        headers={
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
        },
    )


@router.post("/submit")
def submit_external_iean_evidence(
    payload: SubmissionCreate,
    db: Session = Depends(get_db),
):
    try:
        result = SubmissionService(db).submit(
            raw_session_token=payload.session_token,
            payload=payload.payload,
        )
    except IEANError as exc:
        raise _external_error(exc) from exc

    return JSONResponse(
        content=result,
        headers={
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
        },
    )
