from __future__ import annotations

"""Public, token-scoped IEAN external participant API.

Invitation bearer material is accepted only in POST bodies. Submission session
material is held in a host-only HttpOnly cookie and never returned to JavaScript.
"""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Cookie, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, SecretStr
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import hash_token
from app.models.external_participant import ExternalParticipant
from app.models.iean_evidence_request import IEANEvidenceRequest
from app.services.administration_v2.iean.errors import IEANError
from app.services.administration_v2.iean.invitation_service import InvitationService
from app.services.administration_v2.iean.submission_service import SubmissionService


router = APIRouter(prefix="/external/iean", tags=["IEAN External"])
IEAN_SESSION_COOKIE_NAME = "ttl_iean_session"
IEAN_SESSION_COOKIE_PATH = "/api/external/iean"


class InvitationTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    invitation_token: SecretStr


def _validated_invitation_token(payload: InvitationTokenRequest) -> str:
    token = payload.invitation_token.get_secret_value().strip()
    if not 20 <= len(token) <= 256:
        # Do not echo submitted bearer material in validation errors.
        raise HTTPException(status_code=422, detail="Invalid IEAN invitation token.")
    return token


class SubmissionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payload: dict[str, Any]


class ExternalSubmissionPayload(BaseModel):
    model_config = ConfigDict(extra="allow")


def _external_error(exc: IEANError) -> HTTPException:
    text = str(exc).lower()
    if "revoked" in text or "expired" in text:
        return HTTPException(status_code=410, detail=str(exc))
    if "authorization" in text or "scope" in text or "not active" in text:
        return HTTPException(status_code=403, detail=str(exc))
    return HTTPException(status_code=400, detail=str(exc))


def _require_session_cookie(raw_token: str | None) -> str:
    token = str(raw_token or "").strip()
    if len(token) < 20 or len(token) > 256:
        raise HTTPException(
            status_code=401,
            detail="A valid IEAN participant session is required.",
        )
    return token


