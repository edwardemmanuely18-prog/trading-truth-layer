"""PTL Institution-linked Fund and Strategy discovery persistence.

This module stores PTL-owned reconciliation metadata and references to existing
IEC and Evidence Registry records. It does not copy canonical evidence payloads,
initiate acquisition, or create canonical PTL subjects/relationships.
"""
from __future__ import annotations

from sqlalchemy import (
    CHAR,
    Boolean,
    CheckConstraint,
    Column,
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
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from uuid import uuid4

from app.core.db import Base


_PTL_DISCOVERY_JSON = JSON().with_variant(JSONB, "postgresql")


class PTLEntityDiscoveryRunV2(Base):
    """One bounded, repeatable discovery pass for a linked PTL Institution."""

    __tablename__ = "ttl_ptl_entity_discovery_runs_v2"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "discovery_run_id",
            name="uq_ttl_ptl_ed_run_workspace_id_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "institution_subject_id"],
            ["ttl_ptl_subjects_v2.workspace_id", "ttl_ptl_subjects_v2.subject_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_run_institution_workspace_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "iec_institutional_profile_id"],
            ["iec_institutional_profiles.workspace_id", "iec_institutional_profiles.institutional_profile_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_run_iec_profile_workspace_v2",
        ),
        CheckConstraint(
            "run_status IN ('QUEUED','RUNNING','COMPLETED','PARTIAL','FAILED','CANCELLED')",
            name="ck_ttl_ptl_ed_run_status_v2",
        ),
        CheckConstraint("length(trim(algorithm_version)) BETWEEN 1 AND 32", name="ck_ttl_ptl_ed_run_algorithm_v2"),
        CheckConstraint(
            "source_connection_count >= 0 AND evidence_source_count >= 0 "
            "AND registry_records_scanned >= 0 AND candidate_count >= 0 "
            "AND conflict_count >= 0 AND unresolved_relationship_count >= 0",
            name="ck_ttl_ptl_ed_run_counts_v2",
        ),
        CheckConstraint(
            "query_completed_at IS NULL OR query_started_at IS NULL OR query_completed_at >= query_started_at",
            name="ck_ttl_ptl_ed_run_time_range_v2",
        ),
        Index(
            "ix_ttl_ptl_ed_run_institution_created_v2",
            "workspace_id", "iec_institutional_profile_id", "created_at",
        ),
        Index(
            "ix_ttl_ptl_ed_run_status_created_v2",
            "workspace_id", "run_status", "created_at",
        ),
    )

    discovery_run_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"), nullable=False)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    institution_subject_id = Column(Uuid(as_uuid=True), nullable=False)
    iec_institutional_profile_id = Column(String(128), nullable=False)
    algorithm_version = Column(String(32), nullable=False)
    run_status = Column(String(20), nullable=False, default="QUEUED", server_default=text("'QUEUED'"))
    source_connection_count = Column(Integer, nullable=False, default=0, server_default=text("0"))
    evidence_source_count = Column(Integer, nullable=False, default=0, server_default=text("0"))
    registry_records_scanned = Column(Integer, nullable=False, default=0, server_default=text("0"))
    candidate_count = Column(Integer, nullable=False, default=0, server_default=text("0"))
    conflict_count = Column(Integer, nullable=False, default=0, server_default=text("0"))
    unresolved_relationship_count = Column(Integer, nullable=False, default=0, server_default=text("0"))
    evidence_registered_at_watermark = Column(DateTime(timezone=True), nullable=True)
    evidence_id_watermark = Column(String(255), nullable=True)
    query_started_at = Column(DateTime(timezone=True), nullable=True)
    query_completed_at = Column(DateTime(timezone=True), nullable=True)
    error_code = Column(String(96), nullable=True)
    run_context_json = Column(_PTL_DISCOVERY_JSON, nullable=False, default=dict, server_default=text("'{}'"))
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    updated_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class PTLEntityDiscoveryCandidateV2(Base):
    """Stable candidate identity, independent of any single discovery run."""

    __tablename__ = "ttl_ptl_entity_discovery_candidates_v2"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "institutional_profile_id", "candidate_id",
            name="uq_ttl_ptl_ed_candidate_scope_id_v2",
        ),
        UniqueConstraint(
            "workspace_id", "institutional_profile_id", "entity_kind", "identity_key_sha256",
            name="uq_ttl_ptl_ed_candidate_identity_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "institutional_profile_id"],
            ["iec_institutional_profiles.workspace_id", "iec_institutional_profiles.institutional_profile_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_candidate_profile_workspace_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "accepted_subject_id"],
            ["ttl_ptl_subjects_v2.workspace_id", "ttl_ptl_subjects_v2.subject_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_candidate_accepted_subject_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "proposed_subject_id"],
            ["ttl_ptl_subjects_v2.workspace_id", "ttl_ptl_subjects_v2.subject_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_candidate_proposed_subject_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "first_seen_run_id"],
            ["ttl_ptl_entity_discovery_runs_v2.workspace_id", "ttl_ptl_entity_discovery_runs_v2.discovery_run_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_candidate_first_run_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "last_seen_run_id"],
            ["ttl_ptl_entity_discovery_runs_v2.workspace_id", "ttl_ptl_entity_discovery_runs_v2.discovery_run_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_candidate_last_run_v2",
        ),
        CheckConstraint("entity_kind IN ('FUND','STRATEGY')", name="ck_ttl_ptl_ed_candidate_kind_v2"),
        CheckConstraint(
            "candidate_status IN ('DISCOVERED','NEEDS_REVIEW','IDENTITY_CONFLICT','MATCH_PROPOSED','LINKED','REJECTED','SUPERSEDED')",
            name="ck_ttl_ptl_ed_candidate_status_v2",
        ),
        CheckConstraint(
            "name_resolution_state IN ('UNKNOWN','OBSERVED','CONFLICTED','REVIEWED')",
            name="ck_ttl_ptl_ed_candidate_name_state_v2",
        ),
        CheckConstraint("length(identity_key_sha256) = 64", name="ck_ttl_ptl_ed_candidate_identity_hash_v2"),
        CheckConstraint(
            "candidate_status <> 'LINKED' OR accepted_subject_id IS NOT NULL",
            name="ck_ttl_ptl_ed_candidate_link_target_v2",
        ),
        CheckConstraint("version_number >= 1", name="ck_ttl_ptl_ed_candidate_version_v2"),
        Index(
            "ix_ttl_ptl_ed_candidate_institution_status_v2",
            "workspace_id", "institutional_profile_id", "candidate_status", "entity_kind",
        ),
        Index(
            "ix_ttl_ptl_ed_candidate_accepted_subject_v2",
            "workspace_id", "accepted_subject_id",
        ),
    )

    candidate_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"), nullable=False)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    institutional_profile_id = Column(String(128), nullable=False)
    entity_kind = Column(String(16), nullable=False)
    identity_key_sha256 = Column(CHAR(64), nullable=False)
    candidate_status = Column(String(24), nullable=False, default="DISCOVERED", server_default=text("'DISCOVERED'"))
    candidate_display_name = Column(String(200), nullable=True)
    candidate_legal_name = Column(String(200), nullable=True)
    name_resolution_state = Column(String(16), nullable=False, default="UNKNOWN", server_default=text("'UNKNOWN'"))
    proposed_subject_id = Column(Uuid(as_uuid=True), nullable=True)
    accepted_subject_id = Column(Uuid(as_uuid=True), nullable=True)
    first_seen_run_id = Column(Uuid(as_uuid=True), nullable=True)
    last_seen_run_id = Column(Uuid(as_uuid=True), nullable=True)
    first_seen_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    last_seen_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    version_number = Column(Integer, nullable=False, default=1, server_default=text("1"))
    candidate_context_json = Column(_PTL_DISCOVERY_JSON, nullable=False, default=dict, server_default=text("'{}'"))
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    updated_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class PTLEntitySourceIdentifierV2(Base):
    """A provider/system-native identity observed for a PTL candidate.

    ``source_namespace_key`` is the issuer/system namespace. Connection IDs are
    intentionally excluded from uniqueness and identity semantics.
    """

    __tablename__ = "ttl_ptl_entity_source_identifiers_v2"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "institutional_profile_id", "identifier_id",
            name="uq_ttl_ptl_ed_identifier_scope_id_v2",
        ),
        UniqueConstraint(
            "workspace_id", "institutional_profile_id", "entity_kind", "source_namespace_key", "native_entity_id_sha256",
            name="uq_ttl_ptl_ed_identifier_native_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "institutional_profile_id"],
            ["iec_institutional_profiles.workspace_id", "iec_institutional_profiles.institutional_profile_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_identifier_profile_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "institutional_profile_id", "candidate_id"],
            ["ttl_ptl_entity_discovery_candidates_v2.workspace_id", "ttl_ptl_entity_discovery_candidates_v2.institutional_profile_id", "ttl_ptl_entity_discovery_candidates_v2.candidate_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_identifier_candidate_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "first_seen_run_id"],
            ["ttl_ptl_entity_discovery_runs_v2.workspace_id", "ttl_ptl_entity_discovery_runs_v2.discovery_run_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_identifier_first_run_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "last_seen_run_id"],
            ["ttl_ptl_entity_discovery_runs_v2.workspace_id", "ttl_ptl_entity_discovery_runs_v2.discovery_run_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_identifier_last_run_v2",
        ),
        CheckConstraint("entity_kind IN ('FUND','STRATEGY')", name="ck_ttl_ptl_ed_identifier_kind_v2"),
        CheckConstraint(
            "identifier_status IN ('OBSERVED','CONFIRMED','CONFLICTED','REJECTED','RETIRED')",
            name="ck_ttl_ptl_ed_identifier_status_v2",
        ),
        CheckConstraint("length(trim(source_namespace_key)) BETWEEN 1 AND 255", name="ck_ttl_ptl_ed_identifier_namespace_v2"),
        CheckConstraint("length(trim(native_entity_id)) BETWEEN 1 AND 512", name="ck_ttl_ptl_ed_identifier_native_id_v2"),
        CheckConstraint("length(native_entity_id_sha256) = 64", name="ck_ttl_ptl_ed_identifier_native_hash_v2"),
        Index(
            "ix_ttl_ptl_ed_identifier_candidate_v2",
            "workspace_id", "institutional_profile_id", "candidate_id",
        ),
    )

    identifier_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"), nullable=False)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    institutional_profile_id = Column(String(128), nullable=False)
    candidate_id = Column(Uuid(as_uuid=True), nullable=False)
    entity_kind = Column(String(16), nullable=False)
    source_namespace_key = Column(String(255), nullable=False)
    source_system_id = Column(String(128), nullable=True)
    source_system_key = Column(String(128), nullable=True)
    provider_id = Column(String(255), nullable=True)
    native_entity_id = Column(String(512), nullable=False)
    native_entity_id_sha256 = Column(CHAR(64), nullable=False)
    native_entity_type = Column(String(128), nullable=True)
    source_name = Column(String(200), nullable=True)
    identifier_status = Column(String(16), nullable=False, default="OBSERVED", server_default=text("'OBSERVED'"))
    is_primary = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    first_seen_run_id = Column(Uuid(as_uuid=True), nullable=True)
    last_seen_run_id = Column(Uuid(as_uuid=True), nullable=True)
    first_seen_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    last_seen_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    updated_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class PTLEntityEvidenceObservationV2(Base):
    """Field-level reference to already-registered Registry evidence."""

    __tablename__ = "ttl_ptl_entity_evidence_observations_v2"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "discovery_run_id", "observation_fingerprint",
            name="uq_ttl_ptl_ed_evidence_observation_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "institutional_profile_id"],
            ["iec_institutional_profiles.workspace_id", "iec_institutional_profiles.institutional_profile_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_evidence_profile_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "institutional_profile_id", "candidate_id"],
            ["ttl_ptl_entity_discovery_candidates_v2.workspace_id", "ttl_ptl_entity_discovery_candidates_v2.institutional_profile_id", "ttl_ptl_entity_discovery_candidates_v2.candidate_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_evidence_candidate_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "discovery_run_id"],
            ["ttl_ptl_entity_discovery_runs_v2.workspace_id", "ttl_ptl_entity_discovery_runs_v2.discovery_run_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_evidence_run_v2",
        ),
        ForeignKeyConstraint(
            ["canonical_evidence_id"],
            ["v2_evidence_registry.canonical_evidence_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_evidence_registry_record_v2",
        ),
        CheckConstraint("evidence_version >= 1", name="ck_ttl_ptl_ed_evidence_version_v2"),
        CheckConstraint(
            "observation_kind IN ('IDENTIFIER','DISPLAY_NAME','LEGAL_NAME','SCOPE_REFERENCE','OTHER')",
            name="ck_ttl_ptl_ed_evidence_kind_v2",
        ),
        CheckConstraint("length(trim(source_record_type)) BETWEEN 1 AND 128", name="ck_ttl_ptl_ed_evidence_record_type_v2"),
        CheckConstraint("length(trim(source_record_id)) BETWEEN 1 AND 512", name="ck_ttl_ptl_ed_evidence_record_id_v2"),
        CheckConstraint("length(trim(source_field_path)) BETWEEN 1 AND 512", name="ck_ttl_ptl_ed_evidence_field_path_v2"),
        CheckConstraint("length(trim(source_field_value)) BETWEEN 1 AND 512", name="ck_ttl_ptl_ed_evidence_field_value_v2"),
        CheckConstraint("length(value_fingerprint) = 64", name="ck_ttl_ptl_ed_evidence_value_hash_v2"),
        CheckConstraint("length(observation_fingerprint) = 64", name="ck_ttl_ptl_ed_evidence_observation_hash_v2"),
        Index(
            "ix_ttl_ptl_ed_evidence_candidate_v2",
            "workspace_id", "institutional_profile_id", "candidate_id", "evidence_registered_at",
        ),
        Index(
            "ix_ttl_ptl_ed_evidence_run_v2",
            "workspace_id", "discovery_run_id", "evidence_registered_at",
        ),
    )

    observation_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"), nullable=False)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    institutional_profile_id = Column(String(128), nullable=False)
    discovery_run_id = Column(Uuid(as_uuid=True), nullable=False)
    candidate_id = Column(Uuid(as_uuid=True), nullable=False)
    canonical_evidence_id = Column(String(255), nullable=False)
    evidence_version = Column(Integer, nullable=False)
    evidence_hash = Column(String(128), nullable=False)
    provider_id = Column(String(255), nullable=True)
    source_system_id = Column(String(128), nullable=True)
    source_system_key = Column(String(128), nullable=True)
    source_node_id = Column(String(128), nullable=True)
    psc_id = Column(String(128), nullable=True)
    connection_id = Column(String(255), nullable=True)  # provenance only; never part of entity identity
    source_record_type = Column(String(128), nullable=False)
    source_record_id = Column(String(512), nullable=False)
    observed_at = Column(DateTime(timezone=True), nullable=True)
    effective_at = Column(DateTime(timezone=True), nullable=True)
    evidence_registered_at = Column(DateTime(timezone=True), nullable=False)
    observation_kind = Column(String(24), nullable=False)
    source_field_path = Column(String(512), nullable=False)
    source_field_value = Column(Text, nullable=False)
    value_fingerprint = Column(CHAR(64), nullable=False)
    observation_fingerprint = Column(CHAR(64), nullable=False)
    recorded_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PTLSourceRelationshipObservationV2(Base):
    """Immutable source relationship assertion; not a PTL accepted relation."""

    __tablename__ = "ttl_ptl_source_relationship_observations_v2"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "institutional_profile_id", "discovery_run_id", "observation_fingerprint",
            name="uq_ttl_ptl_ed_source_rel_observation_v2",
        ),
        UniqueConstraint(
            "workspace_id", "institutional_profile_id", "source_relationship_observation_id",
            name="uq_ttl_ptl_ed_source_rel_scope_id_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "institutional_profile_id"],
            ["iec_institutional_profiles.workspace_id", "iec_institutional_profiles.institutional_profile_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_source_rel_profile_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "discovery_run_id"],
            ["ttl_ptl_entity_discovery_runs_v2.workspace_id", "ttl_ptl_entity_discovery_runs_v2.discovery_run_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_source_rel_run_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "institutional_profile_id", "parent_candidate_id"],
            ["ttl_ptl_entity_discovery_candidates_v2.workspace_id", "ttl_ptl_entity_discovery_candidates_v2.institutional_profile_id", "ttl_ptl_entity_discovery_candidates_v2.candidate_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_source_rel_parent_candidate_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "institutional_profile_id", "child_candidate_id"],
            ["ttl_ptl_entity_discovery_candidates_v2.workspace_id", "ttl_ptl_entity_discovery_candidates_v2.institutional_profile_id", "ttl_ptl_entity_discovery_candidates_v2.candidate_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_source_rel_child_candidate_v2",
        ),
        ForeignKeyConstraint(
            ["canonical_evidence_id"],
            ["v2_evidence_registry.canonical_evidence_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_source_rel_registry_record_v2",
        ),
        CheckConstraint("evidence_version >= 1", name="ck_ttl_ptl_ed_source_rel_evidence_version_v2"),
        CheckConstraint("length(observation_fingerprint) = 64", name="ck_ttl_ptl_ed_source_rel_hash_v2"),
        CheckConstraint("parent_candidate_id IS NULL OR child_candidate_id IS NULL OR parent_candidate_id <> child_candidate_id", name="ck_ttl_ptl_ed_source_rel_distinct_candidates_v2"),
        Index(
            "ix_ttl_ptl_ed_source_rel_run_v2",
            "workspace_id", "institutional_profile_id", "discovery_run_id",
        ),
        Index(
            "ix_ttl_ptl_ed_source_rel_parent_v2",
            "workspace_id", "institutional_profile_id", "parent_candidate_id",
        ),
        Index(
            "ix_ttl_ptl_ed_source_rel_child_v2",
            "workspace_id", "institutional_profile_id", "child_candidate_id",
        ),
    )

    source_relationship_observation_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"), nullable=False)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    institutional_profile_id = Column(String(128), nullable=False)
    discovery_run_id = Column(Uuid(as_uuid=True), nullable=False)
    canonical_evidence_id = Column(String(255), nullable=False)
    evidence_version = Column(Integer, nullable=False)
    evidence_hash = Column(String(128), nullable=False)
    provider_id = Column(String(255), nullable=True)
    source_system_id = Column(String(128), nullable=True)
    source_system_key = Column(String(128), nullable=False)
    source_node_id = Column(String(128), nullable=True)
    psc_id = Column(String(128), nullable=True)
    connection_id = Column(String(255), nullable=True)  # provenance only
    source_record_type = Column(String(128), nullable=False)
    source_record_id = Column(String(512), nullable=False)
    source_relationship_id = Column(String(128), nullable=True)
    relationship_type_raw = Column(String(128), nullable=True)
    parent_entity_ref = Column(String(512), nullable=True)
    child_entity_ref = Column(String(512), nullable=True)
    parent_candidate_id = Column(Uuid(as_uuid=True), nullable=True)
    child_candidate_id = Column(Uuid(as_uuid=True), nullable=True)
    relationship_id_field_path = Column(String(512), nullable=True)
    relationship_type_field_path = Column(String(512), nullable=True)
    parent_ref_field_path = Column(String(512), nullable=True)
    child_ref_field_path = Column(String(512), nullable=True)
    observed_at = Column(DateTime(timezone=True), nullable=True)
    evidence_registered_at = Column(DateTime(timezone=True), nullable=False)
    observation_fingerprint = Column(CHAR(64), nullable=False)
    recorded_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PTLEntityDiscoveryDecisionV2(Base):
    """Append-only human decision ledger for candidate reconciliation."""

    __tablename__ = "ttl_ptl_entity_discovery_decisions_v2"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "institutional_profile_id", "decision_id",
            name="uq_ttl_ptl_ed_decision_scope_id_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "institutional_profile_id"],
            ["iec_institutional_profiles.workspace_id", "iec_institutional_profiles.institutional_profile_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_decision_profile_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "institutional_profile_id", "candidate_id"],
            ["ttl_ptl_entity_discovery_candidates_v2.workspace_id", "ttl_ptl_entity_discovery_candidates_v2.institutional_profile_id", "ttl_ptl_entity_discovery_candidates_v2.candidate_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_decision_candidate_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "institutional_profile_id", "target_candidate_id"],
            ["ttl_ptl_entity_discovery_candidates_v2.workspace_id", "ttl_ptl_entity_discovery_candidates_v2.institutional_profile_id", "ttl_ptl_entity_discovery_candidates_v2.candidate_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_decision_target_candidate_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "target_subject_id"],
            ["ttl_ptl_subjects_v2.workspace_id", "ttl_ptl_subjects_v2.subject_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_decision_target_subject_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "institutional_profile_id", "source_relationship_observation_id"],
            ["ttl_ptl_source_relationship_observations_v2.workspace_id", "ttl_ptl_source_relationship_observations_v2.institutional_profile_id", "ttl_ptl_source_relationship_observations_v2.source_relationship_observation_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_decision_source_rel_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "institutional_profile_id", "source_identifier_id"],
            ["ttl_ptl_entity_source_identifiers_v2.workspace_id", "ttl_ptl_entity_source_identifiers_v2.institutional_profile_id", "ttl_ptl_entity_source_identifiers_v2.identifier_id"],
            ondelete="CASCADE",
            name="fk_ttl_ptl_ed_decision_identifier_v2",
        ),
        CheckConstraint(
            "decision_type IN ('LINK_EXISTING_SUBJECT','PROPOSE_SUBJECT_CREATION','REJECT_CANDIDATE',"
            "'CONFIRM_SOURCE_IDENTIFIER','REJECT_SOURCE_IDENTIFIER','ACCEPT_SOURCE_RELATIONSHIP',"
            "'REJECT_SOURCE_RELATIONSHIP','REQUEST_CANDIDATE_MERGE')",
            name="ck_ttl_ptl_ed_decision_type_v2",
        ),
        CheckConstraint(
            "candidate_id IS NOT NULL OR source_relationship_observation_id IS NOT NULL OR source_identifier_id IS NOT NULL",
            name="ck_ttl_ptl_ed_decision_target_v2",
        ),
        CheckConstraint(
            "decision_type <> 'LINK_EXISTING_SUBJECT' OR (candidate_id IS NOT NULL AND target_subject_id IS NOT NULL)",
            name="ck_ttl_ptl_ed_decision_link_subject_v2",
        ),
        CheckConstraint(
            "decision_type <> 'REQUEST_CANDIDATE_MERGE' OR (candidate_id IS NOT NULL AND target_candidate_id IS NOT NULL AND candidate_id <> target_candidate_id)",
            name="ck_ttl_ptl_ed_decision_merge_target_v2",
        ),
        CheckConstraint("length(trim(rationale)) BETWEEN 3 AND 2000", name="ck_ttl_ptl_ed_decision_rationale_v2"),
        Index(
            "ix_ttl_ptl_ed_decision_candidate_v2",
            "workspace_id", "institutional_profile_id", "candidate_id", "created_at",
        ),
        Index(
            "ix_ttl_ptl_ed_decision_relationship_v2",
            "workspace_id", "institutional_profile_id", "source_relationship_observation_id", "created_at",
        ),
    )

    decision_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"), nullable=False)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    institutional_profile_id = Column(String(128), nullable=False)
    candidate_id = Column(Uuid(as_uuid=True), nullable=True)
    source_identifier_id = Column(Uuid(as_uuid=True), nullable=True)
    source_relationship_observation_id = Column(Uuid(as_uuid=True), nullable=True)
    decision_type = Column(String(40), nullable=False)
    target_subject_id = Column(Uuid(as_uuid=True), nullable=True)
    target_candidate_id = Column(Uuid(as_uuid=True), nullable=True)
    rationale = Column(Text, nullable=False)
    decision_context_json = Column(_PTL_DISCOVERY_JSON, nullable=False, default=dict, server_default=text("'{}'"))
    decided_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
