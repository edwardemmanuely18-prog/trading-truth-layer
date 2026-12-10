from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, BigInteger, Numeric, String, Text, UniqueConstraint
from sqlalchemy.types import JSON
from sqlalchemy.dialects.postgresql import JSONB
from app.core.db import Base

JSON_DOCUMENT = JSON().with_variant(JSONB, "postgresql")
def utcnow(): return datetime.now(timezone.utc)

class MarketEnvironmentRelease(Base):
    __tablename__ = "market_environment_releases"
    __table_args__ = (UniqueConstraint("source_id", "source_release_key", name="uq_me_release_source_key"),)
    id = Column(String(36), primary_key=True)
    source_id = Column(String(36), ForeignKey("market_environment_sources.id", ondelete="RESTRICT"), nullable=False, index=True)
    dataset_id = Column(String(36), ForeignKey("market_environment_datasets.id", ondelete="SET NULL"), nullable=True, index=True)
    source_release_key = Column(String(240), nullable=False)
    release_name = Column(String(300), nullable=True)
    published_at = Column(DateTime(timezone=True), nullable=True, index=True)
    reference_period_start = Column(Date, nullable=True)
    reference_period_end = Column(Date, nullable=True)
    vintage_date = Column(Date, nullable=True, index=True)
    release_metadata = Column(JSON_DOCUMENT, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
