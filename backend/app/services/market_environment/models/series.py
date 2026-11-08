from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, BigInteger, Numeric, String, Text, UniqueConstraint
from sqlalchemy.types import JSON
from sqlalchemy.dialects.postgresql import JSONB
from app.core.db import Base

JSON_DOCUMENT = JSON().with_variant(JSONB, "postgresql")
def utcnow(): return datetime.now(timezone.utc)

class MarketEnvironmentSeries(Base):
    __tablename__ = "market_environment_series"
    __table_args__ = (UniqueConstraint("dataset_id", "series_code", name="uq_me_series_dataset_code"),)
    id = Column(String(36), primary_key=True)
    dataset_id = Column(String(36), ForeignKey("market_environment_datasets.id", ondelete="RESTRICT"), nullable=False, index=True)
    series_code = Column(String(128), nullable=False)
    source_series_key = Column(String(240), nullable=False, index=True)
    series_name = Column(String(300), nullable=False)
    dimension_code = Column(String(48), ForeignKey("market_environment_dimensions.dimension_code", ondelete="RESTRICT"), nullable=False, index=True)
    producer_authority = Column(String(200), nullable=True)
    native_unit = Column(String(64), nullable=True)
    currency_code = Column(String(3), nullable=True)
    frequency = Column(String(24), nullable=True)
    seasonal_adjustment = Column(String(48), nullable=True)
    directional_role = Column(String(32), nullable=False, default="NOT_CONFIGURED")
    expected_update_minutes = Column(Integer, nullable=True)
    enabled = Column(Boolean, nullable=False, default=True)
    series_metadata = Column(JSON_DOCUMENT, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
