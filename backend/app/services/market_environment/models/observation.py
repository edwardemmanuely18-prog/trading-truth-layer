from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, BigInteger, Numeric, String, UniqueConstraint, text
from sqlalchemy.types import JSON
from sqlalchemy.dialects.postgresql import JSONB
from app.core.db import Base

JSON_DOCUMENT = JSON().with_variant(JSONB, "postgresql")
def utcnow(): return datetime.now(timezone.utc)

class MarketEnvironmentObservation(Base):
    __tablename__ = "market_environment_observations"
    __table_args__ = (
        UniqueConstraint("canonical_observation_key", "source_value_hash", name="uq_me_observation_revision_hash"),
        Index("ix_me_obs_series_period", "series_id", "observation_period_start"),
        Index("ix_me_obs_series_vintage", "series_id", "vintage_date"),
        Index("uq_me_observation_current_key", "canonical_observation_key", unique=True, postgresql_where=text("is_current = true"), sqlite_where=text("is_current = 1")),
    )
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    series_id = Column(String(36), ForeignKey("market_environment_series.id", ondelete="RESTRICT"), nullable=False, index=True)
    release_id = Column(String(36), ForeignKey("market_environment_releases.id", ondelete="SET NULL"), nullable=True, index=True)
    acquisition_run_id = Column(String(36), ForeignKey("market_environment_acquisition_runs.id", ondelete="SET NULL"), nullable=True, index=True)
    observation_period_start = Column(Date, nullable=False)
    observation_period_end = Column(Date, nullable=True)
    observed_at = Column(DateTime(timezone=True), nullable=True)
    released_at = Column(DateTime(timezone=True), nullable=True)
    vintage_date = Column(Date, nullable=True)
    temporal_availability_basis = Column(String(32), nullable=False, default="UNKNOWN")
    revision_number = Column(Integer, nullable=False, default=1)
    raw_value = Column(Numeric(30, 12), nullable=True)
    normalized_value = Column(Numeric(30, 12), nullable=True)
    unit = Column(String(64), nullable=True)
    source_value_text = Column(String(160), nullable=True)
    source_value_hash = Column(String(64), nullable=False)
    canonical_observation_key = Column(String(64), nullable=False, index=True)
    is_current = Column(Boolean, nullable=False, default=True, index=True)
    raw_payload = Column(JSON_DOCUMENT, nullable=False, default=dict)
    ingested_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
