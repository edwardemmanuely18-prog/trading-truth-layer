from datetime import datetime, time, timezone
from sqlalchemy import Boolean, Column, Date, DateTime, Integer, String, Text, Time, UniqueConstraint, Index
from sqlalchemy.types import JSON
from sqlalchemy.dialects.postgresql import JSONB
from app.core.db import Base

JSON_DOCUMENT = JSON().with_variant(JSONB, "postgresql")


def utcnow():
    return datetime.now(timezone.utc)


class MarketEnvironmentStateScopeProfile(Base):
    """Registered canonical claim scope for recurring contemporaneous state materialization."""
    __tablename__ = "market_environment_state_scope_profiles"
    __table_args__ = (
        UniqueConstraint("scope_code", name="uq_me_state_scope_profile_code"),
        Index("ix_me_state_scope_profile_enabled_due", "enabled", "cadence_code", "scheduled_time_utc", "last_materialized_date"),
    )

    id = Column(String(36), primary_key=True)
    scope_code = Column(String(64), nullable=False)
    scope_definition = Column(JSON_DOCUMENT, nullable=False, default=dict)
    dimension_codes = Column(JSON_DOCUMENT, nullable=False, default=list)
    enabled = Column(Boolean, nullable=False, default=True)
    cadence_code = Column(String(16), nullable=False, default="DAILY")
    scheduled_time_utc = Column(Time, nullable=False, default=lambda: time(23, 30))
    last_materialized_date = Column(Date, nullable=True)
    last_materialized_at = Column(DateTime(timezone=True), nullable=True)
    last_snapshot_id = Column(String(36), nullable=True)
    last_status = Column(String(32), nullable=False, default="NOT_RUN")
    last_error = Column(Text, nullable=True)
    created_by_user_id = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
