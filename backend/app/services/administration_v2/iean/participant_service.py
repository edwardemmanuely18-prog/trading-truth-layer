from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy.orm import Session

from app.models.external_participant import ExternalParticipant

from .authorization_service import IEANAuthorizationService
from .contracts import (
    ExternalParticipantContract,
    IdentityAssuranceState,
    ParticipantStatus,
    ParticipantType,
)
from .errors import ParticipantNotFound


class ExternalParticipantService:
    """Lifecycle service for IEAN external participants."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.authorization = IEANAuthorizationService(db)

    @staticmethod
    def _contract(row: ExternalParticipant) -> ExternalParticipantContract:
        return ExternalParticipantContract(
            participant_id=row.participant_id,
            workspace_id=row.workspace_id,
            participant_type=ParticipantType(row.participant_type),
            name=row.display_name,
            organization=row.organization_name,
            email=row.email,
            identity_assurance_state=IdentityAssuranceState(
                row.identity_assurance_level
            ),
            status=ParticipantStatus(row.status),
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def register_participant(
        self,
        *,
        workspace_id: int,
        created_by_user_id: int,
        participant_type: ParticipantType,
        display_name: str,
        organization_name: str | None,
        email: str | None,
        notes: str | None = None,
    ) -> ExternalParticipantContract:
        display_name = display_name.strip()
        if not display_name:
            raise ValueError("display_name is required")
        if len(display_name) > 255:
            raise ValueError("display_name exceeds 255 characters")

        normalized_email = email.strip().lower() if email else None
        if normalized_email and len(normalized_email) > 320:
            raise ValueError("email exceeds 320 characters")
        normalized_org = organization_name.strip() if organization_name else None

        if normalized_email:
            existing = (
                self.db.query(ExternalParticipant)
                .filter(
                    ExternalParticipant.workspace_id == workspace_id,
                    ExternalParticipant.email == normalized_email,
                    ExternalParticipant.status != ParticipantStatus.DISABLED.value,
                )
                .first()
            )
            if existing:
                return self._contract(existing)

        now = datetime.now(timezone.utc)
        row = ExternalParticipant(
            participant_id=f"EPN-{uuid4().hex.upper()}",
            workspace_id=workspace_id,
            created_by_user_id=created_by_user_id,
            participant_type=participant_type.value,
            display_name=display_name,
            organization_name=normalized_org,
            email=normalized_email,
            identity_assurance_level=IdentityAssuranceState.DECLARED.value,
            status=ParticipantStatus.ACTIVE.value,
            notes=notes.strip() if notes else None,
            created_at=now,
            updated_at=now,
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return self._contract(row)

    def get_participant(
        self, *, workspace_id: int, participant_id: str
    ) -> ExternalParticipantContract:
        row = (
            self.db.query(ExternalParticipant)
            .filter(
                ExternalParticipant.workspace_id == workspace_id,
                ExternalParticipant.participant_id == participant_id,
            )
            .first()
        )
        if row is None:
            raise ParticipantNotFound(participant_id)
        return self._contract(row)

    def list_participants(
        self, *, workspace_id: int, include_disabled: bool = False
    ) -> list[ExternalParticipantContract]:
        query = self.db.query(ExternalParticipant).filter(
            ExternalParticipant.workspace_id == workspace_id
        )
        if not include_disabled:
            query = query.filter(
                ExternalParticipant.status != ParticipantStatus.DISABLED.value
            )
        rows = query.order_by(ExternalParticipant.created_at.desc()).all()
        return [self._contract(row) for row in rows]

    def set_status(
        self,
        *,
        workspace_id: int,
        participant_id: str,
        status: ParticipantStatus,
    ) -> ExternalParticipantContract:
        row = (
            self.db.query(ExternalParticipant)
            .filter(
                ExternalParticipant.workspace_id == workspace_id,
                ExternalParticipant.participant_id == participant_id,
            )
            .populate_existing()
            .with_for_update()
            .first()
        )
        if row is None:
            raise ParticipantNotFound(participant_id)

        now = datetime.now(timezone.utc)
        row.status = status.value
        row.updated_at = now
        row.disabled_at = now if status is ParticipantStatus.DISABLED else None
        self.db.flush()

        if status in {ParticipantStatus.DISABLED, ParticipantStatus.SUSPENDED}:
            self._revoke_external_authority(
                workspace_id=workspace_id,
                participant_id=participant_id,
                actor_user_id=row.created_by_user_id,
                reason=f"Participant status changed to {status.value}",
            )

        self.db.commit()
        self.db.refresh(row)
        return self._contract(row)

    def _revoke_external_authority(
        self,
        *,
        workspace_id: int,
        participant_id: str,
        actor_user_id: int,
        reason: str,
    ) -> None:
        from app.models.iean_invitation import IEANInvitation
        from app.models.iean_submission_session import IEANSubmissionSession
        from .contracts import InvitationStatus

        now = datetime.now(timezone.utc)
        invitations = (
            self.db.query(IEANInvitation)
            .filter(
                IEANInvitation.participant_id == participant_id,
                IEANInvitation.status.in_(
                    [
                        InvitationStatus.ISSUED.value,
                        InvitationStatus.ACCEPTED.value,
                    ]
                ),
            )
            .order_by(IEANInvitation.invitation_id.asc())
            .populate_existing()
            .with_for_update()
            .all()
        )
        for invitation in invitations:
            invitation.status = InvitationStatus.REVOKED.value
            invitation.revoked_at = now
            sessions = (
                self.db.query(IEANSubmissionSession)
                .filter(
                    IEANSubmissionSession.invitation_id == invitation.invitation_id,
                    IEANSubmissionSession.status == "ACTIVE",
                )
                .order_by(IEANSubmissionSession.session_id.asc())
                .populate_existing()
                .with_for_update()
                .all()
            )
            for session in sessions:
                session.status = "REVOKED"
                session.revoked_at = now
            self.authorization.revoke_invitation_grants(
                invitation_id=invitation.invitation_id,
                actor_user_id=actor_user_id,
                workspace_id=workspace_id,
                reason=reason,
            )

    def record_identity_assurance(
        self,
        *,
        workspace_id: int,
        participant_id: str,
        level: IdentityAssuranceState,
    ) -> ExternalParticipantContract:
        row = (
            self.db.query(ExternalParticipant)
            .filter(
                ExternalParticipant.workspace_id == workspace_id,
                ExternalParticipant.participant_id == participant_id,
            )
            .first()
        )
        if row is None:
            raise ParticipantNotFound(participant_id)

        row.identity_assurance_level = level.value
        row.updated_at = datetime.now(timezone.utc)
        self.db.commit()
        self.db.refresh(row)
        return self._contract(row)
