from __future__ import annotations

from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship

from app.core.db import Base


class IEANEvidenceRequest(Base):
    """Durable, claim-scoped request for an external evidence contribution."""

    __tablename__ = "iean_evidence_requests"
    __table_args__ = (
        Index("ix_iean_requests_workspace_status", "workspace_id", "status"),
        Index("ix_iean_requests_claim", "workspace_id", "claim_id", "claim_version"),
        Index("ix_iean_requests_participant", "participant_id", "status"),
        Index("ix_iean_requests_expires_at", "expires_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    request_id = Column(String(64), nullable=False, unique=True, index=True)

    workspace_id = Column(
        Integer,
        ForeignKey("workspaces.id"),
        nullable=False,
        index=True,
    )
    requested_by_user_id = Column(
        Integer,
        ForeignKey("users.id"),
        nullable=False,
        index=True,
    )
    participant_id = Column(
        String(64),
        ForeignKey("external_participants.participant_id"),
        nullable=False,
        index=True,
    )

    claim_id = Column(Integer, nullable=False, index=True)
    claim_version = Column(Integer, nullable=False, index=True)
    evidence_class = Column(String(48), nullable=False, index=True)

    scope_json = Column(JSONB, nullable=False, default=dict)
    purpose = Column(Text, nullable=False)
    instructions = Column(Text, nullable=True)

    period_start = Column(DateTime(timezone=True), nullable=True)
    period_end = Column(DateTime(timezone=True), nullable=True)

    status = Column(String(48), nullable=False, default="DRAFT", index=True)
    issued_at = Column(DateTime(timezone=True), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
    accepted_at = Column(DateTime(timezone=True), nullable=True)
    cancelled_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )
    revision = Column(Integer, nullable=False, default=1)

    workspace = relationship("Workspace")
    requested_by = relationship("User", foreign_keys=[requested_by_user_id])
    participant = relationship("ExternalParticipant")
