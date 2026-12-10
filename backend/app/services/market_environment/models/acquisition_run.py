from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, BigInteger, Numeric, String, Text, UniqueConstraint, text
from sqlalchemy.types import JSON
from sqlalchemy.dialects.postgresql import JSONB
from app.core.db import Base

JSON_DOCUMENT = JSON().with_variant(JSONB, "postgresql")
def utcnow(): return datetime.now(timezone.utc)

class MarketEnvironmentAcquisitionRun(Base):
    __tablename__ = "market_environment_acquisition_runs"
    __table_args__ = (Index("uq_me_run_idempotency", "requested_workspace_id", "dataset_id", "idempotency_key", unique=True, postgresql_where=text("idempotency_key IS NOT NULL"), sqlite_where=text("idempotency_key IS NOT NULL")),)
    id = Column(String(36), primary_key=True)
    requested_workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="SET NULL"), nullable=True, index=True)
    requested_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    source_id = Column(String(36), ForeignKey("market_environment_sources.id", ondelete="RESTRICT"), nullable=False, index=True)
    dataset_id = Column(String(36), ForeignKey("market_environment_datasets.id", ondelete="RESTRICT"), nullable=False, index=True)
    status = Column(String(24), nullable=False, default="PENDING", index=True)
    requested_start_date = Column(Date, nullable=True)
    requested_end_date = Column(Date, nullable=True)
    requested_series_codes = Column(JSON_DOCUMENT, nullable=False, default=list)
    request_fingerprint = Column(String(64), nullable=False, index=True)
    idempotency_key = Column(String(128), nullable=True)
    attempt_count = Column(Integer, nullable=False, default=0)
    max_attempts = Column(Integer, nullable=False, default=5)
    records_received = Column(Integer, nullable=False, default=0)
    records_inserted = Column(Integer, nullable=False, default=0)
    records_revised = Column(Integer, nullable=False, default=0)
    records_unchanged = Column(Integer, nullable=False, default=0)
    pagination_state = Column(JSON_DOCUMENT, nullable=False, default=dict)
    run_metadata = Column(JSON_DOCUMENT, nullable=False, default=dict)
    worker_id = Column(String(128), nullable=True)
    lease_expires_at = Column(DateTime(timezone=True), nullable=True, index=True)
    next_attempt_at = Column(DateTime(timezone=True), nullable=True, index=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    error_code = Column(String(64), nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)
