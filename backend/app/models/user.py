"""Canonical global user identity for TTL.

Workspace authorization does not derive from ``User.role``. That field is
retained as a legacy/global compatibility attribute while workspace-specific
membership and V2 access assignments are governed separately.
"""
from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, Integer, String, text
from sqlalchemy.orm import deferred

from app.core.db import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, nullable=False, index=True)
    name = Column(String, nullable=False)

    # Legacy/global classification only. Never use this as a workspace grant.
    role = Column(String, default="member")

    # Legacy columns remain mapped but deferred. Current authentication
    # verifiers and one-time secrets are stored in dedicated auth tables.
    password_hash = deferred(Column(String, nullable=True))
    email_verified = Column(Boolean, default=False)
    email_verification_token = deferred(Column(String, nullable=True))
    email_verification_expires_at = deferred(Column(DateTime, nullable=True))
    password_reset_token = deferred(Column(String, nullable=True))
    password_reset_expires_at = deferred(Column(DateTime, nullable=True))

    auth_version = Column(Integer, nullable=False, default=1, server_default=text("1"))
    age_attested_at = Column(DateTime(timezone=True), nullable=True)
    age_attestation_statement_key = Column(String(100), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