def _set_session_cookie(response: JSONResponse, raw_token: str, expires_at: str) -> None:
    try:
        expiry = datetime.fromisoformat(str(expires_at).replace("Z", "+00:00"))
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        max_age = int((expiry - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError):
        raise HTTPException(status_code=500, detail="IEAN session expiry is invalid.")

    if max_age <= 0:
        raise HTTPException(status_code=410, detail="IEAN participant session has expired.")

    response.set_cookie(
        key=IEAN_SESSION_COOKIE_NAME,
        value=raw_token,
        max_age=max_age,
        expires=expiry,
        path=IEAN_SESSION_COOKIE_PATH,
        secure=True,
        httponly=True,
        samesite="strict",
    )


def _invitation_context(db: Session, invitation_token: str) -> dict[str, Any]:
    invitation = InvitationService(db).resolve(invitation_token)

    request = (
        db.query(IEANEvidenceRequest)
        .filter(IEANEvidenceRequest.request_id == invitation.request_id)
        .first()
    )
    if request is None:
        raise HTTPException(status_code=404, detail="IEAN evidence request unavailable.")

    participant = (
        db.query(ExternalParticipant)
        .filter(
            ExternalParticipant.participant_id == invitation.participant_id,
            ExternalParticipant.workspace_id == request.workspace_id,
        )
        .first()
    )
    if participant is None:
        raise HTTPException(status_code=404, detail="IEAN participant unavailable.")

    scope_metadata = dict(request.scope_json or {})
    return {
        "invitation_id": invitation.invitation_id,
        "request_id": request.request_id,
        "workspace_id": request.workspace_id,
        "claim_id": request.claim_id,
        "claim_version": request.claim_version,
        "evidence_class": request.evidence_class,
        "subject_reference": scope_metadata.get("subject_reference"),
        "scope_metadata": scope_metadata,
        "purpose": request.purpose,
        "instructions": request.instructions,
        "period_start": request.period_start.isoformat() if request.period_start else None,
        "period_end": request.period_end.isoformat() if request.period_end else None,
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


def _no_store_headers() -> dict[str, str]:
    return {
        "Cache-Control": "no-store, max-age=0",
        "Pragma": "no-cache",
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
    }


@router.post("/invitation/context")
def get_external_iean_context(
    payload: InvitationTokenRequest,
    db: Session = Depends(get_db),
):
    invitation_token = _validated_invitation_token(payload)
    try:
        result = _invitation_context(db, invitation_token)
    except IEANError as exc:
        raise _external_error(exc) from exc
    return JSONResponse(
        content=result,
        headers={**_no_store_headers(), "X-TTL-IEAN-Role": "EXTERNAL_SCOPED_PARTICIPATION"},
    )


@router.post("/invitation/accept")
def accept_external_iean_invitation(
    payload: InvitationTokenRequest,
    db: Session = Depends(get_db),
):
    invitation_token = _validated_invitation_token(payload)
    try:
        result = InvitationService(db).accept(invitation_token)
        context = _invitation_context(db, invitation_token)
    except IEANError as exc:
        raise _external_error(exc) from exc

    raw_session_token = str(result.get("session_token") or "")
    if not raw_session_token:
        raise HTTPException(status_code=500, detail="IEAN session could not be established.")

    response = JSONResponse(
        content={
            "session_id": result["session_id"],
            "request_id": result["request_id"],
            "participant_id": result["participant_id"],
            "session_expires_at": result["expires_at"],
            "context": context,
        },
        headers={**_no_store_headers(), "X-TTL-IEAN-Role": "EXTERNAL_SCOPED_PARTICIPATION"},
    )
    _set_session_cookie(response, raw_session_token, result["expires_at"])
    return response


@router.post("/session/context")
def get_external_session_context(
    ttl_iean_session: str | None = Cookie(default=None, alias=IEAN_SESSION_COOKIE_NAME),
    db: Session = Depends(get_db),
):
    raw_token = _require_session_cookie(ttl_iean_session)
    try:
        context = SubmissionService(db).get_submission_context(raw_token)
    except IEANError as exc:
        raise _external_error(exc) from exc
    return JSONResponse(content=context, headers=_no_store_headers())


@router.post("/sessions/{request_id}/submissions")
def start_external_submission(
    request_id: str,
    ttl_iean_session: str | None = Cookie(default=None, alias=IEAN_SESSION_COOKIE_NAME),
    db: Session = Depends(get_db),
):
    raw_token = _require_session_cookie(ttl_iean_session)
    try:
        submission = SubmissionService(db).start(
            session_token_hash=hash_token(raw_token),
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
        headers=_no_store_headers(),
    )


@router.post("/sessions/{request_id}/submissions/{submission_id}/finalize")
def finalize_external_submission(
    request_id: str,
    submission_id: str,
    payload: ExternalSubmissionPayload,
    ttl_iean_session: str | None = Cookie(default=None, alias=IEAN_SESSION_COOKIE_NAME),
    db: Session = Depends(get_db),
):
    raw_token = _require_session_cookie(ttl_iean_session)
    try:
        submission = SubmissionService(db).finalize(
            session_token_hash=hash_token(raw_token),
            submission_id=submission_id,
            payload=payload.model_dump(),
        )
        if submission.request_id != request_id:
            raise HTTPException(status_code=409, detail="Submission/request mismatch.")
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
        headers=_no_store_headers(),
    )


@router.post("/submit")
def submit_external_iean_evidence(
    payload: SubmissionCreate,
    ttl_iean_session: str | None = Cookie(default=None, alias=IEAN_SESSION_COOKIE_NAME),
    db: Session = Depends(get_db),
):
    raw_token = _require_session_cookie(ttl_iean_session)
    try:
        result = SubmissionService(db).submit(
            raw_session_token=raw_token,
            payload=payload.payload,
        )
    except IEANError as exc:
        raise _external_error(exc) from exc
    return JSONResponse(content=result, headers=_no_store_headers())
