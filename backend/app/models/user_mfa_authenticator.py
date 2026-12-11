from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, BigInteger

from app.core.db import Base


class UserMFAAuthenticator(Base):
    __tablename__ = "user_mfa_authenticators"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    secret_ciphertext = Column(String(1024), nullable=False)
    key_version = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    enabled_at = Column(DateTime(timezone=True), nullable=True)
    last_used_step = Column(BigInteger, nullable=False, default=0)
