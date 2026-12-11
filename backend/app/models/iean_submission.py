from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship

from app.core.db import Base


class IEANSubmission(Base):
    """Preserved external evidence submission prior to canonical Registry registration."""

    __tablename__ = "iean_submissions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["request_id", "participant_id", "evidence_class"],
            ["iean_evidence_requests.request_id", "iean_evidence_requests.participant_id", "iean_evidence_requests.evidence_class"],
            name="fk_iean_submissions_request_participant_evidence_class",
        ),
        UniqueConstraint(
            "request_id",
            "content_hash",
            name="uq_iean_submission_request_content_hash",
        ),
        Index("ix_iean_submissions_request_status", "request_id", "status"),
        Index("ix_iean_submissions_participant", "participant_id", "status"),
        Index("ix_iean_submissions_hash", "content_hash"),
        Index("ix_iean_submissions_canonical_id", "canonical_evidence_id"),
    )

    id = Column(BigInteger, primary_key=True, index=True)
    submission_id = Column(String(64), nullable=False, unique=True, index=True)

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

    evidence_class = Column(String(48), nullable=False, index=True)
    status = Column(String(64), nullable=False, default="STARTED", index=True)
    assurance_state = Column(String(32), nullable=False, default="NOT_ASSESSED", index=True)

    raw_payload_json = Column(JSONB, nullable=False)
    attestation_payload_json = Column(JSONB, nullable=True)
    assurance_report_json = Column(JSONB, nullable=True)
    artifact_metadata_json = Column(JSONB, nullable=True)

    content_hash = Column(String(64), nullable=True, index=True)
    canonical_evidence_id = Column(String(128), nullable=True, index=True)
    canonicalization_state = Column(
        String(64),
        nullable=False,
        default="PENDING",
        index=True,
    )

    submitted_at = Column(DateTime(timezone=True), nullable=True)
    withdrawn_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )
    revision = Column(Integer, nullable=False, default=1)

    request = relationship("IEANEvidenceRequest", foreign_keys=[request_id])
    participant = relationship("ExternalParticipant", foreign_keys=[participant_id])
