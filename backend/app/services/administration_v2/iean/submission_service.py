from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.security import hash_token
from app.core.rls_context import (
    set_rls_context,
    set_rls_iean_request_scope,
    set_rls_iean_session_scope,
    set_rls_iean_session_token_context,
)
from app.models.external_participant import ExternalParticipant
from app.models.iean_evidence_request import IEANEvidenceRequest
from app.models.iean_invitation import IEANInvitation
from app.models.iean_submission import IEANSubmission
from app.models.iean_submission_session import IEANSubmissionSession
from app.services.notifications_v2.iean_publisher import (
    publish_iean_submission_registered_best_effort,
)

from .assurance_service import SubmissionAssuranceService
from .attestation_service import AttestationService
from .authorization_service import IEANAuthorizationService
from .contracts import (
    AssuranceState,
    EvidenceClass,
    ParticipantStatus,
    RequestStatus,
    SubmissionStatus,
)
from .errors import (
    DuplicateSubmission,
    InvitationExpired,
    InvitationRevoked,
    RequestNotFound,
    ScopeViolation,
    SubmissionAssuranceFailed,
    SubmissionNotFound,
)
from .invitation_service import InvitationService
from .lifecycle_service import IEANLifecycleService
from .request_service import EvidenceRequestService
from .uea_bridge import IEANUEABridge


