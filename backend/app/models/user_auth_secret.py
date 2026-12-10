from sqlalchemy import Column, ForeignKey, Integer, String
from app.core.db import Base


class UserAuthSecret(Base):
    """Password verifier, readable only after the user identity is verified."""

    __tablename__ = "user_auth_secrets"

    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    password_hash = Column(String, nullable=True)
