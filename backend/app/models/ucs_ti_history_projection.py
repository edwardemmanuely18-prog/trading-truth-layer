from __future__ import annotations

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Column, DateTime, ForeignKeyConstraint, LargeBinary,
    Index, Integer, SmallInteger, String, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func
from sqlalchemy.types import JSON

from app.core.db import Base

# Match the immutable revision ORM model: SQLite unit fixtures use JSON while
# PostgreSQL stores the same documents as native JSONB.
_JSON_DOCUMENT = JSON().with_variant(JSONB, "postgresql")


def _postgresql_only_check(expression: str, name: str) -> CheckConstraint:
    """Keep PostgreSQL JSONB/regex predicates out of SQLite test DDL."""
    return CheckConstraint(expression, name=name).ddl_if(dialect="postgresql")


class UCSClaimTIHistoryProjection(Base):
    """Append-only tenant-scoped TI workspace-history read model."""

    __tablename__ = "ucs_ti_history_projections"

    workspace_id = Column(Integer, primary_key=True)
    claim_id = Column(BigInteger, primary_key=True)
    version_number = Column(Integer, primary_key=True)
    composite_snapshot_id = Column(String(255), primary_key=True)
    projection_schema_version = Column(SmallInteger, primary_key=True, default=2)

    snapshot_revision_id = Column(String(36), nullable=True)
    source_kind = Column(String(24), nullable=False)
    source_claim_hash = Column(String(128), nullable=True)
    source_hash_verified = Column(Boolean, nullable=False, default=False)
    source_projection_version = Column(SmallInteger, nullable=True)

    analytics_available = Column(Boolean, nullable=False, default=False)
    analytics_json = Column(_JSON_DOCUMENT, nullable=False, default=dict)
    performance_json = Column(_JSON_DOCUMENT, nullable=False, default=dict)
    verification_json = Column(_JSON_DOCUMENT, nullable=False, default=dict)
    claim_intelligence_json = Column(_JSON_DOCUMENT, nullable=False, default=dict)
    coverage_json = Column(_JSON_DOCUMENT, nullable=False, default=dict)
    projection_status = Column(String(16), nullable=False, default="PARTIAL")
    missing_fields = Column(_JSON_DOCUMENT, nullable=False, default=list)
    # v2 compressed transport envelope; v1 historical rows remain NULL.
    payload_zlib = Column(LargeBinary, nullable=True)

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
            ], ondelete="RESTRICT", name="fk_ucs_ti_history_projection_revision_scope",
        ),
        Index(
            "uq_ucs_ti_history_projection_revision_version",
            "workspace_id", "snapshot_revision_id", "projection_schema_version",
            unique=True,
            postgresql_where=text("snapshot_revision_id IS NOT NULL"),
            sqlite_where=text("snapshot_revision_id IS NOT NULL"),
        ),
        Index(
            "ix_ucs_ti_history_projection_claim_lookup",
            "workspace_id", "claim_id", "version_number", "projection_schema_version",
        ),
        CheckConstraint("workspace_id > 0", name="ck_ucs_ti_history_projection_workspace_positive"),
        CheckConstraint("claim_id > 0", name="ck_ucs_ti_history_projection_claim_positive"),
        CheckConstraint("version_number > 0", name="ck_ucs_ti_history_projection_version_positive"),
        CheckConstraint("projection_schema_version > 0", name="ck_ucs_ti_history_projection_schema_positive"),
        CheckConstraint("source_kind IN ('IMMUTABLE_REVISION', 'LEGACY_SNAPSHOT')", name="ck_ucs_ti_history_projection_source_kind"),
        _postgresql_only_check(
            "(source_kind = 'IMMUTABLE_REVISION' AND snapshot_revision_id IS NOT NULL "
            "AND source_claim_hash ~ '^[0-9a-fA-F]{64}$' AND source_hash_verified = TRUE) "
            "OR (source_kind = 'LEGACY_SNAPSHOT' AND snapshot_revision_id IS NULL "
            "AND source_claim_hash IS NULL AND source_hash_verified = FALSE)",
            "ck_ucs_ti_history_projection_provenance",
        ),
        _postgresql_only_check("jsonb_typeof(analytics_json) = 'object'", "ck_ucs_ti_history_projection_analytics_object"),
        _postgresql_only_check("jsonb_typeof(performance_json) = 'object'", "ck_ucs_ti_history_projection_performance_object"),
        _postgresql_only_check("jsonb_typeof(verification_json) = 'object'", "ck_ucs_ti_history_projection_verification_object"),
        _postgresql_only_check("jsonb_typeof(claim_intelligence_json) = 'object'", "ck_ucs_ti_history_projection_claim_intelligence_object"),
        _postgresql_only_check("jsonb_typeof(coverage_json) = 'object'", "ck_ucs_ti_history_projection_coverage_object"),
        _postgresql_only_check("jsonb_typeof(missing_fields) = 'array'", "ck_ucs_ti_history_projection_missing_fields_array"),
        CheckConstraint("projection_status IN ('COMPLETE', 'PARTIAL')", name="ck_ucs_ti_history_projection_status"),
        _postgresql_only_check("projection_schema_version < 2 OR payload_zlib IS NOT NULL", "ck_ucs_ti_history_projection_v2_payload_required"),
    )