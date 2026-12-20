from __future__ import annotations

from sqlalchemy import (
    Boolean,
    CHAR,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy import Uuid
from uuid import uuid4

from app.core.db import Base
# Register the canonical workspace-account table in shared SQLAlchemy metadata
# before PTLSubjectV2 declares its composite workspace/account foreign key.
from app.services.institutional_source_topology.persistence import WorkspaceAccountModel as _WorkspaceAccountModel


_PTL_JSON = JSON().with_variant(JSONB, "postgresql")


class PTLSubjectV2(Base):
    """Workspace-owned institution, fund or strategy profile subject."""

    __tablename__ = "ttl_ptl_subjects_v2"
    __table_args__ = (
        UniqueConstraint("workspace_id", "subject_id", name="uq_ttl_ptl_subject_workspace_id_v2"),
        UniqueConstraint("workspace_id", "subject_code", name="uq_ttl_ptl_subject_workspace_code_v2"),
        ForeignKeyConstraint(
            ["workspace_id", "workspace_account_id"],
            ["workspace_accounts.workspace_id", "workspace_accounts.workspace_account_id"],
            ondelete="RESTRICT",
            name="fk_ttl_ptl_subject_workspace_account_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "iec_institutional_profile_id"],
            ["iec_institutional_profiles.workspace_id", "iec_institutional_profiles.institutional_profile_id"],
            ondelete="RESTRICT",
            name="fk_ttl_ptl_subject_iec_profile_workspace_v2",
        ),
        CheckConstraint(
            "iec_institutional_profile_id IS NULL OR subject_type = 'INSTITUTION'",
            name="ck_ttl_ptl_subject_iec_link_institution_only_v2",
        ),
        CheckConstraint(
            "subject_type IN ('INSTITUTION','FUND','STRATEGY','ACCOUNT')",
            name="ck_ttl_ptl_subject_type_v2",
        ),
        CheckConstraint(
            "(subject_type = 'ACCOUNT' AND workspace_account_id IS NOT NULL AND iec_institutional_profile_id IS NULL) "
            "OR (subject_type <> 'ACCOUNT' AND workspace_account_id IS NULL)",
            name="ck_ttl_ptl_subject_account_identity_v2",
        ),
        Index(
            "uq_ttl_ptl_subject_workspace_account_v2",
            "workspace_id",
            "workspace_account_id",
            unique=True,
            postgresql_where=text("workspace_account_id IS NOT NULL"),
            sqlite_where=text("workspace_account_id IS NOT NULL"),
        ),
        CheckConstraint(
            "profile_status IN ('DRAFT','ACTIVE','ARCHIVED')",
            name="ck_ttl_ptl_subject_profile_status_v2",
        ),
        CheckConstraint("version >= 1", name="ck_ttl_ptl_subject_version_v2"),
        CheckConstraint("length(trim(subject_code)) BETWEEN 1 AND 96", name="ck_ttl_ptl_subject_code_v2"),
        CheckConstraint("length(trim(display_name)) BETWEEN 1 AND 200", name="ck_ttl_ptl_subject_display_name_v2"),
        Index("ix_ttl_ptl_subjects_workspace_type_status_v2", "workspace_id", "subject_type", "profile_status"),
        Index(
            "uq_ttl_ptl_subject_iec_link_workspace_v2",
            "workspace_id",
            "iec_institutional_profile_id",
            unique=True,
            postgresql_where=text("iec_institutional_profile_id IS NOT NULL"),
            sqlite_where=text("iec_institutional_profile_id IS NOT NULL"),
        ),
    )

    subject_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"), nullable=False)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    iec_institutional_profile_id = Column(String(128), nullable=True)
    workspace_account_id = Column(String(255), nullable=True)
    subject_type = Column(String(24), nullable=False)
    subject_code = Column(String(96), nullable=False)
    display_name = Column(String(200), nullable=False)
    legal_name = Column(String(200), nullable=True)
    jurisdiction = Column(String(120), nullable=True)
    website_url = Column(String(320), nullable=True)
    description = Column(Text, nullable=True)
    profile_status = Column(String(16), nullable=False, server_default=text("'DRAFT'"))
    version = Column(Integer, nullable=False, server_default=text("1"))
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    updated_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class PTLSubjectRelationshipV2(Base):
    """Effective-dated relationship between two PTL profile subjects."""

    __tablename__ = "ttl_ptl_subject_relationships_v2"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "source_subject_id"],
            ["ttl_ptl_subjects_v2.workspace_id", "ttl_ptl_subjects_v2.subject_id"],
            ondelete="RESTRICT",
            name="fk_ttl_ptl_relationship_source_workspace_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "target_subject_id"],
            ["ttl_ptl_subjects_v2.workspace_id", "ttl_ptl_subjects_v2.subject_id"],
            ondelete="RESTRICT",
            name="fk_ttl_ptl_relationship_target_workspace_v2",
        ),
        UniqueConstraint("workspace_id", "relationship_id", name="uq_ttl_ptl_relationship_workspace_id_v2"),
        CheckConstraint("source_subject_id <> target_subject_id", name="ck_ttl_ptl_relationship_distinct_subjects_v2"),
        CheckConstraint(
            "relationship_type IN ('INSTITUTION_MANAGES_FUND','INSTITUTION_MANAGES_STRATEGY','FUND_HAS_STRATEGY')",
            name="ck_ttl_ptl_relationship_type_v2",
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="ck_ttl_ptl_relationship_effective_range_v2",
        ),
        Index(
            "uq_ttl_ptl_active_subject_relationship_v2",
            "workspace_id", "source_subject_id", "target_subject_id", "relationship_type",
            unique=True,
            postgresql_where=text("effective_to IS NULL"),
            sqlite_where=text("effective_to IS NULL"),
        ),
        Index("ix_ttl_ptl_relationship_target_v2", "workspace_id", "target_subject_id", "effective_from"),
    )

    relationship_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"), nullable=False)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    source_subject_id = Column(Uuid(as_uuid=True), nullable=False)
    target_subject_id = Column(Uuid(as_uuid=True), nullable=False)
    relationship_type = Column(String(48), nullable=False)
    effective_from = Column(Date, nullable=False)
    effective_to = Column(Date, nullable=True, server_default=text("NULL"))
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    ended_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True, server_default=text("NULL"))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    ended_at = Column(DateTime(timezone=True), nullable=True, server_default=text("NULL"))


