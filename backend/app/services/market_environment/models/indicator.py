from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, BigInteger, Numeric, String, Text, UniqueConstraint
from sqlalchemy.types import JSON
from sqlalchemy.dialects.postgresql import JSONB
from app.core.db import Base

JSON_DOCUMENT = JSON().with_variant(JSONB, "postgresql")
def utcnow(): return datetime.now(timezone.utc)

class MarketEnvironmentIndicator(Base):
    __tablename__ = "market_environment_indicators"
    __table_args__ = (UniqueConstraint("series_id", "indicator_code", "methodology_version", "observation_period_start", "input_fingerprint", name="uq_me_indicator_input"),)
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    series_id = Column(String(36), ForeignKey("market_environment_series.id", ondelete="RESTRICT"), nullable=False, index=True)
    dimension_code = Column(String(48), ForeignKey("market_environment_dimensions.dimension_code", ondelete="RESTRICT"), nullable=False, index=True)
    indicator_code = Column(String(48), nullable=False)
    methodology_version = Column(String(48), nullable=False)
    observation_period_start = Column(Date, nullable=False, index=True)
    vintage_date = Column(Date, nullable=True)
    indicator_value = Column(Numeric(30, 12), nullable=True)
    unit = Column(String(64), nullable=True)
    direction = Column(String(24), nullable=False, default="NOT_ASSESSED")
    result_status = Column(String(24), nullable=False)
    input_observation_ids = Column(JSON_DOCUMENT, nullable=False, default=list)
    input_fingerprint = Column(String(64), nullable=False)
    methodology_metadata = Column(JSON_DOCUMENT, nullable=False, default=dict)
    calculated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
