from __future__ import annotations

"""Administration V2 + IEAN authenticated control-plane API."""

from dataclasses import asdict
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.authorization_v2_deps import require_optional_mapped_entitlement
from app.core.db import get_db
from app.models.user import User
from app.services.audit_service import log_audit_event
from app.services.claim_operations_v2.claim_service import (
    SQLAlchemyUCSApplicationPersistence,
)

from app.services.administration_v2.iean.authorization_service import (
    IEANAuthorizationService,
)
from app.services.administration_v2.iean.contracts import (
    EvidenceClass,
    EvidenceRequestScope,
    IdentityAssuranceState,
    InvitationStatus,
    ParticipantStatus,
    ParticipantType,
    RequestStatus,
)
from app.services.administration_v2.iean.errors import IEANError
from app.services.administration_v2.iean.invitation_service import InvitationService
from app.services.administration_v2.iean.participant_service import (
    ExternalParticipantService,
)
from app.services.administration_v2.iean.request_service import EvidenceRequestService
from app.services.administration_v2.iean.submission_service import SubmissionService
from app.services.notifications_v2.iean_publisher import (
    publish_iean_submission_review_best_effort,
)


router = APIRouter(
    prefix="/workspaces/{workspace_id}/iean",
    tags=["Administration V2 / IEAN"],
    # Commercial IEAN access applies only to this authenticated internal
    # control-plane router. External token/session endpoints are registered
    # by iean_external.py and intentionally remain separate.
    dependencies=[
        Depends(
            require_optional_mapped_entitlement(
                "feature.administration.iean.access",
                "operation",
                "iean.external_participants",
            )
        )
    ],
)


class ParticipantCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    participant_type: ParticipantType
    display_name: str = Field(min_length=1, max_length=255)
    organization_name: str | None = Field(default=None, max_length=255)
    email: str | None = Field(default=None, max_length=320)
    notes: str | None = Field(default=None, max_length=4000)


class ParticipantStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: ParticipantStatus


class ParticipantAssuranceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    level: IdentityAssuranceState


class EvidenceRequestCreate(BaseModel):
    """Operator-supplied acquisition intent; canonical scope is system-generated."""
    model_config = ConfigDict(extra="forbid")
    participant_id: str = Field(min_length=5, max_length=64)
    claim_id: int = Field(gt=0)
    claim_version: int = Field(gt=0)
    evidence_class: EvidenceClass
    purpose: str = Field(min_length=1, max_length=4000)
    instructions: str | None = Field(default=None, max_length=8000)
    period_start: datetime | None = None
    period_end: datetime | None = None
    expires_in_days: int = Field(default=7, ge=1, le=30)


class SubmissionReviewPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["ACCEPTED", "REJECTED", "MORE_INFORMATION_REQUIRED"]
    note: str | None = Field(default=None, max_length=4000)

    @field_validator("decision", mode="before")
    @classmethod
    def normalize_decision(cls, value: Any) -> str:
        normalized = str(value or "").strip().upper()
        if normalized not in {"ACCEPTED", "REJECTED", "MORE_INFORMATION_REQUIRED"}:
            raise ValueError("decision must be ACCEPTED, REJECTED, or MORE_INFORMATION_REQUIRED")
        return normalized


def _actor_auth(
    db: Session,
    workspace_id: int,
    current_user: User,
) -> IEANAuthorizationService:
    return IEANAuthorizationService(db)


def _error(exc: IEANError, status_code: int = 400) -> HTTPException:
    return HTTPException(status_code=status_code, detail=str(exc))

def _participant_payload(row: Any) -> dict[str, Any]:
    """Expose the canonical IEAN participant API contract."""
    return {
        "participant_id": row.participant_id,
        "workspace_id": row.workspace_id,
        "participant_type": row.participant_type.value,
        "name": row.name,
        "email": row.email,
        "organization": row.organization,
        "status": row.status.value,
        "identity_assurance_state": row.identity_assurance_state.value,
    }



