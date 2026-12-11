from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import relationship

from app.core.db import Base


class IEANInvitation(Base):
    """One-time scoped invitation granting external access to an IEAN request."""

    __tablename__ = "iean_invitations"
    __table_args__ = (
        UniqueConstraint("invitation_id", "participant_id", name="uq_iean_invitations_invitation_participant"),
        ForeignKeyConstraint(
            ["request_id", "participant_id"],
            ["iean_evidence_requests.request_id", "iean_evidence_requests.participant_id"],
            name="fk_iean_invitations_request_participant",
        ),
        Index("ix_iean_invitations_request_status", "request_id", "status"),
        Index("ix_iean_invitations_expires_at", "expires_at"),
    )

    id = Column(BigInteger, primary_key=True, index=True)
    invitation_id = Column(String(64), nullable=False, unique=True, index=True)

    request_id = Column(
        String(64),
        ForeignKey("iean_evidence_requests.request_id"),
        nullable=False,
        index=True,
    )
    participant_id = Column(
        String(64),
        ForeignKey("external_participants.participant_id"),
        nullable=False,
        index=True,
    )
    issued_by_user_id = Column(
        Integer,
        ForeignKey("users.id"),
        nullable=False,
        index=True,
    )

    token_hash = Column(String(64), nullable=False, unique=True, index=True)
    status = Column(String(32), nullable=False, default="ISSUED", index=True)

    issued_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
    accepted_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    declined_at = Column(DateTime(timezone=True), nullable=True)

    request = relationship("IEANEvidenceRequest", foreign_keys=[request_id])
    participant = relationship("ExternalParticipant", foreign_keys=[participant_id])
    issued_by = relationship("User", foreign_keys=[issued_by_user_id])
