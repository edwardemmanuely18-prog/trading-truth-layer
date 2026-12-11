from datetime import datetime

from sqlalchemy import Column, DateTime, Integer, String

from app.core.db import Base


class UserAuthThrottle(Base):
    __tablename__ = "user_auth_throttles"

    key_hash = Column(String(64), primary_key=True)
    failure_count = Column(Integer, nullable=False, default=0)
    window_started_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    blocked_until = Column(DateTime(timezone=True), nullable=True, index=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
