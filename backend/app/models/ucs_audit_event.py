from __future__ import annotations

from datetime import datetime

from sqlalchemy import Column, DateTime, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from app.core.db import Base


class UCSAuditEvent(Base):
    """Immutable V2 audit/event ledger for UCS claim operations."""

    __tablename__ = "ucs_audit_events"

    id = Column(Integer, primary_key=True, index=True)

    event_category = Column(String(64), nullable=False, index=True)
    event_type = Column(String(128), nullable=False, index=True)

    workspace_id = Column(Integer, nullable=False, index=True)
    claim_id = Column(Integer, nullable=True, index=True)
    version_number = Column(Integer, nullable=True, index=True)
    root_claim_id = Column(Integer, nullable=True, index=True)
    parent_claim_id = Column(Integer, nullable=True, index=True)

    entity_type = Column(String(128), nullable=True, index=True)
    entity_id = Column(String(256), nullable=True, index=True)

    actor_id = Column(String(128), nullable=True, index=True)
    actor_type = Column(String(64), nullable=True)

    old_state = Column(String(128), nullable=True)
    new_state = Column(String(128), nullable=True)
    old_visibility = Column(String(64), nullable=True)
    new_visibility = Column(String(64), nullable=True)

    claim_hash = Column(String(255), nullable=True)
    previous_claim_hash = Column(String(255), nullable=True)

    reason = Column(Text, nullable=True)
    summary = Column(Text, nullable=True)

    correlation_id = Column(String(128), nullable=True, index=True)
    causation_id = Column(String(128), nullable=True, index=True)

    source_system = Column(String(128), nullable=True)
    source_event_id = Column(String(256), nullable=True, index=True)

    metadata_json = Column(JSONB, nullable=True)

    occurred_at = Column(DateTime(timezone=True), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)

    __table_args__ = (
        Index(
            "ix_ucs_audit_workspace_occurred",
            "workspace_id",
            "occurred_at",
        ),
        Index(
            "ix_ucs_audit_claim_version_occurred",
            "workspace_id",
            "claim_id",
            "version_number",
            "occurred_at",
        ),
        Index(
            "ix_ucs_audit_category_occurred",
            "workspace_id",
            "event_category",
            "occurred_at",
        ),
    )
