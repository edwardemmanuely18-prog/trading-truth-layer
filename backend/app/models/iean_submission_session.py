from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, String
from sqlalchemy.orm import relationship

from app.core.db import Base


class IEANSubmissionSession(Base):
    """Short-lived server-side session created after an invitation is accepted."""

    __tablename__ = "iean_submission_sessions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["invitation_id", "participant_id"],
            ["iean_invitations.invitation_id", "iean_invitations.participant_id"],
            name="fk_iean_submission_sessions_invitation_participant",
        ),
        Index("ix_iean_sessions_invitation_status", "invitation_id", "status"),
        Index("ix_iean_sessions_expires_at", "expires_at"),
    )

    id = Column(BigInteger, primary_key=True, index=True)
    session_id = Column(String(64), nullable=False, unique=True, index=True)
    invitation_id = Column(
        String(64),
        ForeignKey("iean_invitations.invitation_id"),
        nullable=False,
        index=True,
    )
    participant_id = Column(
        String(64),
        ForeignKey("external_participants.participant_id"),
        nullable=False,
        index=True,
    )

    session_token_hash = Column(String(64), nullable=False, unique=True, index=True)
    status = Column(String(32), nullable=False, default="ACTIVE", index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    authenticated_at = Column(DateTime(timezone=True), nullable=True)
    last_seen_at = Column(DateTime(timezone=True), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)

    invitation = relationship("IEANInvitation", foreign_keys=[invitation_id])
    participant = relationship("ExternalParticipant", foreign_keys=[participant_id])
