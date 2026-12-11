from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import relationship

from app.core.db import Base


class ExternalParticipant(Base):
    """Governed external actor registered for scoped IEAN participation."""

    __tablename__ = "external_participants"
    __table_args__ = (
        UniqueConstraint("participant_id", "workspace_id", name="uq_external_participants_participant_workspace"),
        Index("ix_external_participants_workspace_status", "workspace_id", "status"),
        Index("ix_external_participants_workspace_email", "workspace_id", "email"),
        Index("ix_external_participants_assurance", "workspace_id", "identity_assurance_level"),
    )

    id = Column(BigInteger, primary_key=True, index=True)
    participant_id = Column(String(64), nullable=False, unique=True, index=True)

    workspace_id = Column(
        Integer,
        ForeignKey("workspaces.id"),
        nullable=False,
        index=True,
    )
    created_by_user_id = Column(
        Integer,
        ForeignKey("users.id"),
        nullable=False,
        index=True,
    )

    participant_type = Column(String(40), nullable=False, index=True)
    display_name = Column(String(255), nullable=False)
    organization_name = Column(String(255), nullable=True)
    email = Column(String(320), nullable=True)

    identity_assurance_level = Column(
        String(40),
        nullable=False,
        default="UNVERIFIED",
        index=True,
    )
    status = Column(
        String(32),
        nullable=False,
        default="ACTIVE",
        index=True,
    )

    notes = Column(Text, nullable=True)

    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )
    disabled_at = Column(DateTime(timezone=True), nullable=True)

    workspace = relationship("Workspace")
    created_by = relationship("User", foreign_keys=[created_by_user_id])
