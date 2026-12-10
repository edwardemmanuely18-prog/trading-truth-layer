from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, BigInteger, Numeric, String, Text, UniqueConstraint
from sqlalchemy.types import JSON
from sqlalchemy.dialects.postgresql import JSONB
from app.core.db import Base

JSON_DOCUMENT = JSON().with_variant(JSONB, "postgresql")
def utcnow(): return datetime.now(timezone.utc)

class MarketEnvironmentState(Base):
    __tablename__ = "market_environment_states"
    __table_args__ = (
        UniqueConstraint("snapshot_id", "dimension_code", name="uq_me_state_snapshot_dimension"),
        Index("ix_me_state_scope_asof_generated", "scope_code", "as_of_date", "generated_at", "dimension_code", "snapshot_id"),
    )
    id = Column(String(36), primary_key=True)
    snapshot_id = Column(String(36), nullable=False, index=True)
    scope_code = Column(String(64), nullable=False, index=True)
    as_of_date = Column(Date, nullable=False, index=True)
    dimension_code = Column(String(48), ForeignKey("market_environment_dimensions.dimension_code", ondelete="RESTRICT"), nullable=False, index=True)
    state_label = Column(String(32), nullable=False)
    directional_state = Column(String(24), nullable=False, default="NOT_ASSESSED")
    confidence_band = Column(String(24), nullable=False, default="NOT_ESTABLISHED")
    series_observed = Column(Integer, nullable=False, default=0)
    series_expected = Column(Integer, nullable=False, default=0)
    freshness_status = Column(String(24), nullable=False)
    coherence_status = Column(String(24), nullable=False, default="NOT_ASSESSED")
    methodology_version = Column(String(48), nullable=False)
    lineage = Column(JSON_DOCUMENT, nullable=False, default=dict)
    state_payload = Column(JSON_DOCUMENT, nullable=False, default=dict)
    generated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
