from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, Integer, String, Text, UniqueConstraint

from app.core.db import Base


class AuthorizationV2Grant(Base):
    """Persistent state for time-bounded V2 authorization grants."""

    __tablename__ = "authorization_v2_grants"

    __table_args__ = (
        UniqueConstraint(
            "grant_id",
            name="uq_authorization_v2_grant_id",
        ),
    )

    id = Column(BigInteger, primary_key=True, index=True)

    grant_id = Column(String(128), nullable=False, index=True)

    workspace_id = Column(BigInteger, nullable=False, index=True)

    principal_kind = Column(String(64), nullable=False, index=True)
    principal_id = Column(String(128), nullable=False, index=True)

    capability = Column(String(128), nullable=False, index=True)

    resource_kind = Column(String(64), nullable=False, index=True)
    resource_id = Column(String(128), nullable=False, index=True)

    scope_kind = Column(String(64), nullable=False, index=True)

    claim_id = Column(BigInteger, nullable=True, index=True)
    claim_version = Column(Integer, nullable=True)
    evidence_class = Column(String(128), nullable=True, index=True)
    request_id = Column(String(128), nullable=True, index=True)
    submission_id = Column(String(128), nullable=True, index=True)
    scope_resource_kind = Column(String(48), nullable=True, index=True)
    scope_resource_id = Column(String(128), nullable=True, index=True)

    issued_at = Column(DateTime(timezone=True), nullable=False)
    effective_at = Column(DateTime(timezone=True), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=True, index=True)

    status = Column(String(32), nullable=False, default="active", index=True)

    issued_by_kind = Column(String(64), nullable=True)
    issued_by_id = Column(String(128), nullable=True)

    reason = Column(Text, nullable=True)
    metadata_json = Column(Text, nullable=True)

    revoked_at = Column(DateTime(timezone=True), nullable=True)
    revoked_by_kind = Column(String(64), nullable=True)
    revoked_by_id = Column(String(128), nullable=True)
    revocation_reason = Column(Text, nullable=True)

    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
    )
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )
