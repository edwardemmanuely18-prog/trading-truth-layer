from datetime import datetime, timezone

from sqlalchemy import BigInteger, Boolean, Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB

from app.core.db import Base


def utc_now():
    return datetime.now(timezone.utc)


class UserWebAuthnCredential(Base):
    __tablename__ = "user_webauthn_credentials"

    id = Column(BigInteger, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    credential_id = Column(String(1024), nullable=False, unique=True)
    credential_public_key = Column(Text, nullable=False)
    sign_count = Column(BigInteger, nullable=False, default=0)
    transports = Column(JSONB, nullable=False, default=list)
    device_type = Column(String(32), nullable=True)
    backed_up = Column(Boolean, nullable=False, default=False)
    display_name = Column(String(120), nullable=False, default="My passkey")
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
    last_used_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
