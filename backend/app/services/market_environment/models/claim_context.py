from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, BigInteger, Numeric, String, Text, UniqueConstraint
from sqlalchemy.types import JSON
from sqlalchemy.dialects.postgresql import JSONB
from app.core.db import Base

JSON_DOCUMENT = JSON().with_variant(JSONB, "postgresql")
def utcnow(): return datetime.now(timezone.utc)

class MarketEnvironmentClaimContextSnapshot(Base):
    __tablename__ = "market_environment_claim_context_snapshots"
    __table_args__ = (UniqueConstraint("workspace_id", "claim_id", "version_number", "snapshot_version", name="uq_me_claim_context_version"),)
    id = Column(String(36), primary_key=True)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    claim_id = Column(BigInteger, ForeignKey("ucs_claims.id", ondelete="CASCADE"), nullable=False, index=True)
    version_number = Column(Integer, nullable=False)
    snapshot_version = Column(Integer, nullable=False, default=1)
    scope_period_start = Column(Date, nullable=True)
    scope_period_end = Column(Date, nullable=True)
    market_scope_code = Column(String(64), nullable=False, default="GLOBAL")
    context_status = Column(String(64), nullable=False)
    relevance_basis = Column(JSON_DOCUMENT, nullable=False, default=dict)
    dimension_codes = Column(JSON_DOCUMENT, nullable=False, default=list)
    observation_references = Column(JSON_DOCUMENT, nullable=False, default=list)
    environment_state_references = Column(JSON_DOCUMENT, nullable=False, default=list)
    context_payload = Column(JSON_DOCUMENT, nullable=False, default=dict)
    snapshot_hash = Column(String(64), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