def _resolve_ttl_subject_reference(
    *,
    db: Session,
    workspace_id: int,
    claim_id: int,
    claim_version: int,
) -> str:
    """Resolve the canonical claim first, then issue a stable TTL subject handle.

    The current UCS V2 claim service does not expose a first-class subject-reference
    field in its canonical claim domain. We therefore do not infer a real-world
    person/entity name from a claim title. Instead, IEAN receives an opaque,
    deterministic subject handle bound to the exact workspace/claim/version.

    A future canonical subject-identity field can replace this resolver without
    changing the IEAN request contract.
    """
    persistence = SQLAlchemyUCSApplicationPersistence(db)
    claim = persistence.get_claim(
        workspace_id=workspace_id,
        claim_id=claim_id,
    )
    if claim is None:
        raise ValueError(
            f"Canonical V2 claim {claim_id} was not found in workspace {workspace_id}."
        )

    resolved_version = claim.specification.identity.version_number
    if resolved_version != claim_version:
        raise ValueError(
            f"Claim {claim_id} version mismatch: requested v{claim_version}, "
            f"canonical V2 version is v{resolved_version}."
        )

    return (
        f"TTL-SUBJECT-W{workspace_id}-"
        f"C{claim_id}-V{claim_version}"
    )


def _build_system_scope(
    *,
    workspace_id: int,
    participant_id: str,
    claim_id: int,
    claim_version: int,
    evidence_class: EvidenceClass,
    period_start: datetime | None,
    period_end: datetime | None,
    subject_reference: str,
) -> dict[str, Any]:
    """Build authoritative request-scope metadata from governed request fields."""
    return {
        "scope_source": "TTL",
        "scope_contract": "IEAN_V2",
        "workspace_id": workspace_id,
        "participant_id": participant_id,
        "claim_id": claim_id,
        "claim_version": claim_version,
        "subject_reference": subject_reference,
        "evidence_class": evidence_class.value,
        "period": {
            "start": period_start.isoformat() if period_start else None,
            "end": period_end.isoformat() if period_end else None,
        },
    }




