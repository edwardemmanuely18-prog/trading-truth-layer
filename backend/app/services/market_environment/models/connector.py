from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, BigInteger, Numeric, String, Text, UniqueConstraint
from sqlalchemy.types import JSON
from sqlalchemy.dialects.postgresql import JSONB
from app.core.db import Base

JSON_DOCUMENT = JSON().with_variant(JSONB, "postgresql")
def utcnow(): return datetime.now(timezone.utc)

class MarketEnvironmentConnector(Base):
    __tablename__ = "market_environment_connectors"
    __table_args__ = (UniqueConstraint("source_id", "connector_code", name="uq_me_connector_source_code"),)
    id = Column(String(36), primary_key=True)
    source_id = Column(String(36), ForeignKey("market_environment_sources.id", ondelete="RESTRICT"), nullable=False, index=True)
    connector_code = Column(String(64), nullable=False)
    connector_version = Column(String(32), nullable=False)
    enabled = Column(Boolean, nullable=False, default=True)
    credential_env_names = Column(JSON_DOCUMENT, nullable=False, default=list)
    configuration = Column(JSON_DOCUMENT, nullable=False, default=dict)
    licensing_status = Column(String(32), nullable=False, default="PUBLIC")
    last_success_at = Column(DateTime(timezone=True), nullable=True)
    last_failure_at = Column(DateTime(timezone=True), nullable=True)
    last_error_code = Column(String(64), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
