from __future__ import annotations

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Column, DateTime, ForeignKeyConstraint,
    Index, Integer, LargeBinary, SmallInteger, String, text,
)
from sqlalchemy.sql import func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.types import JSON

from app.core.db import Base

_JSON_DOCUMENT = JSON().with_variant(JSONB, "postgresql")


class UCSClaimTIMaterializedStateProjection(Base):
    """Append-only compressed read model for the materialized TI claim itself."""

    __tablename__ = "ucs_ti_materialized_state_projections"

    workspace_id = Column(Integer, primary_key=True)
    claim_id = Column(BigInteger, primary_key=True)
    version_number = Column(Integer, primary_key=True)
    composite_snapshot_id = Column(String(255), primary_key=True)
    projection_schema_version = Column(SmallInteger, primary_key=True, default=1)

    snapshot_revision_id = Column(String(36), nullable=True)
    source_kind = Column(String(24), nullable=False)
    source_claim_hash = Column(String(128), nullable=True)
    source_hash_verified = Column(Boolean, nullable=False, default=False)

    projection_status = Column(String(16), nullable=False, default="PARTIAL")
    missing_fields = Column(_JSON_DOCUMENT, nullable=False, default=list)
    payload_zlib = Column(LargeBinary, nullable=False)
    payload_sha256 = Column(String(64), nullable=False)
    payload_uncompressed_bytes = Column(Integer, nullable=False)
    payload_compressed_bytes = Column(Integer, nullable=False)

    source_generated_at = Column(DateTime(timezone=True), nullable=True)
    projected_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        ForeignKeyConstraint(
            ["snapshot_revision_id", "workspace_id", "claim_id", "version_number"],
            [
                "ucs_claim_snapshot_revisions.snapshot_revision_id",
                "ucs_claim_snapshot_revisions.workspace_id",
                "ucs_claim_snapshot_revisions.claim_id",
                "ucs_claim_snapshot_revisions.version_number",
            ],
            ondelete="RESTRICT",
            name="fk_ucs_ti_materialized_state_revision_scope",
        ),
        Index(
            "uq_ucs_ti_materialized_state_revision_version",
            "workspace_id", "snapshot_revision_id", "projection_schema_version",
            unique=True,
            postgresql_where=text("snapshot_revision_id IS NOT NULL"),
            sqlite_where=text("snapshot_revision_id IS NOT NULL"),
        ),
        Index(
            "ix_ucs_ti_materialized_state_lookup",
            "workspace_id", "claim_id", "version_number", "projection_schema_version",
        ),
        CheckConstraint("workspace_id > 0", name="ck_ucs_ti_materialized_state_workspace_positive"),
        CheckConstraint("claim_id > 0", name="ck_ucs_ti_materialized_state_claim_positive"),
        CheckConstraint("version_number > 0", name="ck_ucs_ti_materialized_state_version_positive"),
        CheckConstraint("projection_schema_version > 0", name="ck_ucs_ti_materialized_state_schema_positive"),
        CheckConstraint(
            "source_kind IN ('IMMUTABLE_REVISION', 'LEGACY_SNAPSHOT')",
            name="ck_ucs_ti_materialized_state_source_kind",
        ),
        CheckConstraint(
            "(source_kind = 'IMMUTABLE_REVISION' AND snapshot_revision_id IS NOT NULL "
            "AND source_claim_hash ~ '^[0-9a-fA-F]{64}$' AND source_hash_verified = TRUE) "
            "OR (source_kind = 'LEGACY_SNAPSHOT' AND snapshot_revision_id IS NULL "
            "AND source_claim_hash IS NULL AND source_hash_verified = FALSE)",
            name="ck_ucs_ti_materialized_state_provenance",
        ).ddl_if(dialect="postgresql"),
        CheckConstraint(
            "projection_status IN ('COMPLETE', 'PARTIAL')",
            name="ck_ucs_ti_materialized_state_status",
        ),
        CheckConstraint("length(payload_sha256) = 64", name="ck_ucs_ti_materialized_state_payload_hash_length"),
        CheckConstraint("payload_uncompressed_bytes > 0", name="ck_ucs_ti_materialized_state_uncompressed_positive"),
        CheckConstraint("payload_compressed_bytes > 0", name="ck_ucs_ti_materialized_state_compressed_positive"),
    )
