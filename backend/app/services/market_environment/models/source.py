from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, BigInteger, Numeric, String, Text, UniqueConstraint
from sqlalchemy.types import JSON
from sqlalchemy.dialects.postgresql import JSONB
from app.core.db import Base

JSON_DOCUMENT = JSON().with_variant(JSONB, "postgresql")
def utcnow(): return datetime.now(timezone.utc)

class MarketEnvironmentSource(Base):
    __tablename__ = "market_environment_sources"
    id = Column(String(36), primary_key=True)
    source_code = Column(String(32), nullable=False, unique=True, index=True)
    source_name = Column(String(200), nullable=False)
    authority_class = Column(String(48), nullable=False)
    producer_authority = Column(String(200), nullable=True)
    base_url = Column(Text, nullable=False)
    documentation_url = Column(Text, nullable=False)
    authentication_type = Column(String(32), nullable=False, default="NONE")
    licensing_class = Column(String(32), nullable=False, default="PUBLIC")
    terms_url = Column(Text, nullable=True)
    enabled = Column(Boolean, nullable=False, default=True)
    source_metadata = Column(JSON_DOCUMENT, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
