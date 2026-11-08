from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, BigInteger, Numeric, String, Text, UniqueConstraint
from sqlalchemy.types import JSON
from sqlalchemy.dialects.postgresql import JSONB
from app.core.db import Base

JSON_DOCUMENT = JSON().with_variant(JSONB, "postgresql")
def utcnow(): return datetime.now(timezone.utc)

class MarketEnvironmentDimension(Base):
    __tablename__ = "market_environment_dimensions"
    dimension_code = Column(String(48), primary_key=True)
    display_name = Column(String(160), nullable=False)
    description = Column(Text, nullable=False)
    core_dimension = Column(Boolean, nullable=False, default=True)
    methodology_status = Column(String(32), nullable=False, default="FOUNDATION")
    dimension_metadata = Column(JSON_DOCUMENT, nullable=False, default=dict)
    display_order = Column(Integer, nullable=False)
    enabled = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