class PTLProfileConfigurationV2(Base):
    """Workspace-scoped section selection for an internal profile draft."""

    __tablename__ = "ttl_ptl_profile_configurations_v2"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "subject_id"],
            ["ttl_ptl_subjects_v2.workspace_id", "ttl_ptl_subjects_v2.subject_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_profile_configuration_subject_v2",
        ),
        UniqueConstraint("workspace_id", "subject_id", name="uq_ttl_ptl_profile_configuration_subject_v2"),
        CheckConstraint("version >= 1", name="ck_ttl_ptl_profile_configuration_version_v2"),
    )

    configuration_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"), nullable=False)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    subject_id = Column(Uuid(as_uuid=True), nullable=False)
    included_sections_json = Column(_PTL_JSON, nullable=False)
    section_order_json = Column(_PTL_JSON, nullable=False)
    version = Column(Integer, nullable=False, server_default=text("1"))
    updated_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class PTLOwnershipStructureVersionV2(Base):
    """Append-only, workspace-scoped version of an institution's ownership declaration."""

    __tablename__ = "ttl_ptl_ownership_structure_versions_v2"
    __table_args__ = (
        UniqueConstraint("workspace_id", "subject_id", "record_version", name="uq_ttl_ptl_ownership_subject_version_v2"),
        ForeignKeyConstraint(
            ["workspace_id", "subject_id"],
            ["ttl_ptl_subjects_v2.workspace_id", "ttl_ptl_subjects_v2.subject_id"],
            ondelete="RESTRICT",
            name="fk_ttl_ptl_ownership_subject_workspace_v2",
        ),
        CheckConstraint("record_version >= 1", name="ck_ttl_ptl_ownership_record_version_v2"),
        CheckConstraint(
            "lifecycle_state IN ('DRAFT','SUBMITTED','WORKSPACE_REVIEWED','WORKSPACE_REVIEW_CONFLICTED','WITHDRAWN')",
            name="ck_ttl_ptl_ownership_lifecycle_v2",
        ),
        CheckConstraint("length(payload_sha256) = 64", name="ck_ttl_ptl_ownership_payload_hash_v2"),
    )

    record_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"), nullable=False)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    subject_id = Column(Uuid(as_uuid=True), nullable=False)
    record_version = Column(Integer, nullable=False)
    lifecycle_state = Column(String(32), nullable=False, server_default=text("'DRAFT'"))
    structure_payload_json = Column(_PTL_JSON, nullable=False)
    payload_sha256 = Column(CHAR(64), nullable=False)
    attestation_json = Column(_PTL_JSON, nullable=True)
    review_json = Column(_PTL_JSON, nullable=True)
    withdrawal_json = Column(_PTL_JSON, nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    submitted_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    reviewed_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    withdrawn_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    submitted_at = Column(DateTime(timezone=True), nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    withdrawn_at = Column(DateTime(timezone=True), nullable=True)


class PTLPublicationV2(Base):
    """Internal publication candidate. PTL-01 permits DRAFT only; it is not public."""

    __tablename__ = "ttl_ptl_publications_v2"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "subject_id"],
            ["ttl_ptl_subjects_v2.workspace_id", "ttl_ptl_subjects_v2.subject_id"],
            ondelete="RESTRICT",
            name="fk_ttl_ptl_publication_subject_v2",
        ),
        UniqueConstraint("workspace_id", "publication_id", name="uq_ttl_ptl_publication_workspace_id_v2"),
        CheckConstraint("publication_type = 'SUBJECT_PROFILE'", name="ck_ttl_ptl_publication_type_v2"),
        CheckConstraint(
            "lifecycle_state IN ('DRAFT','DISCLOSURE_REVIEW','APPROVAL','PUBLISHED','UNDER_REVALIDATION','SUSPENDED','WITHDRAWN','SUPERSEDED','EXPIRED')",
            name="ck_ttl_ptl_publication_lifecycle_v2",
        ),
        CheckConstraint("publication_version >= 0", name="ck_ttl_ptl_publication_version_v2"),
        CheckConstraint("valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from", name="ck_ttl_ptl_publication_validity_v2"),
        CheckConstraint("(audience_class IS NULL AND purpose_code IS NULL) OR (audience_class = 'ALLOCATOR' AND purpose_code IN ('ALLOCATOR_DUE_DILIGENCE','LEGAL_PROCESS')) OR (audience_class = 'REGULATOR' AND purpose_code IN ('REGULATORY_REQUEST','LEGAL_PROCESS')) OR (audience_class = 'INDEPENDENT_AUDITOR' AND purpose_code IN ('INDEPENDENT_AUDIT','LEGAL_PROCESS')) OR (audience_class = 'MANAGEMENT_REPRESENTATIVE' AND purpose_code IN ('INTERNAL_OVERSIGHT','MANAGEMENT_RESPONSE','LEGAL_PROCESS')) OR (audience_class = 'INTERNAL_USER' AND purpose_code = 'INTERNAL_OVERSIGHT')", name="ck_ttl_ptl08_publication_audience_purpose_v2"),
        Index(
            "uq_ttl_ptl_subject_open_draft_v2",
            "workspace_id", "subject_id", unique=True,
            postgresql_where=text("lifecycle_state = 'DRAFT'"),
            sqlite_where=text("lifecycle_state = 'DRAFT'"),
        ),
    )

    publication_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"), nullable=False)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    subject_id = Column(Uuid(as_uuid=True), nullable=False)
    publication_type = Column(String(32), nullable=False, server_default=text("'SUBJECT_PROFILE'"))
    lifecycle_state = Column(String(32), nullable=False, server_default=text("'DRAFT'"))
    publication_version = Column(Integer, nullable=False, server_default=text("0"))
    source_profile_version = Column(Integer, nullable=True, server_default=text("NULL"))
    audience_class = Column(String(32), nullable=True, server_default=text("NULL"))
    purpose_code = Column(String(64), nullable=True, server_default=text("NULL"))
    valid_from = Column(DateTime(timezone=True), nullable=True, server_default=text("NULL"))
    valid_to = Column(DateTime(timezone=True), nullable=True, server_default=text("NULL"))
    published_at = Column(DateTime(timezone=True), nullable=True, server_default=text("NULL"))
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    updated_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class PTLPublicationSnapshotV2(Base):
    """Append-only exact representation of a PTL draft/publication version."""

    __tablename__ = "ttl_ptl_publication_snapshots_v2"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "publication_id"],
            ["ttl_ptl_publications_v2.workspace_id", "ttl_ptl_publications_v2.publication_id"],
            ondelete="RESTRICT",
            name="fk_ttl_ptl_snapshot_publication_v2",
        ),
        UniqueConstraint(
            "workspace_id", "publication_id", "publication_version",
            name="uq_ttl_ptl_snapshot_publication_version_v2",
        ),
        CheckConstraint("publication_version >= 1", name="ck_ttl_ptl_snapshot_publication_version_v2"),
        CheckConstraint("schema_version >= 1", name="ck_ttl_ptl_snapshot_schema_version_v2"),
        CheckConstraint("snapshot_kind = 'DRAFT_PREVIEW'", name="ck_ttl_ptl_snapshot_kind_v2"),
        CheckConstraint("length(snapshot_sha256) = 64", name="ck_ttl_ptl_snapshot_sha256_length_v2"),
        Index("ix_ttl_ptl_snapshots_publication_created_v2", "workspace_id", "publication_id", "created_at"),
        Index("uq_ttl_ptl08_source_snapshot_ref_v2", "workspace_id", "publication_id", "publication_version", "snapshot_id", "snapshot_sha256", unique=True),
    )

    snapshot_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"), nullable=False)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    publication_id = Column(Uuid(as_uuid=True), nullable=False)
    publication_version = Column(Integer, nullable=False)
    snapshot_kind = Column(String(32), nullable=False)
    schema_version = Column(Integer, nullable=False, server_default=text("1"))
    snapshot_payload = Column(_PTL_JSON, nullable=False)
    snapshot_sha256 = Column(String(64), nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PTLArtifactV2(Base):
    """Append-only PTL artifact index; bytes resolve through private storage references."""

    __tablename__ = "ttl_ptl_artifacts_v2"
    __table_args__ = (
        CheckConstraint("artifact_version >= 1", name="ck_ttl_ptl_artifact_version_v2"),
        CheckConstraint(
            "artifact_type IN ('VERIFICATION_CERTIFICATE','ALLOCATOR_DUE_DILIGENCE_REPORT','INSTITUTIONAL_CLAIM_REPORT','EVIDENCE_BUNDLE','INVESTIGATION_REPORT_PROJECTION')",
            name="ck_ttl_ptl_artifact_type_v2",
        ),
        CheckConstraint("artifact_status = 'GENERATED_INTERNAL_PREVIEW'", name="ck_ttl_ptl_artifact_status_v2"),
        CheckConstraint("classification IN ('INTERNAL','CONFIDENTIAL','RESTRICTED')", name="ck_ttl_ptl_artifact_classification_v2"),
        CheckConstraint("intended_audience IN ('INTERNAL_REVIEWER','MANAGEMENT','ALLOCATOR')", name="ck_ttl_ptl_artifact_audience_v2"),
        CheckConstraint("purpose_code IN ('INTERNAL_EVIDENCE_REVIEW','ALLOCATOR_DUE_DILIGENCE','PUBLICATION_REVIEW')", name="ck_ttl_ptl_artifact_purpose_v2"),
        CheckConstraint("publication_authorized IS FALSE", name="ck_ttl_ptl_artifact_not_published_v2"),
        CheckConstraint("external_access_enabled IS FALSE", name="ck_ttl_ptl_artifact_no_external_access_v2"),
        CheckConstraint("length(render_input_sha256) = 64", name="ck_ttl_ptl_artifact_render_hash_v2"),
        CheckConstraint("length(content_sha256) = 64", name="ck_ttl_ptl_artifact_sha256_v2"),
        CheckConstraint("byte_length > 0", name="ck_ttl_ptl_artifact_byte_length_v2"),
        CheckConstraint(
            "(integrity_artifact_id IS NULL AND integrity_artifact_version IS NULL AND integrity_manifest_sha256 IS NULL AND integrity_signing_key_id IS NULL) "
            "OR (integrity_artifact_id IS NOT NULL AND integrity_artifact_version IS NOT NULL AND integrity_artifact_version = artifact_version "
            "AND integrity_artifact_version >= 1 AND integrity_manifest_sha256 IS NOT NULL AND btrim(integrity_manifest_sha256) ~ '^[0-9a-f]{64}$' "
            "AND integrity_signing_key_id IS NOT NULL AND length(btrim(integrity_signing_key_id)) BETWEEN 1 AND 96)",
            name="ck_ttl_ptl_artifact_integrity_link_v2",
        ),
        Index(
            "uq_ttl_ptl_artifact_integrity_record_v2",
            "workspace_id", "integrity_artifact_id", "integrity_artifact_version",
            unique=True,
            postgresql_where=text("integrity_artifact_id IS NOT NULL"),
        ),
        Index("ix_ttl_ptl_artifacts_workspace_created_v2", "workspace_id", "created_at"),
        Index("ix_ttl_ptl_artifacts_workspace_type_v2", "workspace_id", "artifact_type", "created_at"),
    )

    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True, nullable=False)
    artifact_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"), nullable=False)
    artifact_version = Column(Integer, primary_key=True, nullable=False)
    artifact_type = Column(String(48), nullable=False)
    title = Column(String(240), nullable=False)
    classification = Column(String(24), nullable=False)
    intended_audience = Column(String(32), nullable=False)
    purpose_code = Column(String(64), nullable=False)
    artifact_status = Column(String(40), nullable=False, server_default=text("'GENERATED_INTERNAL_PREVIEW'"))
    scope_json = Column(_PTL_JSON, nullable=False)
    source_lineage_json = Column(_PTL_JSON, nullable=False)
    artifact_metadata_json = Column(_PTL_JSON, nullable=False)
    render_input_sha256 = Column(String(64), nullable=False)
    storage_key = Column(String(700), nullable=False)
    file_name = Column(String(260), nullable=False)
    media_type = Column(String(120), nullable=False)
    content_sha256 = Column(String(64), nullable=False)
    byte_length = Column(Integer, nullable=False)
    renderer_json = Column(_PTL_JSON, nullable=False)
    publication_authorized = Column(Boolean, nullable=False, server_default=text("false"))
    external_access_enabled = Column(Boolean, nullable=False, server_default=text("false"))
    integrity_artifact_id = Column(Uuid(as_uuid=True), nullable=True)
    integrity_artifact_version = Column(Integer, nullable=True)
    integrity_manifest_sha256 = Column(CHAR(64), nullable=True)
    integrity_signing_key_id = Column(String(96), nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PTLPublicationDisclosureSnapshotV2(Base):
    """Immutable, audience-specific projection prepared for PTL approval."""

    __tablename__ = "ttl_ptl_publication_disclosure_snapshots_v2"
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "publication_id"], ["ttl_ptl_publications_v2.workspace_id", "ttl_ptl_publications_v2.publication_id"], ondelete="RESTRICT", name="fk_ttl_ptl08_disclosure_publication_v2"),
        ForeignKeyConstraint(["workspace_id", "publication_id", "publication_version", "source_snapshot_id", "source_snapshot_sha256"], ["ttl_ptl_publication_snapshots_v2.workspace_id", "ttl_ptl_publication_snapshots_v2.publication_id", "ttl_ptl_publication_snapshots_v2.publication_version", "ttl_ptl_publication_snapshots_v2.snapshot_id", "ttl_ptl_publication_snapshots_v2.snapshot_sha256"], ondelete="RESTRICT", name="fk_ttl_ptl08_disclosure_source_snapshot_v2"),
        UniqueConstraint("workspace_id", "snapshot_id", name="uq_ttl_ptl08_disclosure_workspace_id_v2"),
        UniqueConstraint("workspace_id", "snapshot_id", "disclosure_sha256", name="uq_ttl_ptl08_disclosure_hash_ref_v2"),
        UniqueConstraint("workspace_id", "publication_id", "publication_version", "audience_class", "purpose_code", name="uq_ttl_ptl08_disclosure_policy_scope_v2"),
        CheckConstraint("publication_version >= 1", name="ck_ttl_ptl08_disclosure_version_v2"),
        CheckConstraint("length(source_snapshot_sha256) = 64", name="ck_ttl_ptl08_disclosure_source_hash_v2"),
        CheckConstraint("length(disclosure_sha256) = 64", name="ck_ttl_ptl08_disclosure_hash_v2"),
        CheckConstraint("(audience_class = 'ALLOCATOR' AND purpose_code IN ('ALLOCATOR_DUE_DILIGENCE','LEGAL_PROCESS')) OR (audience_class = 'REGULATOR' AND purpose_code IN ('REGULATORY_REQUEST','LEGAL_PROCESS')) OR (audience_class = 'INDEPENDENT_AUDITOR' AND purpose_code IN ('INDEPENDENT_AUDIT','LEGAL_PROCESS')) OR (audience_class = 'MANAGEMENT_REPRESENTATIVE' AND purpose_code IN ('INTERNAL_OVERSIGHT','MANAGEMENT_RESPONSE','LEGAL_PROCESS')) OR (audience_class = 'INTERNAL_USER' AND purpose_code = 'INTERNAL_OVERSIGHT')", name="ck_ttl_ptl08_disclosure_audience_purpose_v2"),
        Index("ix_ttl_ptl08_disclosure_publication_v2", "workspace_id", "publication_id", "publication_version"),
    )
    snapshot_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"), nullable=False)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    publication_id = Column(Uuid(as_uuid=True), nullable=False)
    publication_version = Column(Integer, nullable=False)
    source_snapshot_id = Column(Uuid(as_uuid=True), nullable=False)
    source_snapshot_sha256 = Column(String(64), nullable=False)
    audience_class = Column(String(32), nullable=False)
    purpose_code = Column(String(64), nullable=False)
    policy_version = Column(String(40), nullable=False)
    permitted_fields = Column(_PTL_JSON, nullable=False)
    redacted_fields = Column(_PTL_JSON, nullable=False)
    disclosure_payload = Column(_PTL_JSON, nullable=False)
    disclosure_sha256 = Column(String(64), nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PTLPublicationApprovalV2(Base):
    """Append-only independent approval bound to one disclosure snapshot hash."""

    __tablename__ = "ttl_ptl_publication_approvals_v2"
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "publication_id"], ["ttl_ptl_publications_v2.workspace_id", "ttl_ptl_publications_v2.publication_id"], ondelete="RESTRICT", name="fk_ttl_ptl08_approval_publication_v2"),
        ForeignKeyConstraint(["workspace_id", "disclosure_snapshot_id", "disclosure_sha256"], ["ttl_ptl_publication_disclosure_snapshots_v2.workspace_id", "ttl_ptl_publication_disclosure_snapshots_v2.snapshot_id", "ttl_ptl_publication_disclosure_snapshots_v2.disclosure_sha256"], ondelete="RESTRICT", name="fk_ttl_ptl08_approval_snapshot_hash_v2"),
        UniqueConstraint("workspace_id", "publication_id", "disclosure_snapshot_id", "approval_stage", name="uq_ttl_ptl08_approval_stage_snapshot_v2"),
        CheckConstraint("approval_stage IN ('INSTITUTIONAL_ATTESTATION','TTL_PUBLICATION_APPROVAL')", name="ck_ttl_ptl08_approval_stage_v2"),
        CheckConstraint("decision IN ('APPROVED','REJECTED')", name="ck_ttl_ptl08_approval_decision_v2"),
        CheckConstraint("publication_version >= 1", name="ck_ttl_ptl08_approval_version_v2"),
        CheckConstraint("length(disclosure_sha256) = 64", name="ck_ttl_ptl08_approval_hash_v2"),
        CheckConstraint("decision <> 'REJECTED' OR length(btrim(decision_reason)) > 0", name="ck_ttl_ptl08_rejection_reason_v2"),
        Index("ix_ttl_ptl08_approvals_publication_v2", "workspace_id", "publication_id", "publication_version"),
    )
    approval_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"), nullable=False)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    publication_id = Column(Uuid(as_uuid=True), nullable=False)
    publication_version = Column(Integer, nullable=False)
    disclosure_snapshot_id = Column(Uuid(as_uuid=True), nullable=False)
    disclosure_sha256 = Column(String(64), nullable=False)
    approval_stage = Column(String(32), nullable=False)
    decision = Column(String(16), nullable=False)
    decision_reason = Column(String(2000), nullable=True)
    actor_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PTLPublicationRevisionV2(Base):
    """Immutable link from a new draft publication to the publication it revises."""

    __tablename__ = "ttl_ptl_publication_revision_links_v2"
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "new_publication_id"], ["ttl_ptl_publications_v2.workspace_id", "ttl_ptl_publications_v2.publication_id"], ondelete="RESTRICT", name="fk_ttl_ptl08_revision_new_publication_v2"),
        ForeignKeyConstraint(["workspace_id", "previous_publication_id"], ["ttl_ptl_publications_v2.workspace_id", "ttl_ptl_publications_v2.publication_id"], ondelete="RESTRICT", name="fk_ttl_ptl08_revision_previous_publication_v2"),
        UniqueConstraint("workspace_id", "new_publication_id", name="uq_ttl_ptl08_revision_new_v2"),
        UniqueConstraint("workspace_id", "previous_publication_id", name="uq_ttl_ptl08_revision_previous_v2"),
        CheckConstraint("new_publication_id <> previous_publication_id", name="ck_ttl_ptl08_revision_distinct_v2"),
    )
    revision_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"), nullable=False)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    new_publication_id = Column(Uuid(as_uuid=True), nullable=False)
    previous_publication_id = Column(Uuid(as_uuid=True), nullable=False)
    revision_reason = Column(String(2000), nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PTLRecipientGrantV2(Base):
    """Append-only opaque recipient grant; only a one-way token hash is persisted."""

    __tablename__ = "ttl_ptl_recipient_grants_v2"
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "publication_id"], ["ttl_ptl_publications_v2.workspace_id", "ttl_ptl_publications_v2.publication_id"], ondelete="RESTRICT", name="fk_ttl_ptl08_grant_publication_v2"),
        ForeignKeyConstraint(["workspace_id", "disclosure_snapshot_id", "disclosure_sha256"], ["ttl_ptl_publication_disclosure_snapshots_v2.workspace_id", "ttl_ptl_publication_disclosure_snapshots_v2.snapshot_id", "ttl_ptl_publication_disclosure_snapshots_v2.disclosure_sha256"], ondelete="RESTRICT", name="fk_ttl_ptl08_grant_snapshot_hash_v2"),
        ForeignKeyConstraint(["workspace_id", "recipient_registration_id"], ["ttl_ptl_workspace_recipient_registrations_v2.workspace_id", "ttl_ptl_workspace_recipient_registrations_v2.registration_id"], ondelete="RESTRICT", name="fk_ttl_ptl_grant_registration_workspace_v2"),
        UniqueConstraint("workspace_id", "grant_id", name="uq_ttl_ptl08_grant_workspace_id_v2"),
        CheckConstraint("publication_version >= 1", name="ck_ttl_ptl08_grant_version_v2"),
        CheckConstraint("length(disclosure_sha256) = 64", name="ck_ttl_ptl08_grant_disclosure_hash_v2"),
        CheckConstraint("length(recipient_reference_sha256) = 64", name="ck_ttl_ptl08_grant_recipient_hash_v2"),
        CheckConstraint("length(token_sha256) = 64", name="ck_ttl_ptl08_grant_token_hash_v2"),
        CheckConstraint("(audience_class = 'ALLOCATOR' AND purpose_code IN ('ALLOCATOR_DUE_DILIGENCE','LEGAL_PROCESS')) OR (audience_class = 'REGULATOR' AND purpose_code IN ('REGULATORY_REQUEST','LEGAL_PROCESS')) OR (audience_class = 'INDEPENDENT_AUDITOR' AND purpose_code IN ('INDEPENDENT_AUDIT','LEGAL_PROCESS')) OR (audience_class = 'MANAGEMENT_REPRESENTATIVE' AND purpose_code IN ('INTERNAL_OVERSIGHT','MANAGEMENT_RESPONSE','LEGAL_PROCESS')) OR (audience_class = 'INTERNAL_USER' AND purpose_code = 'INTERNAL_OVERSIGHT')", name="ck_ttl_ptl08_grant_audience_purpose_v2"),
        Index("ix_ttl_ptl08_grants_publication_v2", "workspace_id", "publication_id", "expires_at"),
    )
    grant_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"), nullable=False)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    publication_id = Column(Uuid(as_uuid=True), nullable=False)
    publication_version = Column(Integer, nullable=False)
    disclosure_snapshot_id = Column(Uuid(as_uuid=True), nullable=False)
    disclosure_sha256 = Column(String(64), nullable=False)
    audience_class = Column(String(32), nullable=False)
    purpose_code = Column(String(64), nullable=False)
    recipient_reference_sha256 = Column(String(64), nullable=False)
    # NULL is reserved for historical legacy grants and the INTERNAL_USER
    # workspace-membership resolution path. New external grants require a verified registration.
    recipient_registration_id = Column(Uuid(as_uuid=True), nullable=True)
    token_sha256 = Column(String(64), nullable=False, unique=True)
    issued_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PTLRecipientGrantEventV2(Base):
    """Append-only revocation ledger for recipient grants."""

    __tablename__ = "ttl_ptl_recipient_grant_events_v2"
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "grant_id"], ["ttl_ptl_recipient_grants_v2.workspace_id", "ttl_ptl_recipient_grants_v2.grant_id"], ondelete="RESTRICT", name="fk_ttl_ptl08_grant_event_grant_v2"),
        UniqueConstraint("workspace_id", "grant_id", "event_type", name="uq_ttl_ptl08_grant_event_type_v2"),
        CheckConstraint("event_type = 'REVOKED'", name="ck_ttl_ptl08_grant_event_type_v2"),
        CheckConstraint("length(btrim(reason)) > 0", name="ck_ttl_ptl08_grant_event_reason_v2"),
    )
    event_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"), nullable=False)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    grant_id = Column(Uuid(as_uuid=True), nullable=False)
    event_type = Column(String(16), nullable=False)
    reason = Column(String(2000), nullable=False)
    actor_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PTLPublicationGovernanceEventV2(Base):
    """Append-only per-publication hash-chained governance event."""

    __tablename__ = "ttl_ptl_publication_governance_events_v2"
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "publication_id"], ["ttl_ptl_publications_v2.workspace_id", "ttl_ptl_publications_v2.publication_id"], ondelete="RESTRICT", name="fk_ttl_ptl08_event_publication_v2"),
        ForeignKeyConstraint(["workspace_id", "disclosure_snapshot_id"], ["ttl_ptl_publication_disclosure_snapshots_v2.workspace_id", "ttl_ptl_publication_disclosure_snapshots_v2.snapshot_id"], ondelete="RESTRICT", name="fk_ttl_ptl08_event_snapshot_v2"),
        ForeignKeyConstraint(["workspace_id", "recipient_grant_id"], ["ttl_ptl_recipient_grants_v2.workspace_id", "ttl_ptl_recipient_grants_v2.grant_id"], ondelete="RESTRICT", name="fk_ttl_ptl08_event_grant_v2"),
        UniqueConstraint("workspace_id", "publication_id", "event_sequence", name="uq_ttl_ptl08_event_sequence_v2"),
        CheckConstraint("event_sequence >= 1", name="ck_ttl_ptl08_event_sequence_v2"),
        CheckConstraint("length(event_sha256) = 64", name="ck_ttl_ptl08_event_hash_v2"),
        CheckConstraint("previous_event_sha256 IS NULL OR length(previous_event_sha256) = 64", name="ck_ttl_ptl08_event_previous_hash_v2"),
        Index("ix_ttl_ptl08_events_publication_v2", "workspace_id", "publication_id", "event_sequence"),
    )
    event_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"), nullable=False)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    publication_id = Column(Uuid(as_uuid=True), nullable=False)
    event_sequence = Column(Integer, nullable=False)
    event_type = Column(String(48), nullable=False)
    actor_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    disclosure_snapshot_id = Column(Uuid(as_uuid=True), nullable=True)
    recipient_grant_id = Column(Uuid(as_uuid=True), nullable=True)
    event_payload = Column(_PTL_JSON, nullable=False)
    previous_event_sha256 = Column(String(64), nullable=True)
    event_sha256 = Column(String(64), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PTLRecipientAccessEventV2(Base):
    """Append-only record of a successful recipient disclosure retrieval.

    This record deliberately excludes the bearer token, plaintext recipient
    reference, client IP address and user-agent. The stored recipient reference
    is the same one-way SHA-256 fingerprint used by the grant.
    """

    __tablename__ = "ttl_ptl_recipient_access_events_v2"
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "publication_id"], ["ttl_ptl_publications_v2.workspace_id", "ttl_ptl_publications_v2.publication_id"], ondelete="RESTRICT", name="fk_ttl_ptl09_access_publication_v2"),
        ForeignKeyConstraint(["workspace_id", "grant_id"], ["ttl_ptl_recipient_grants_v2.workspace_id", "ttl_ptl_recipient_grants_v2.grant_id"], ondelete="RESTRICT", name="fk_ttl_ptl09_access_grant_v2"),
        ForeignKeyConstraint(["workspace_id", "disclosure_snapshot_id"], ["ttl_ptl_publication_disclosure_snapshots_v2.workspace_id", "ttl_ptl_publication_disclosure_snapshots_v2.snapshot_id"], ondelete="RESTRICT", name="fk_ttl_ptl09_access_snapshot_v2"),
        ForeignKeyConstraint(["workspace_id", "recipient_registration_id"], ["ttl_ptl_workspace_recipient_registrations_v2.workspace_id", "ttl_ptl_workspace_recipient_registrations_v2.registration_id"], ondelete="RESTRICT", name="fk_ttl_ptl_access_registration_workspace_v2"),
        CheckConstraint("publication_version >= 1", name="ck_ttl_ptl09_access_publication_version_v2"),
        CheckConstraint("length(recipient_reference_sha256) = 64", name="ck_ttl_ptl09_access_recipient_hash_v2"),
        CheckConstraint("(audience_class = 'ALLOCATOR' AND purpose_code IN ('ALLOCATOR_DUE_DILIGENCE','LEGAL_PROCESS')) OR (audience_class = 'REGULATOR' AND purpose_code IN ('REGULATORY_REQUEST','LEGAL_PROCESS')) OR (audience_class = 'INDEPENDENT_AUDITOR' AND purpose_code IN ('INDEPENDENT_AUDIT','LEGAL_PROCESS')) OR (audience_class = 'MANAGEMENT_REPRESENTATIVE' AND purpose_code IN ('INTERNAL_OVERSIGHT','MANAGEMENT_RESPONSE','LEGAL_PROCESS')) OR (audience_class = 'INTERNAL_USER' AND purpose_code = 'INTERNAL_OVERSIGHT')", name="ck_ttl_ptl09_access_audience_purpose_v2"),
        Index("ix_ttl_ptl09_access_workspace_publication_time_v2", "workspace_id", "publication_id", "accessed_at"),
        Index("ix_ttl_ptl09_access_workspace_grant_time_v2", "workspace_id", "grant_id", "accessed_at"),
    )
    event_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"), nullable=False)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    publication_id = Column(Uuid(as_uuid=True), nullable=False)
    grant_id = Column(Uuid(as_uuid=True), nullable=False)
    disclosure_snapshot_id = Column(Uuid(as_uuid=True), nullable=False)
    publication_version = Column(Integer, nullable=False)
    audience_class = Column(String(32), nullable=False)
    purpose_code = Column(String(64), nullable=False)
    recipient_reference_sha256 = Column(String(64), nullable=False)
    recipient_registration_id = Column(Uuid(as_uuid=True), nullable=True)
    accessed_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
