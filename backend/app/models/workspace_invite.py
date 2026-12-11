"""Canonical internal workspace invitation record.

The plaintext ``token`` field remains mapped solely for legacy schema
compatibility and is constrained to NULL in the production database. Current
invitation flows use ``token_hash`` and never persist or return raw tokens from
this model.
"""
from datetime import datetime, timedelta

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
    text,
)

from app.core.db import Base


class WorkspaceInvite(Base):
    __tablename__ = "workspace_invites"
    __table_args__ = (
        CheckConstraint("token IS NULL", name="ck_workspace_invites_no_plaintext_token"),
        CheckConstraint(
            "configuration_version >= 1",
            name="ck_workspace_invites_v2_configuration_version",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=False, index=True)
    email = Column(String, nullable=False, index=True)

    # Legacy invitation role. V2 access is stored in separate assignment,
    # profile-version, domain-grant and elevated-grant records.
    role = Column(String, nullable=False, default="member", index=True)

    # Retained only because the existing schema/function references it.
    # Production constraint ck_workspace_invites_no_plaintext_token requires NULL.
    token = Column(String, unique=True, nullable=True, index=True)
    token_hash = Column(String(64), unique=True, nullable=True, index=True)

    status = Column(String, nullable=False, default="pending", index=True)
    invited_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    accepted_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)

    # Proposed identity details are not active workspace identity until
    # acceptance and authentication checks succeed.
    full_name = Column(String(160), nullable=True)
    organizational_designation = Column(String(160), nullable=True)
    department = Column(String(120), nullable=True)
    membership_description = Column(Text, nullable=True)
    configuration_version = Column(Integer, nullable=False, default=1, server_default=text("1"))

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    expires_at = Column(
        DateTime,
        default=lambda: datetime.utcnow() + timedelta(days=7),
        nullable=False,
    )
    accepted_at = Column(DateTime, nullable=True)
    sent_at = Column(DateTime, nullable=True)
    revoked_at = Column(DateTime, nullable=True)
    revoked_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    revocation_reason = Column(Text, nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
