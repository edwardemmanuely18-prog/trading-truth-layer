from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import generate_secure_token, hash_token
from app.models.external_participant import ExternalParticipant
from app.models.iean_evidence_request import IEANEvidenceRequest
from app.models.iean_invitation import IEANInvitation
from app.models.iean_submission_session import IEANSubmissionSession

from .authorization_service import IEANAuthorizationService
from .contracts import InvitationStatus, ParticipantStatus, RequestStatus
from .errors import (
    InvitationExpired,
    InvitationNotFound,
    InvitationRevoked,
    ParticipantNotFound,
    RequestNotFound,
)
from .lifecycle_service import IEANLifecycleService


class InvitationService:
    """Issue and validate short-lived, request-scoped IEAN invitations."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.authorization = IEANAuthorizationService(db)
        self.lifecycle = IEANLifecycleService()

    def issue_invitation(
        self,
        *,
        workspace_id: int,
        request_id: str,
        issued_by_user_id: int,
    ) -> dict[str, str | int]:
        request = (
            self.db.query(IEANEvidenceRequest)
            .filter(
                IEANEvidenceRequest.workspace_id == workspace_id,
                IEANEvidenceRequest.request_id == request_id,
            )
            .first()
        )
        if request is None:
            raise RequestNotFound(request_id)

        participant = (
            self.db.query(ExternalParticipant)
            .filter(
                ExternalParticipant.workspace_id == workspace_id,
                ExternalParticipant.participant_id == request.participant_id,
            )
            .first()
        )
        if participant is None:
            raise ParticipantNotFound(request.participant_id)
        if participant.status != ParticipantStatus.ACTIVE.value:
            raise ValueError("External participant is not active")

        now = datetime.now(timezone.utc)
        if request.expires_at <= now:
            self._expire_request(request, now)
            self.db.commit()
            raise InvitationExpired(request_id)

        if request.status not in {
            RequestStatus.AUTHORIZED.value,
            RequestStatus.ISSUED.value,
        }:
            raise ValueError(f"Request cannot be issued from {request.status}")

        # A new invitation supersedes any still-usable invitation for this request.
        active = (
            self.db.query(IEANInvitation)
            .filter(
                IEANInvitation.request_id == request_id,
                IEANInvitation.status.in_([
                    InvitationStatus.ISSUED.value,
                    InvitationStatus.ACCEPTED.value,
                ]),
            )
            .all()
        )
        for prior in active:
            if prior.status != InvitationStatus.REVOKED.value:
                try:
                    self.lifecycle.validate_invitation_status(
                        prior.status,
                        InvitationStatus.REVOKED,
                    )
                except Exception:
                    pass
                prior.status = InvitationStatus.REVOKED.value
                prior.revoked_at = now
                self._revoke_grants(prior.invitation_id, workspace_id, issued_by_user_id, "Invitation superseded")

        raw_token = generate_secure_token()
        token_hash = hash_token(raw_token)
        expires_at = min(
            request.expires_at,
            now + timedelta(
                hours=max(1, int(getattr(settings, "IEAN_INVITATION_EXPIRE_HOURS", 168)))
            ),
        )

        invitation = IEANInvitation(
            invitation_id=f"INV-{uuid4().hex.upper()}",
            request_id=request.request_id,
            participant_id=participant.participant_id,
            issued_by_user_id=issued_by_user_id,
            token_hash=token_hash,
            status=InvitationStatus.ISSUED.value,
            issued_at=now,
            expires_at=expires_at,
        )
        self.db.add(invitation)
        self.db.flush()

        if request.status == RequestStatus.AUTHORIZED.value:
            self.lifecycle.transition_request(request.status, RequestStatus.ISSUED)
        request.status = RequestStatus.ISSUED.value
        request.issued_at = request.issued_at or now
        request.updated_at = now
        request.revision += 1

        self.authorization.issue_external_request_grants(
            participant=participant,
            request=request,
            invitation=invitation,
            issued_by_user_id=issued_by_user_id,
            expires_at=expires_at,
        )

        # Grant persistence commits the current unit of work.
        self.db.refresh(invitation)

        base = str(getattr(settings, "FRONTEND_BASE_URL", "http://localhost:3000")).rstrip("/")
        return {
            "invitation_id": invitation.invitation_id,
            "request_id": request.request_id,
            "participant_id": participant.participant_id,
            "invitation_url": f"{base}/external/iean/{raw_token}",
            "expires_at": expires_at.isoformat(),
            "delivery_state": "ISSUED_NOT_DELIVERED",
        }

    def _revoke_grants(
        self,
        invitation_id: str,
        workspace_id: int,
        actor_user_id: int,
        reason: str,
    ) -> None:
        self.authorization.revoke_invitation_grants(
            invitation_id=invitation_id,
            actor_user_id=actor_user_id,
            workspace_id=workspace_id,
            reason=reason,
        )

    def _expire_request(self, request: IEANEvidenceRequest, now: datetime) -> None:
        if request.status not in {
            RequestStatus.EXPIRED.value,
            RequestStatus.CANCELLED.value,
            RequestStatus.REVOKED.value,
            RequestStatus.REGISTERED.value,
        }:
            if request.status == RequestStatus.ISSUED.value:
                self.lifecycle.transition_request(request.status, RequestStatus.EXPIRED)
            elif request.status == RequestStatus.ACCEPTED.value:
                self.lifecycle.transition_request(request.status, RequestStatus.EXPIRED)
            elif request.status == RequestStatus.DRAFT.value:
                # Expiry before issuance is terminal operational state; the existing
                # IEAN contract permits this automatic expiration behavior.
                pass
            request.status = RequestStatus.EXPIRED.value
            request.updated_at = now
            request.revision += 1

    def _invitation(self, raw_token: str) -> IEANInvitation:
        token = str(raw_token or "").strip()
        if not token:
            raise InvitationNotFound("Invalid invitation")

        invitation = (
            self.db.query(IEANInvitation)
            .filter(IEANInvitation.token_hash == hash_token(token))
            .first()
        )
        if invitation is None:
            raise InvitationNotFound("Invalid invitation")

        now = datetime.now(timezone.utc)
        if invitation.status == InvitationStatus.REVOKED.value:
            raise InvitationRevoked(invitation.invitation_id)
        if invitation.status == InvitationStatus.EXPIRED.value:
            raise InvitationExpired(invitation.invitation_id)
        if invitation.status == InvitationStatus.DECLINED.value:
            raise InvitationRevoked(invitation.invitation_id)
        if invitation.expires_at <= now:
            invitation.status = InvitationStatus.EXPIRED.value
            invitation.revoked_at = invitation.revoked_at
            self._revoke_grants(
                invitation.invitation_id,
                self._workspace_for_request(invitation.request_id),
                invitation.issued_by_user_id,
                "Invitation expired",
            )
            self.db.commit()
            raise InvitationExpired(invitation.invitation_id)
        return invitation

    def _workspace_for_request(self, request_id: str) -> int:
        request = (
            self.db.query(IEANEvidenceRequest.workspace_id)
            .filter(IEANEvidenceRequest.request_id == request_id)
            .scalar()
        )
        if request is None:
            raise RequestNotFound(request_id)
        return int(request)

    def resolve(self, raw_token: str) -> IEANInvitation:
        return self._invitation(raw_token)

    def accept(self, raw_token: str) -> dict[str, str]:
        invitation = self._invitation(raw_token)
        request = (
            self.db.query(IEANEvidenceRequest)
            .filter(IEANEvidenceRequest.request_id == invitation.request_id)
            .first()
        )
        if request is None:
            raise RequestNotFound(invitation.request_id)
        if request.status in {
            RequestStatus.REVOKED.value,
            RequestStatus.CANCELLED.value,
            RequestStatus.EXPIRED.value,
            RequestStatus.FAILED.value,
        }:
            raise InvitationRevoked(invitation.request_id)

        now = datetime.now(timezone.utc)
        if invitation.status == InvitationStatus.ACCEPTED.value:
            # Accepting the same invitation again is idempotent at the invitation
            # layer; a new session replaces the previous active session.
            pass
        else:
            self.lifecycle.validate_invitation_status(invitation.status, InvitationStatus.ACCEPTED)
            invitation.status = InvitationStatus.ACCEPTED.value
            invitation.accepted_at = invitation.accepted_at or now

        if request.status == RequestStatus.ISSUED.value:
            self.lifecycle.transition_request(request.status, RequestStatus.ACCEPTED)
            request.status = RequestStatus.ACCEPTED.value
            request.accepted_at = request.accepted_at or now
            request.updated_at = now
            request.revision += 1

        active_sessions = (
            self.db.query(IEANSubmissionSession)
            .filter(
                IEANSubmissionSession.invitation_id == invitation.invitation_id,
                IEANSubmissionSession.status == "ACTIVE",
            )
            .all()
        )
        for prior_session in active_sessions:
            prior_session.status = "REVOKED"
            prior_session.revoked_at = now

        session_raw = generate_secure_token()
        expires_at = min(
            invitation.expires_at,
            now + timedelta(
                minutes=max(5, int(getattr(settings, "IEAN_SESSION_EXPIRE_MINUTES", 60)))
            ),
        )
        session = IEANSubmissionSession(
            session_id=f"SES-{uuid4().hex.upper()}",
            invitation_id=invitation.invitation_id,
            participant_id=invitation.participant_id,
            session_token_hash=hash_token(session_raw),
            status="ACTIVE",
            created_at=now,
            authenticated_at=now,
            last_seen_at=now,
            expires_at=expires_at,
        )
        self.db.add(session)
        self.db.commit()
        self.db.refresh(session)
        return {
            "session_token": session_raw,
            "session_id": session.session_id,
            "request_id": invitation.request_id,
            "participant_id": invitation.participant_id,
            "expires_at": session.expires_at.isoformat(),
        }

    def revoke(
        self,
        *,
        invitation_id: str,
        actor_user_id: int | None = None,
        reason: str = "Invitation revoked",
    ) -> None:
        invitation = (
            self.db.query(IEANInvitation)
            .filter(IEANInvitation.invitation_id == invitation_id)
            .first()
        )
        if invitation is None:
            raise InvitationNotFound(invitation_id)
        if invitation.status in {
            InvitationStatus.REVOKED.value,
            InvitationStatus.EXPIRED.value,
            InvitationStatus.DECLINED.value,
        }:
            return

        now = datetime.now(timezone.utc)
        self.lifecycle.validate_invitation_status(invitation.status, InvitationStatus.REVOKED)
        invitation.status = InvitationStatus.REVOKED.value
        invitation.revoked_at = now

        sessions = (
            self.db.query(IEANSubmissionSession)
            .filter(
                IEANSubmissionSession.invitation_id == invitation_id,
                IEANSubmissionSession.status == "ACTIVE",
            )
            .all()
        )
        for session in sessions:
            session.status = "REVOKED"
            session.revoked_at = now

        workspace_id = self._workspace_for_request(invitation.request_id)
        self._revoke_grants(
            invitation_id,
            workspace_id,
            actor_user_id or invitation.issued_by_user_id,
            reason,
        )
        self.db.commit()
