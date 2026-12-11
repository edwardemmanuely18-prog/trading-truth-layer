from sqlalchemy import Column, DateTime, ForeignKey, Integer, String
from app.core.db import Base


class UserPasswordResetToken(Base):
    """One-time password-reset token kept separate from password verifiers."""

    __tablename__ = "user_password_reset_tokens"

    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    token_hash = Column(String(64), nullable=True, unique=True, index=True)
    expires_at = Column(DateTime, nullable=True)
    requested_at = Column(DateTime, nullable=True)
    delivery_status = Column(String(24), nullable=True)
    provider_message_id = Column(String(128), nullable=True)
    delivery_error_type = Column(String(80), nullable=True)
