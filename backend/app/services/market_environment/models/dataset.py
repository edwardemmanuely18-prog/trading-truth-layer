from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, BigInteger, Numeric, String, Text, UniqueConstraint
from sqlalchemy.types import JSON
from sqlalchemy.dialects.postgresql import JSONB
from app.core.db import Base

JSON_DOCUMENT = JSON().with_variant(JSONB, "postgresql")
def utcnow(): return datetime.now(timezone.utc)

class MarketEnvironmentDataset(Base):
    __tablename__ = "market_environment_datasets"
    __table_args__ = (UniqueConstraint("source_id", "dataset_code", name="uq_me_dataset_source_code"),)
    id = Column(String(36), primary_key=True)
    source_id = Column(String(36), ForeignKey("market_environment_sources.id", ondelete="RESTRICT"), nullable=False, index=True)
    dataset_code = Column(String(96), nullable=False, unique=True, index=True)
    dataset_name = Column(String(240), nullable=False)
    description = Column(Text, nullable=True)
    default_frequency = Column(String(24), nullable=True)
    native_timezone = Column(String(64), nullable=False, default="UTC")
    revision_policy = Column(String(32), nullable=False, default="SOURCE_DEFINED")
    enabled = Column(Boolean, nullable=False, default=True)
    schedule_interval_minutes = Column(Integer, nullable=True)
    next_scheduled_at = Column(DateTime(timezone=True), nullable=True)
    dataset_configuration = Column(JSON_DOCUMENT, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
