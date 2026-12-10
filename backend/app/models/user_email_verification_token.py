from sqlalchemy import Column, DateTime, ForeignKey, Integer, String
from app.core.db import Base


class UserEmailVerificationToken(Base):
    """One-time email-verification token kept separate from password verifiers."""

    __tablename__ = "user_email_verification_tokens"

    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    token_hash = Column(String(64), nullable=True, unique=True, index=True)
    expires_at = Column(DateTime, nullable=True)