@router.get("/participants")
def list_external_participants(
    workspace_id: int,
    include_disabled: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    auth = _actor_auth(db, workspace_id, current_user)
    try:
        auth.require_participant_read(workspace_id=workspace_id, user_id=current_user.id)
    except IEANError as exc:
        raise _error(exc, 403) from exc

    service = ExternalParticipantService(db)
    rows = service.list_participants(
        workspace_id=workspace_id,
        include_disabled=include_disabled,
    )
    return {"participants": [_participant_payload(row) for row in rows]}


@router.post("/participants", status_code=201)
def create_external_participant(
    workspace_id: int,
    payload: ParticipantCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    auth = _actor_auth(db, workspace_id, current_user)
    try:
        auth.require_participant_manage(workspace_id=workspace_id, user_id=current_user.id)
    except IEANError as exc:
        raise _error(exc, 403) from exc

    service = ExternalParticipantService(db)
    try:
        row = service.register_participant(
            workspace_id=workspace_id,
            created_by_user_id=current_user.id,
            participant_type=payload.participant_type,
            display_name=payload.display_name,
            organization_name=payload.organization_name,
            email=payload.email,
            notes=payload.notes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    log_audit_event(
        db,
        event_type="iean_participant_registered",
        entity_type="external_participant",
        entity_id=row.participant_id,
        actor_id=str(current_user.id),
        workspace_id=str(workspace_id),
        new_state=asdict(row),
        metadata={"source": "administration_v2"},
    )
    return _participant_payload(row)


@router.patch("/participants/{participant_id}/status")
def update_external_participant_status(
    workspace_id: int,
    participant_id: str,
    payload: ParticipantStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    auth = _actor_auth(db, workspace_id, current_user)
    try:
        auth.require_participant_manage(workspace_id=workspace_id, user_id=current_user.id)
    except IEANError as exc:
        raise _error(exc, 403) from exc

    service = ExternalParticipantService(db)
    try:
        row = service.set_status(
            workspace_id=workspace_id,
            participant_id=participant_id,
            status=payload.status,
        )
    except IEANError as exc:
        raise _error(exc, 404) from exc

    log_audit_event(
        db,
        event_type="iean_participant_status_changed",
        entity_type="external_participant",
        entity_id=row.participant_id,
        actor_id=str(current_user.id),
        workspace_id=str(workspace_id),
        new_state={"status": row.status.value},
    )
    return _participant_payload(row)


@router.patch("/participants/{participant_id}/assurance")
def update_external_participant_assurance(
    workspace_id: int,
    participant_id: str,
    payload: ParticipantAssuranceUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    auth = _actor_auth(db, workspace_id, current_user)
    try:
        auth.require_participant_manage(workspace_id=workspace_id, user_id=current_user.id)
    except IEANError as exc:
        raise _error(exc, 403) from exc

    service = ExternalParticipantService(db)
    try:
        row = service.record_identity_assurance(
            workspace_id=workspace_id,
            participant_id=participant_id,
            level=payload.level,
        )
    except IEANError as exc:
        raise _error(exc, 404) from exc

    log_audit_event(
        db,
        event_type="iean_participant_assurance_changed",
        entity_type="external_participant",
        entity_id=row.participant_id,
        actor_id=str(current_user.id),
        workspace_id=str(workspace_id),
        new_state={
            "identity_assurance_state": row.identity_assurance_state.value,
        },
        metadata={"source": "administration_v2"},
    )
    return _participant_payload(row)


@router.get("/requests")
def list_evidence_requests(
    workspace_id: int,
    status: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    auth = _actor_auth(db, workspace_id, current_user)
    try:
        auth.require_request_read(workspace_id=workspace_id, user_id=current_user.id)
    except IEANError as exc:
        raise _error(exc, 403) from exc

    parsed = None
    if status:
        try:
            parsed = RequestStatus(status.strip().upper())
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Invalid IEAN request status") from exc

    rows = EvidenceRequestService(db).list_requests(
        workspace_id=workspace_id,
        status=parsed,
    )
    submissions = SubmissionService(db).list_submissions(workspace_id=workspace_id)
    by_request: dict[str, list[dict[str, Any]]] = {}
    for row in submissions:
        by_request.setdefault(row["request_id"], []).append(row)

    return {
        "requests": [
            {
                **asdict(row),
                "submissions": by_request.get(row.request_id, []),
            }
            for row in rows
        ]
    }


@router.post("/requests", status_code=201)
def create_evidence_request(
    workspace_id: int,
    payload: EvidenceRequestCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    auth = _actor_auth(db, workspace_id, current_user)
    try:
        auth.require_request_create(workspace_id=workspace_id, user_id=current_user.id)
    except IEANError as exc:
        raise _error(exc, 403) from exc

    service = EvidenceRequestService(db)
    try:
        subject_reference = _resolve_ttl_subject_reference(
            db=db,
            workspace_id=workspace_id,
            claim_id=payload.claim_id,
            claim_version=payload.claim_version,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    system_scope = _build_system_scope(
        workspace_id=workspace_id,
        participant_id=payload.participant_id,
        claim_id=payload.claim_id,
        claim_version=payload.claim_version,
        evidence_class=payload.evidence_class,
        period_start=payload.period_start,
        period_end=payload.period_end,
        subject_reference=subject_reference,
    )
    scope = EvidenceRequestScope(
        claim_id=payload.claim_id,
        claim_version=payload.claim_version,
        evidence_class=payload.evidence_class,
        period_start=payload.period_start,
        period_end=payload.period_end,
        scope=system_scope,
    )
    try:
        row = service.create_request(
            workspace_id=workspace_id,
            requested_by_user_id=current_user.id,
            participant_id=payload.participant_id,
            scope=scope,
            purpose=payload.purpose,
            instructions=payload.instructions,
            expires_in_days=payload.expires_in_days,
        )
    except IEANError as exc:
        raise _error(exc, 404) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    log_audit_event(
        db,
        event_type="iean_request_created",
        entity_type="iean_evidence_request",
        entity_id=row.request_id,
        actor_id=str(current_user.id),
        workspace_id=str(workspace_id),
        new_state={
            "claim_id": row.scope.claim_id,
            "claim_version": row.scope.claim_version,
            "evidence_class": row.scope.evidence_class.value,
            "participant_id": row.participant_id,
            "expires_at": row.expires_at.isoformat(),
        },
    )
    return asdict(row)


@router.get("/requests/{request_id}")
def get_evidence_request(
    workspace_id: int,
    request_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    auth = _actor_auth(db, workspace_id, current_user)
    try:
        auth.require_request_read(workspace_id=workspace_id, user_id=current_user.id)
    except IEANError as exc:
        raise _error(exc, 403) from exc

    try:
        request = EvidenceRequestService(db).get_request(
            workspace_id=workspace_id,
            request_id=request_id,
        )
    except IEANError as exc:
        raise _error(exc, 404) from exc

    return {
        "request": asdict(request),
        "submissions": SubmissionService(db).list_submissions(
            workspace_id=workspace_id,
            request_id=request_id,
        ),
    }


@router.post("/requests/{request_id}/invite")
def issue_evidence_invitation(
    workspace_id: int,
    request_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    auth = _actor_auth(db, workspace_id, current_user)
    try:
        auth.require_request_manage(workspace_id=workspace_id, user_id=current_user.id)
    except IEANError as exc:
        raise _error(exc, 403) from exc

    try:
        result = InvitationService(db).issue_invitation(
            workspace_id=workspace_id,
            request_id=request_id,
            issued_by_user_id=current_user.id,
        )
    except IEANError as exc:
        raise _error(exc, 404) from exc

    log_audit_event(
        db,
        event_type="iean_invitation_issued",
        entity_type="iean_invitation",
        entity_id=str(result["invitation_id"]),
        actor_id=str(current_user.id),
        workspace_id=str(workspace_id),
        new_state={
            "request_id": request_id,
            "delivery_state": result["delivery_state"],
            "expires_at": result["expires_at"],
        },
    )
    return result


@router.post("/requests/{request_id}/revoke")
def revoke_evidence_request(
    workspace_id: int,
    request_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    auth = _actor_auth(db, workspace_id, current_user)
    try:
        auth.require_request_revoke(workspace_id=workspace_id, user_id=current_user.id)
    except IEANError as exc:
        raise _error(exc, 403) from exc

    service = EvidenceRequestService(db)
    try:
        row = service.get_request(workspace_id=workspace_id, request_id=request_id)
        service.set_status(request_id=request_id, status=RequestStatus.REVOKED)
        invitation_rows = InvitationService(db)
        # Revoke every active invitation belonging to the request.
        from app.models.iean_invitation import IEANInvitation
        active_invites = (
            db.query(IEANInvitation)
            .filter(
                IEANInvitation.request_id == request_id,
                IEANInvitation.status.in_([
                    InvitationStatus.ISSUED.value,
                    InvitationStatus.ACCEPTED.value,
                ]),
            )
            .all()
        )
        for invitation in active_invites:
            invitation_rows.revoke(invitation_id=invitation.invitation_id)
    except IEANError as exc:
        raise _error(exc, 404) from exc

    log_audit_event(
        db,
        event_type="iean_request_revoked",
        entity_type="iean_evidence_request",
        entity_id=request_id,
        actor_id=str(current_user.id),
        workspace_id=str(workspace_id),
        new_state={"status": "REVOKED"},
    )
    return {"request_id": request_id, "status": "REVOKED"}


@router.get("/submissions")
def list_submissions(
    workspace_id: int,
    request_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    auth = _actor_auth(db, workspace_id, current_user)
    try:
        auth.require_submission_review(workspace_id=workspace_id, user_id=current_user.id)
    except IEANError as exc:
        raise _error(exc, 403) from exc
    return {"submissions": SubmissionService(db).list_submissions(workspace_id=workspace_id, request_id=request_id)}


@router.post("/submissions/{submission_id}/review")
def review_submission(
    workspace_id: int,
    submission_id: str,
    payload: SubmissionReviewPayload,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    auth = _actor_auth(db, workspace_id, current_user)
    try:
        auth.require_submission_review(workspace_id=workspace_id, user_id=current_user.id)
    except IEANError as exc:
        raise _error(exc, 403) from exc

    # Phase 1 records the human review as an audit decision. It deliberately does
    # not mutate canonical evidence or the claim lifecycle.
    submissions = SubmissionService(db).list_submissions(workspace_id=workspace_id)
    target = next((row for row in submissions if row["submission_id"] == submission_id), None)
    if target is None:
        raise HTTPException(status_code=404, detail="IEAN submission not found")

    # This is an IEAN human review disposition only. It does not verify or
    # publish canonical evidence and does not change claim lifecycle state.
    audit_event = log_audit_event(
        db,
        event_type="iean_submission_reviewed",
        entity_type="iean_submission",
        entity_id=submission_id,
        actor_id=str(current_user.id),
        workspace_id=str(workspace_id),
        new_state={
            "decision": payload.decision,
            "note": payload.note,
        },
    )

    # log_audit_event commits by default. The notification append is a separate
    # best-effort transaction; a publisher failure cannot remove the audit row.
    publish_iean_submission_review_best_effort(
        db,
        audit_event_id=audit_event.id,
    )
    return {
        "submission_id": submission_id,
        "review_recorded": True,
        "decision": payload.decision,
    }
