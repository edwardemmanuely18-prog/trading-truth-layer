from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.types import JSON
from sqlalchemy.types import LargeBinary

from app.core.db import Base

_JSON_DOCUMENT = JSON().with_variant(JSONB, "postgresql")


class UCSWorkspaceIntelligenceProjection(Base):
    """Immutable, compressed, workspace-wide TI Overview generation."""

    __tablename__ = "ucs_ti_workspace_intelligence_projections"
    __table_args__ = (
        CheckConstraint("workspace_id > 0", name="ck_ucs_ti_workspace_projection_workspace_positive"),
        CheckConstraint("generation > 0", name="ck_ucs_ti_workspace_projection_generation_positive"),
        CheckConstraint("projection_schema_version > 0", name="ck_ucs_ti_workspace_projection_schema_positive"),
        CheckConstraint("length(payload_sha256) = 64", name="ck_ucs_ti_workspace_projection_hash_length"),
        CheckConstraint("length(market_context_sha256) = 64", name="ck_ucs_ti_workspace_projection_market_context_hash_length"),
        CheckConstraint("payload_uncompressed_bytes > 0", name="ck_ucs_ti_workspace_projection_uncompressed_positive"),
        CheckConstraint("payload_compressed_bytes > 0", name="ck_ucs_ti_workspace_projection_compressed_positive"),
        CheckConstraint("source_claim_inventory_count >= 0", name="ck_ucs_ti_workspace_projection_inventory_nonnegative"),
        CheckConstraint("source_projection_count >= 0", name="ck_ucs_ti_workspace_projection_source_count_nonnegative"),
        Index("ix_ucs_ti_workspace_projection_built_at", "workspace_id", "built_at"),
    )

    workspace_id = Column(Integer, primary_key=True)
    generation = Column(BigInteger, primary_key=True)
    projection_schema_version = Column(SmallInteger, nullable=False, default=1)
    payload_zlib = Column(LargeBinary, nullable=False)
    payload_sha256 = Column(String(64), nullable=False)
    market_context_json = Column(_JSON_DOCUMENT, nullable=False, default=dict)
    market_context_sha256 = Column(String(64), nullable=False)
    payload_uncompressed_bytes = Column(Integer, nullable=False)
    payload_compressed_bytes = Column(Integer, nullable=False)
    source_claim_inventory_count = Column(Integer, nullable=False, default=0)
    source_projection_count = Column(Integer, nullable=False, default=0)
    built_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class UCSWorkspaceIntelligenceProjectionHead(Base):
    """Mutable pointer to the last atomically published TI workspace generation."""

    __tablename__ = "ucs_ti_workspace_projection_heads"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "generation"],
            [
                "ucs_ti_workspace_intelligence_projections.workspace_id",
                "ucs_ti_workspace_intelligence_projections.generation",
            ],
            ondelete="RESTRICT",
            name="fk_ucs_ti_workspace_projection_head_generation",
        ),
        CheckConstraint("workspace_id > 0", name="ck_ucs_ti_workspace_projection_head_workspace_positive"),
        CheckConstraint("generation > 0", name="ck_ucs_ti_workspace_projection_head_generation_positive"),
        CheckConstraint("projection_schema_version > 0", name="ck_ucs_ti_workspace_projection_head_schema_positive"),
        CheckConstraint("length(payload_sha256) = 64", name="ck_ucs_ti_workspace_projection_head_hash_length"),
        CheckConstraint("source_claim_inventory_count >= 0", name="ck_ucs_ti_workspace_projection_head_inventory_nonnegative"),
        CheckConstraint("source_projection_count >= 0", name="ck_ucs_ti_workspace_projection_head_source_count_nonnegative"),
    )

    workspace_id = Column(Integer, primary_key=True)
    generation = Column(BigInteger, nullable=False)
    projection_schema_version = Column(SmallInteger, nullable=False, default=1)
    payload_sha256 = Column(String(64), nullable=False)
    source_claim_inventory_count = Column(Integer, nullable=False, default=0)
    source_projection_count = Column(Integer, nullable=False, default=0)
    built_at = Column(DateTime(timezone=True), nullable=False)
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class UCSWorkspaceIntelligenceProjectionRefreshQueue(Base):
    """Coalesced durable refresh request and worker lease for one workspace."""

    __tablename__ = "ucs_ti_workspace_projection_refresh_queue"
    __table_args__ = (
        CheckConstraint("workspace_id > 0", name="ck_ucs_ti_workspace_projection_queue_workspace_positive"),
        CheckConstraint("requested_generation > 0", name="ck_ucs_ti_workspace_projection_queue_requested_positive"),
        CheckConstraint("completed_generation >= 0", name="ck_ucs_ti_workspace_projection_queue_completed_nonnegative"),
        CheckConstraint("completed_generation <= requested_generation", name="ck_ucs_ti_workspace_projection_queue_generation_order"),
        CheckConstraint("attempt_count >= 0 AND attempt_count <= 12", name="ck_ucs_ti_workspace_projection_queue_attempts"),
        CheckConstraint("status IN ('PENDING','RUNNING','READY','FAILED')", name="ck_ucs_ti_workspace_projection_queue_status"),
        CheckConstraint(
            "(status = 'RUNNING' AND lease_token IS NOT NULL AND lease_owner IS NOT NULL AND lease_expires_at IS NOT NULL) "
            "OR (status <> 'RUNNING' AND lease_token IS NULL AND lease_owner IS NULL AND lease_expires_at IS NULL)",
            name="ck_ucs_ti_workspace_projection_queue_lease_state",
        ),
        Index("ix_ucs_ti_workspace_projection_queue_next", "status", "next_attempt_at", "lease_expires_at"),
    )

    workspace_id = Column(Integer, primary_key=True)
    requested_generation = Column(BigInteger, nullable=False, default=1)
    completed_generation = Column(BigInteger, nullable=False, default=0)
    status = Column(String(16), nullable=False, default="PENDING")
    attempt_count = Column(Integer, nullable=False, default=0)
    lease_token = Column(UUID(as_uuid=False), nullable=True)
    lease_owner = Column(String(128), nullable=True)
    lease_expires_at = Column(DateTime(timezone=True), nullable=True)
    last_error_code = Column(String(96), nullable=True)
    requested_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    next_attempt_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
