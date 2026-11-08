from datetime import datetime, timezone
from sqlalchemy import BigInteger, Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.types import JSON
from sqlalchemy.dialects.postgresql import JSONB

from app.core.db import Base

JSON_DOCUMENT = JSON().with_variant(JSONB, "postgresql")


def utcnow():
    return datetime.now(timezone.utc)


class MarketEnvironmentAnalyticsBatch(Base):
    __tablename__ = "market_environment_analytics_batches"
    __table_args__ = (
        UniqueConstraint("workspace_id", "idempotency_key", name="uq_me_analytics_batch_idempotency"),
        Index("ix_me_analytics_batch_workspace_created", "workspace_id", "created_at"),
        Index("ix_me_analytics_batch_method_scope", "indicator_code", "scope_code"),
    )

    id = Column(String(36), primary_key=True)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    requested_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    scope_code = Column(String(24), nullable=False)
    indicator_code = Column(String(48), nullable=False)
    methodology_version = Column(String(48), nullable=False)
    execution_engine_version = Column(String(48), nullable=False)
    start_date = Column(Date, nullable=True)
    end_date = Column(Date, nullable=True)
    target_period = Column(Date, nullable=True)
    comparison_basis = Column(String(48), nullable=False, default="REGISTERED_METHOD_DEFAULT")
    idempotency_key = Column(String(100), nullable=True)
    request_hash = Column(String(64), nullable=False)
    status = Column(String(32), nullable=False, default="RUNNING")
    selected_series_count = Column(Integer, nullable=False, default=0)
    periods_evaluated = Column(Integer, nullable=False, default=0)
    outputs_computed = Column(Integer, nullable=False, default=0)
    outputs_persisted = Column(Integer, nullable=False, default=0)
    outputs_reused = Column(Integer, nullable=False, default=0)
    outputs_skipped = Column(Integer, nullable=False, default=0)
    input_observation_count = Column(Integer, nullable=False, default=0)
    request_payload = Column(JSON_DOCUMENT, nullable=False, default=dict)
    summary = Column(JSON_DOCUMENT, nullable=False, default=dict)
    started_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class MarketEnvironmentAnalyticsResult(Base):
    __tablename__ = "market_environment_analytics_results"
    __table_args__ = (
        UniqueConstraint("batch_id", "batch_sequence", name="uq_me_analytics_result_batch_sequence"),
        Index("ix_me_analytics_result_batch", "batch_id", "batch_sequence"),
        Index("ix_me_analytics_result_series_period", "series_id", "observation_period_start"),
        Index("ix_me_analytics_result_indicator", "indicator_id"),
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    batch_id = Column(String(36), ForeignKey("market_environment_analytics_batches.id", ondelete="CASCADE"), nullable=False, index=True)
    batch_sequence = Column(Integer, nullable=False)
    series_id = Column(String(36), ForeignKey("market_environment_series.id", ondelete="RESTRICT"), nullable=False, index=True)
    indicator_id = Column(BigInteger, ForeignKey("market_environment_indicators.id", ondelete="SET NULL"), nullable=True)
    observation_period_start = Column(Date, nullable=True)
    comparison_period_start = Column(Date, nullable=True)
    indicator_value = Column(Numeric(30, 12), nullable=True)
    unit = Column(String(64), nullable=True)
    result_status = Column(String(40), nullable=False)
    reason_code = Column(String(80), nullable=True)
    explanation = Column(Text, nullable=True)
    direction = Column(String(24), nullable=False, default="NOT_ASSESSED")
    change_sign = Column(String(24), nullable=False, default="NOT_APPLICABLE")
    input_observation_ids = Column(JSON_DOCUMENT, nullable=False, default=list)
    input_snapshot = Column(JSON_DOCUMENT, nullable=False, default=list)
    methodology_metadata = Column(JSON_DOCUMENT, nullable=False, default=dict)
    persisted_new = Column(Boolean, nullable=False, default=False)
    calculated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