class SubmissionService:
    """Own the external IEAN submission lifecycle up to canonical Registry entry."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.requests = EvidenceRequestService(db)
        self.invitations = InvitationService(db)
        self.authorization = IEANAuthorizationService(db)
        self.lifecycle = IEANLifecycleService()

    @staticmethod
    def _hash_payload(payload: Mapping[str, Any]) -> str:
        canonical = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            default=str,
        ).encode("utf-8")
        return hashlib.sha256(canonical).hexdigest()

    @staticmethod
    def _payload_size(payload: Mapping[str, Any]) -> int:
        canonical = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            default=str,
        ).encode("utf-8")
        return len(canonical)

    def _resolve_session_hash(
        self,
        session_token_hash: str,
        *,
        allow_lifecycle_normalization: bool = False,
    ) -> IEANSubmissionSession:
        token_hash = str(session_token_hash or "").strip().lower()
        if len(token_hash) != 64 or any(ch not in "0123456789abcdef" for ch in token_hash):
            raise InvitationRevoked("Invalid IEAN submission session")

        # First establish an exact external-session bootstrap scope. Do not use
        # ttl.session_token_hash: that GUC belongs exclusively to internal
        # authenticated browser sessions.
        set_rls_iean_session_token_context(self.db, token_hash)
        session_query = (
            self.db.query(IEANSubmissionSession)
            .filter(IEANSubmissionSession.session_token_hash == token_hash)
        )
        # Real SQLAlchemy Query exposes populate_existing(), which is required
        # to refresh any identity-mapped session row before authorization.
        # Minimal contract-test query doubles may implement only filter/first;
        # keep them compatible without weakening the production SQLAlchemy path.
        populate_existing = getattr(session_query, "populate_existing", None)
        if callable(populate_existing):
            session_query = populate_existing()
        session = session_query.first()
        if session is None:
            raise InvitationRevoked("Invalid IEAN submission session")

        # Promote the token bootstrap to the persisted session/invitation/
        # participant relationship before reading its parent invitation.
        set_rls_iean_session_scope(
            self.db,
            session_id=session.session_id,
            invitation_id=session.invitation_id,
            participant_id=session.participant_id,
        )
        invitation = (
            self.db.query(IEANInvitation)
            .filter(IEANInvitation.invitation_id == session.invitation_id)
            .first()
        )
        if invitation is None or invitation.participant_id != session.participant_id:
            raise ScopeViolation("Submission session invitation binding is invalid.")

        set_rls_iean_request_scope(
            self.db,
            request_id=invitation.request_id,
            participant_id=session.participant_id,
        )

        now = datetime.now(timezone.utc)
        if session.status != "ACTIVE" or session.revoked_at is not None:
            raise InvitationRevoked(session.session_id)
        if session.completed_at is not None and not allow_lifecycle_normalization:
            raise InvitationRevoked("IEAN submission session is already completed")
        if session.expires_at <= now and not allow_lifecycle_normalization:
            # Read paths deny the expired bearer session without attempting a
            # row mutation. Write paths acquire the parent/session locks and
            # persist the EXPIRED transition before returning the denial.
            raise InvitationExpired(session.session_id)

        # This resolver is a read/authorization boundary. Do not mutate
        # last_seen_at here: the C2.4A runtime envelope is SELECT-only.
        return session

    def resolve_session(self, raw_session_token: str) -> IEANSubmissionSession:
        token = str(raw_session_token or "").strip()
        if len(token) < 20:
            raise InvitationRevoked("Invalid IEAN submission session")
        return self._resolve_session_hash(hash_token(token))

    def _lock_session_context(
        self,
        session_token_hash: str,
    ) -> tuple[IEANSubmissionSession, IEANInvitation, IEANEvidenceRequest, ExternalParticipant]:
        """Lock and validate the complete external lifecycle chain for writes.

        Lock order is participant -> request -> invitation -> session ->
        submission. It matches the participant-suspension and invitation-revoke
        paths. Token/bootstrap resolution remains read-only; state transitions
        happen only after the authoritative rows are locked.
        """
        session_seed = self._resolve_session_hash(
            session_token_hash,
            allow_lifecycle_normalization=True,
        )
        invitation_seed = (
            self.db.query(IEANInvitation)
            .filter(IEANInvitation.invitation_id == session_seed.invitation_id)
            .first()
        )
        if invitation_seed is None:
            raise InvitationExpired("Invitation no longer exists")
        request_seed = (
            self.db.query(IEANEvidenceRequest)
            .filter(IEANEvidenceRequest.request_id == invitation_seed.request_id)
            .first()
        )
        if request_seed is None:
            raise RequestNotFound(invitation_seed.request_id)

        participant = (
            self.db.query(ExternalParticipant)
            .filter(
                ExternalParticipant.workspace_id == request_seed.workspace_id,
                ExternalParticipant.participant_id == session_seed.participant_id,
            )
            .populate_existing()
            .with_for_update()
            .first()
        )
        request = (
            self.db.query(IEANEvidenceRequest)
            .filter(
                IEANEvidenceRequest.workspace_id == request_seed.workspace_id,
                IEANEvidenceRequest.request_id == invitation_seed.request_id,
            )
            .populate_existing()
            .with_for_update()
            .first()
        )
        invitation = (
            self.db.query(IEANInvitation)
            .filter(IEANInvitation.invitation_id == session_seed.invitation_id)
            .populate_existing()
            .with_for_update()
            .first()
        )
        session = (
            self.db.query(IEANSubmissionSession)
            .filter(
                IEANSubmissionSession.session_id == session_seed.session_id,
                IEANSubmissionSession.session_token_hash == session_token_hash,
            )
            .populate_existing()
            .with_for_update()
            .first()
        )
        if participant is None or request is None or invitation is None or session is None:
            raise ScopeViolation("IEAN lifecycle parent chain could not be locked")
        if (
            invitation.request_id != request.request_id
            or invitation.participant_id != participant.participant_id
            or session.invitation_id != invitation.invitation_id
            or session.participant_id != participant.participant_id
            or request.participant_id != participant.participant_id
            or request.workspace_id != participant.workspace_id
        ):
            raise ScopeViolation("IEAN lifecycle parent chain changed during validation")

        now = datetime.now(timezone.utc)
        if session.status != "ACTIVE" or session.revoked_at is not None:
            raise InvitationRevoked(session.session_id)
        if session.completed_at is not None:
            session.status = "COMPLETED"
            self.db.commit()
            raise InvitationRevoked("IEAN submission session is already completed")

        # Expiry is evaluated before invitation/request state rejection so an
        # expired parent yields the matching EXPIRED terminal state. This keeps
        # the database timestamp constraints and lifecycle status consistent.
        if (
            session.expires_at <= now
            or invitation.status == "EXPIRED"
            or invitation.expires_at <= now
            or request.status == RequestStatus.EXPIRED.value
            or request.expires_at <= now
        ):
            session.status = "EXPIRED"
            self.db.commit()
            if session.expires_at <= now:
                raise InvitationExpired(session.session_id)
            if invitation.status == "EXPIRED" or invitation.expires_at <= now:
                raise InvitationExpired(invitation.invitation_id)
            raise InvitationExpired(request.request_id)

        if invitation.status != "ACCEPTED":
            session.status = "REVOKED"
            session.revoked_at = now
            self.db.commit()
            raise InvitationRevoked(invitation.invitation_id)
        if participant.status != ParticipantStatus.ACTIVE.value:
            session.status = "REVOKED"
            session.revoked_at = now
            self.db.commit()
            raise InvitationRevoked("External participant is not active")

        valid_request_states = {
            RequestStatus.ACCEPTED.value,
            RequestStatus.SUBMITTED.value,
            RequestStatus.PRESERVED.value,
            RequestStatus.ASSURED.value,
            RequestStatus.CANONICALIZATION_PENDING.value,
        }
        if request.status not in valid_request_states:
            # DRAFT/AUTHORIZED/ISSUED/DECLINED/REVOKED/CANCELLED/FAILED/
            # REGISTERED requests cannot authorize an active submission session.
            session.status = "REVOKED"
            session.revoked_at = now
            self.db.commit()
            raise InvitationRevoked(request.request_id)

        return session, invitation, request, participant

    def _resolve_context(
        self,
        session: IEANSubmissionSession,
        *,
        invitation: IEANInvitation | None = None,
        request: IEANEvidenceRequest | None = None,
        participant: ExternalParticipant | None = None,
    ) -> tuple[IEANInvitation, IEANEvidenceRequest, ExternalParticipant]:
        if invitation is None:
            invitation = (
                self.db.query(IEANInvitation)
                .filter(IEANInvitation.invitation_id == session.invitation_id)
                .first()
            )
        if invitation is None:
            raise InvitationExpired("Invitation no longer exists")
        if invitation.participant_id != session.participant_id:
            raise ScopeViolation("Submission session participant binding is invalid.")
        if invitation.status != "ACCEPTED":
            raise InvitationRevoked(invitation.invitation_id)
        if invitation.expires_at <= datetime.now(timezone.utc):
            raise InvitationExpired(invitation.invitation_id)

        if request is None:
            request = (
                self.db.query(IEANEvidenceRequest)
                .filter(IEANEvidenceRequest.request_id == invitation.request_id)
                .first()
            )
        if request is None:
            raise RequestNotFound(invitation.request_id)
        if request.expires_at <= datetime.now(timezone.utc):
            raise InvitationExpired(request.request_id)
        if request.status in {
            RequestStatus.REVOKED.value,
            RequestStatus.CANCELLED.value,
            RequestStatus.EXPIRED.value,
            RequestStatus.FAILED.value,
            RequestStatus.REGISTERED.value,
        }:
            raise InvitationRevoked(request.request_id)

        if participant is None:
            participant = (
                self.db.query(ExternalParticipant)
                .filter(
                    ExternalParticipant.participant_id == session.participant_id,
                    ExternalParticipant.workspace_id == request.workspace_id,
                )
                .first()
            )
        if participant is None:
            raise RequestNotFound(request.request_id)
        if participant.status != ParticipantStatus.ACTIVE.value:
            raise InvitationRevoked("External participant is not active")

        return invitation, request, participant

    def get_submission_context(self, raw_session_token: str) -> dict[str, Any]:
        session = self.resolve_session(raw_session_token)
        invitation, request, participant = self._resolve_context(session)
        self.authorization.require_external_submission(
            participant=participant,
            request=request,
            session_id=session.session_id,
            invitation_id=invitation.invitation_id,
        )

        self.db.commit()
        return {
            "session_id": session.session_id,
            "participant": {
                "participant_id": participant.participant_id,
                "display_name": participant.display_name,
                "organization_name": participant.organization_name,
                "participant_type": participant.participant_type,
                "identity_assurance_level": participant.identity_assurance_level,
            },
            "request": {
                "request_id": request.request_id,
                "workspace_id": request.workspace_id,
                "claim_id": request.claim_id,
                "claim_version": request.claim_version,
                "evidence_class": request.evidence_class,
                "purpose": request.purpose,
                "instructions": request.instructions,
                "period_start": request.period_start.isoformat() if request.period_start else None,
                "period_end": request.period_end.isoformat() if request.period_end else None,
                "scope": request.scope_json or {},
                "expires_at": request.expires_at.isoformat(),
                "status": request.status,
            },
        }

    def start(self, *, session_token_hash: str, request_id: str) -> IEANSubmission:
        session, invitation, request, participant = self._lock_session_context(session_token_hash)
        if request.request_id != request_id:
            raise ScopeViolation("Submission request does not match the active IEAN session.")

        self.authorization.require_external_submission(
            participant=participant,
            request=request,
            session_id=session.session_id,
            invitation_id=invitation.invitation_id,
        )

        existing = (
            self.db.query(IEANSubmission)
            .filter(
                IEANSubmission.request_id == request.request_id,
                IEANSubmission.participant_id == participant.participant_id,
                IEANSubmission.status.in_([
                    SubmissionStatus.STARTED.value,
                    SubmissionStatus.SUBMITTED.value,
                    SubmissionStatus.READY_FOR_CANONICALIZATION.value,
                ]),
            )
            .order_by(IEANSubmission.created_at.desc())
            .populate_existing()
            .with_for_update()
            .first()
        )
        if existing is not None:
            metadata = dict(existing.artifact_metadata_json or {})
            iean_metadata = dict(metadata.get("iean") or {})
            existing_session_id = iean_metadata.get("session_id") or metadata.get("session_id")
            if existing_session_id == session.session_id:
                return existing

        now = datetime.now(timezone.utc)
        submission = IEANSubmission(
            submission_id=f"SUB-{uuid4().hex.upper()}",
            request_id=request.request_id,
            participant_id=participant.participant_id,
            evidence_class=request.evidence_class,
            status=SubmissionStatus.STARTED.value,
            assurance_state=AssuranceState.NOT_ASSESSED.value,
            raw_payload_json={},
            attestation_payload_json=None,
            assurance_report_json=None,
            artifact_metadata_json={
                "iean": {
                    "session_id": session.session_id,
                    "invitation_id": invitation.invitation_id,
                    "started_at": now.isoformat(),
                }
            },
            content_hash=None,
            canonical_evidence_id=None,
            canonicalization_state="PENDING_UEA",
            submitted_at=None,
            withdrawn_at=None,
            created_at=now,
            updated_at=now,
            revision=1,
        )
        self.db.add(submission)
        session.last_seen_at = now
        self.db.commit()
        self.db.refresh(submission)
        return submission

    def finalize(
        self,
        *,
        session_token_hash: str,
        submission_id: str,
        payload: Mapping[str, Any],
    ) -> IEANSubmission:
        session, invitation, request, participant = self._lock_session_context(session_token_hash)
        self.authorization.require_external_submission(
            participant=participant,
            request=request,
            session_id=session.session_id,
            invitation_id=invitation.invitation_id,
            submission_id=submission_id,
        )

        submission = (
            self.db.query(IEANSubmission)
            .filter(
                IEANSubmission.submission_id == submission_id,
                IEANSubmission.request_id == request.request_id,
                IEANSubmission.participant_id == participant.participant_id,
            )
            .populate_existing()
            .with_for_update()
            .first()
        )
        if submission is None:
            raise SubmissionNotFound(submission_id)

        if submission.status != SubmissionStatus.STARTED.value:
            raise ValueError(f"Submission cannot be finalized from {submission.status}")

        expected_class = EvidenceClass(request.evidence_class)
        submitted_class = EvidenceClass(submission.evidence_class)
        if submitted_class is not expected_class:
            raise ScopeViolation("Submission evidence class does not match the IEAN request.")

        # Bind the session to the started submission. The schema intentionally keeps
        # session_id out of the submission columns; it is preserved in artifact metadata.
        started_metadata = dict(submission.artifact_metadata_json or {})
        iean_metadata = dict(started_metadata.get("iean") or {})
        if iean_metadata.get("session_id") != session.session_id:
            raise ScopeViolation("Submission is not bound to this exact IEAN session.")

        content_hash = self._hash_payload(payload)
        duplicate = (
            self.db.query(IEANSubmission)
            .filter(
                IEANSubmission.request_id == request.request_id,
                IEANSubmission.content_hash == content_hash,
                IEANSubmission.submission_id != submission.submission_id,
            )
            .first()
        )
        if duplicate:
            raise DuplicateSubmission(duplicate.submission_id)

        assurance = SubmissionAssuranceService.assess(
            evidence_class=expected_class,
            payload=payload,
        )
        attestation = AttestationService.build(
            evidence_class=expected_class,
            payload=payload,
        )

        now = datetime.now(timezone.utc)
        submission.raw_payload_json = dict(payload)
        submission.attestation_payload_json = attestation
        submission.assurance_report_json = {
            "state": assurance.state.value,
            "checks": dict(assurance.checks),
            "warnings": list(assurance.warnings),
            "failures": list(assurance.failures),
            "assessed_at": assurance.assessed_at.isoformat(),
        }
        submission.content_hash = content_hash
        submission.submitted_at = now
        submission.updated_at = now
        submission.revision += 1

        if assurance.state is not AssuranceState.PASSED:
            self.lifecycle.transition_submission(
                SubmissionStatus.STARTED.value,
                SubmissionStatus.SUBMITTED,
            )
            self.lifecycle.transition_submission(
                SubmissionStatus.SUBMITTED.value,
                SubmissionStatus.ASSURANCE_FAILED,
            )
            submission.status = SubmissionStatus.ASSURANCE_FAILED.value
            submission.assurance_state = assurance.state.value
            submission.canonicalization_state = "PENDING_UEA"
            session.last_seen_at = now
            self.db.commit()
            self.db.refresh(submission)
            raise SubmissionAssuranceFailed(
                "; ".join(assurance.failures) or "IEAN submission assurance failed."
            )

        # STARTED -> SUBMITTED -> READY_FOR_CANONICALIZATION
        self.lifecycle.transition_submission(
            SubmissionStatus.STARTED.value,
            SubmissionStatus.SUBMITTED,
        )
        self.lifecycle.transition_submission(
            SubmissionStatus.SUBMITTED.value,
            SubmissionStatus.READY_FOR_CANONICALIZATION,
        )
        submission.status = SubmissionStatus.READY_FOR_CANONICALIZATION.value
        submission.assurance_state = assurance.state.value
        submission.canonicalization_state = "PENDING_UEA"

        # ACCEPTED -> SUBMITTED -> PRESERVED -> ASSURED -> CANONICALIZATION_PENDING
        if request.status == RequestStatus.ACCEPTED.value:
            self.lifecycle.transition_request(request.status, RequestStatus.SUBMITTED)
            request.status = RequestStatus.SUBMITTED.value
            request.updated_at = now
            request.revision += 1
        if request.status == RequestStatus.SUBMITTED.value:
            self.lifecycle.transition_request(request.status, RequestStatus.PRESERVED)
            request.status = RequestStatus.PRESERVED.value
            request.updated_at = now
            request.revision += 1
        self.lifecycle.transition_request(request.status, RequestStatus.ASSURED)
        request.status = RequestStatus.ASSURED.value
        request.updated_at = now
        request.revision += 1
        self.lifecycle.transition_request(request.status, RequestStatus.CANONICALIZATION_PENDING)
        request.status = RequestStatus.CANONICALIZATION_PENDING.value
        request.updated_at = now
        request.revision += 1

        session.status = "COMPLETED"
        session.completed_at = now
        session.last_seen_at = now
        self.db.commit()
        self.db.refresh(submission)

        try:
            handoff = IEANUEABridge.synchronize_submission(
                submission=submission,
                request=request,
                invitation=invitation,
                session=session,
                participant=participant,
                raw_payload=payload,
                attestation_payload=attestation,
            )
        except Exception as exc:
            # The UEA call failed before a durable canonical Registry result was
            # confirmed. Keep IEAN truthful: no canonical_evidence_id is assigned.
            self.lifecycle.transition_submission(
                submission.status,
                SubmissionStatus.REJECTED,
            )
            submission.status = SubmissionStatus.REJECTED.value
            submission.assurance_state = AssuranceState.PASSED.value
            submission.canonicalization_state = "FAILED"
            submission.updated_at = datetime.now(timezone.utc)
            submission.revision += 1
            self.lifecycle.transition_request(
                request.status,
                RequestStatus.FAILED,
            )
            request.status = RequestStatus.FAILED.value
            request.updated_at = submission.updated_at
            request.revision += 1
            self.db.commit()
            raise RuntimeError(f"IEAN → UEA canonicalization failed: {exc}") from exc

        canonical_evidence_id = str(handoff["canonical_evidence_id"])
        self.lifecycle.transition_submission(submission.status, SubmissionStatus.CANONICALIZED)
        submission.status = SubmissionStatus.CANONICALIZED.value
        submission.canonical_evidence_id = canonical_evidence_id
        submission.canonicalization_state = "REGISTERED"
        submission.updated_at = datetime.now(timezone.utc)
        submission.revision += 1

        self.lifecycle.transition_request(
            request.status,
            RequestStatus.REGISTERED,
        )
        request.status = RequestStatus.REGISTERED.value
        request.updated_at = submission.updated_at
        request.revision += 1
        session.status = "COMPLETED"
        session.completed_at = session.completed_at or submission.updated_at
        session.last_seen_at = submission.updated_at
        self.db.commit()
        self.db.refresh(submission)

        # The verified request scope intentionally clears the session GUC. The
        # registration notification requires the exact request + session +
        # participant tuple, so restore only the already-verified session ID
        # while preserving the request and participant scope. Internal
        # user/workspace identity remains cleared in this external flow.
        set_rls_context(
            self.db,
            iean_session_id=session.session_id,
        )

        # The canonical Registry handoff and IEAN REGISTERED transition are
        # already committed. Publish the in-app source event in a separate
        # best-effort transaction so a Notifications failure can never reverse
        # canonical evidence registration. The source projector reconciler can
        # recover this durable source state if the append is temporarily down.
        publish_iean_submission_registered_best_effort(
            self.db,
            submission_id=submission.submission_id,
        )
        return submission

    def submit(
        self,
        *,
        raw_session_token: str,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Backward-compatible one-call submission endpoint.

        This preserves the existing `/external/iean/submit` contract while routing
        it through the canonical start/finalize lifecycle.
        """
        session = self.resolve_session(raw_session_token)
        _, request, _ = self._resolve_context(session)
        started = self.start(
            session_token_hash=session.session_token_hash,
            request_id=request.request_id,
        )
        finalized = self.finalize(
            session_token_hash=session.session_token_hash,
            submission_id=started.submission_id,
            payload=payload,
        )
        return self._result_payload(finalized)

    @staticmethod
    def _result_payload(submission: IEANSubmission) -> dict[str, Any]:
        return {
            "submission_id": submission.submission_id,
            "request_id": submission.request_id,
            "status": submission.status,
            "assurance_state": submission.assurance_state,
            "content_hash": submission.content_hash,
            "canonicalization_state": submission.canonicalization_state,
            "canonical_evidence_id": submission.canonical_evidence_id,
            "message": "Submission is now canonicalized through UEA and registered at the Evidence Registry.",
        }

    def list_submissions(
        self,
        *,
        workspace_id: int,
        request_id: str | None = None,
    ) -> list[dict[str, Any]]:
        query = (
            self.db.query(IEANSubmission)
            .join(
                IEANEvidenceRequest,
                IEANEvidenceRequest.request_id == IEANSubmission.request_id,
            )
            .filter(IEANEvidenceRequest.workspace_id == workspace_id)
        )
        if request_id:
            query = query.filter(IEANSubmission.request_id == request_id)

        rows = query.order_by(IEANSubmission.created_at.desc()).all()
        return [
            {
                "submission_id": row.submission_id,
                "request_id": row.request_id,
                "participant_id": row.participant_id,
                "evidence_class": row.evidence_class,
                "status": row.status,
                "assurance_state": row.assurance_state,
                "content_hash": row.content_hash,
                "canonical_evidence_id": row.canonical_evidence_id,
                "canonicalization_state": row.canonicalization_state,
                "submitted_at": row.submitted_at.isoformat() if row.submitted_at else None,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in rows
        ]


# Compatibility alias for the older external portal route implementation.
IEANSubmissionService = SubmissionService


__all__ = ["IEANSubmissionService", "SubmissionService"]
