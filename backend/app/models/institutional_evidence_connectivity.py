"""Durable persistence for IEC institutional topology and governance records.

IEC stores source/topology/authorization metadata only. Provider credentials and
raw evidence remain owned by the existing secret, acquisition and evidence systems.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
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
)

from app.core.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class IECInstitutionalProfileModel(Base):
    __tablename__ = "iec_institutional_profiles"

    institutional_profile_id = Column(String(128), primary_key=True)
    workspace_id = Column(Integer, nullable=False, index=True)
    legal_name = Column(String(512), nullable=False)
    institution_type = Column(String(128), nullable=False, index=True)
    jurisdiction = Column(String(128), nullable=True)
    operating_model = Column(String(128), nullable=True)
    metadata_json = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)
    lifecycle_status = Column(String(24), nullable=False, default="ACTIVE", server_default="ACTIVE")
    retired_at = Column(DateTime(timezone=True), nullable=True)
    retired_by = Column(String(255), nullable=True)
    retirement_reason = Column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("workspace_id", "institutional_profile_id", name="uq_iec_profile_workspace_id"),
        CheckConstraint(
            "(lifecycle_status = 'ACTIVE' AND retired_at IS NULL AND retired_by IS NULL AND retirement_reason IS NULL) "
            "OR (lifecycle_status = 'RETIRED' AND retired_at IS NOT NULL AND retired_by IS NOT NULL "
            "AND trim(retired_by) <> '' AND retirement_reason IS NOT NULL AND length(trim(retirement_reason)) >= 3)",
            name="ck_iec_profile_lifecycle_v2",
        ),
        Index("ix_iec_profile_workspace_type", "workspace_id", "institution_type"),
        Index("ix_iec_profile_workspace_lifecycle_v2", "workspace_id", "lifecycle_status"),
    )


class IECSourceNodeModel(Base):
    __tablename__ = "iec_source_nodes"

    source_node_id = Column(String(128), primary_key=True)
    workspace_id = Column(Integer, nullable=False, index=True)
    institutional_profile_id = Column(String(128), nullable=False, index=True)
    psc_id = Column(String(128), nullable=False, index=True)
    source_label = Column(String(512), nullable=False)
    source_category = Column(String(128), nullable=False, index=True)
    connection_id = Column(String(255), nullable=True, index=True)
    parent_source_node_id = Column(String(128), nullable=True)
    state = Column(String(64), nullable=False, default="ACTIVE", index=True)
    metadata_json = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "institutional_profile_id"],
            ["iec_institutional_profiles.workspace_id", "iec_institutional_profiles.institutional_profile_id"],
            ondelete="CASCADE",
            name="fk_iec_source_profile_workspace",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "institutional_profile_id", "parent_source_node_id"],
            ["iec_source_nodes.workspace_id", "iec_source_nodes.institutional_profile_id", "iec_source_nodes.source_node_id"],
            name="fk_iec_source_parent_node",
        ),
        UniqueConstraint("workspace_id", "institutional_profile_id", "psc_id", name="uq_iec_source_profile_psc"),
        UniqueConstraint("workspace_id", "institutional_profile_id", "source_node_id", name="uq_iec_source_profile_node"),
        Index("ix_iec_source_workspace_profile_state", "workspace_id", "institutional_profile_id", "state"),
    )


class IECSourceRelationshipModel(Base):
    __tablename__ = "iec_source_relationships"

    relationship_id = Column(String(128), primary_key=True)
    workspace_id = Column(Integer, nullable=False, index=True)
    institutional_profile_id = Column(String(128), nullable=False, index=True)
    source_node_id = Column(String(128), nullable=False, index=True)
    related_source_node_id = Column(String(128), nullable=False, index=True)
    relationship_type = Column(String(128), nullable=False, index=True)
    effective_from = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    effective_to = Column(DateTime(timezone=True), nullable=True)
    declared_by = Column(String(255), nullable=True)
    evidence_refs_json = Column(JSON, nullable=False, default=list)
    metadata_json = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)

    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "institutional_profile_id"],
            ["iec_institutional_profiles.workspace_id", "iec_institutional_profiles.institutional_profile_id"],
            ondelete="CASCADE",
            name="fk_iec_relationship_profile_workspace",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "institutional_profile_id", "source_node_id"],
            ["iec_source_nodes.workspace_id", "iec_source_nodes.institutional_profile_id", "iec_source_nodes.source_node_id"],
            name="fk_iec_relationship_source_node",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "institutional_profile_id", "related_source_node_id"],
            ["iec_source_nodes.workspace_id", "iec_source_nodes.institutional_profile_id", "iec_source_nodes.source_node_id"],
            name="fk_iec_relationship_related_node",
        ),
        UniqueConstraint("workspace_id", "institutional_profile_id", "relationship_id", name="uq_iec_rel_workspace_profile_id"),
        Index("ix_iec_relationship_scope", "workspace_id", "institutional_profile_id", "relationship_type"),
    )


class IECAuthorizationGrantModel(Base):
    __tablename__ = "iec_authorization_grants"

    grant_id = Column(String(128), primary_key=True)
    workspace_id = Column(Integer, nullable=False, index=True)
    institutional_profile_id = Column(String(128), nullable=False, index=True)
    source_node_ids_json = Column(JSON, nullable=False, default=list)
    psc_ids_json = Column(JSON, nullable=False, default=list)
    operations_json = Column(JSON, nullable=False, default=list)
    evidence_families_json = Column(JSON, nullable=False, default=list)
    record_types_json = Column(JSON, nullable=False, default=list)
    fields_json = Column(JSON, nullable=False, default=list)
    source_metric_keys_json = Column(JSON, nullable=False, default=list)
    authorized_scope_json = Column(JSON, nullable=False, default=dict)
    authorized_time_scope_json = Column(JSON, nullable=False, default=dict)
    secret_reference = Column(String(512), nullable=True)
    credential_reference = Column(String(512), nullable=True)
    authorization_scope_ref = Column(String(255), nullable=True)
    read_only = Column(Boolean, nullable=False, default=True)
    state = Column(String(32), nullable=False, default="ACTIVE", index=True)
    effective_from = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    license_reference = Column(String(512), nullable=True)
    license_state = Column(String(64), nullable=False, default="UNKNOWN")
    granted_by = Column(String(255), nullable=True)
    consent_reference = Column(String(512), nullable=True)
    metadata_json = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "institutional_profile_id"],
            ["iec_institutional_profiles.workspace_id", "iec_institutional_profiles.institutional_profile_id"],
            ondelete="CASCADE",
            name="fk_iec_grant_profile_workspace",
        ),
        Index("ix_iec_grant_workspace_profile_state", "workspace_id", "institutional_profile_id", "state"),
    )


class IECConnectionEventModel(Base):
    __tablename__ = "iec_connection_events"

    event_id = Column(String(128), primary_key=True)
    workspace_id = Column(Integer, nullable=False, index=True)
    institutional_profile_id = Column(String(128), nullable=False, index=True)
    event_type = Column(String(128), nullable=False, index=True)
    occurred_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, index=True)
    actor_type = Column(String(64), nullable=False, default="SYSTEM")
    actor_ref = Column(String(255), nullable=True)
    source_node_id = Column(String(128), nullable=True, index=True)
    psc_id = Column(String(128), nullable=True, index=True)
    connection_id = Column(String(255), nullable=True)
    authorization_grant_ref = Column(String(128), nullable=True)
    before_state_json = Column(JSON, nullable=False, default=dict)
    after_state_json = Column(JSON, nullable=False, default=dict)
    reason = Column(Text, nullable=True)
    correlation_id = Column(String(128), nullable=True, index=True)
    metadata_json = Column(JSON, nullable=False, default=dict)

    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "institutional_profile_id"],
            ["iec_institutional_profiles.workspace_id", "iec_institutional_profiles.institutional_profile_id"],
            ondelete="CASCADE",
            name="fk_iec_event_profile_workspace",
        ),
        Index("ix_iec_event_workspace_profile_time", "workspace_id", "institutional_profile_id", "occurred_at"),
    )


class IECEventDeliveryOutboxModel(Base):
    """Durable idempotent delivery queue for IEC lifecycle events."""

    __tablename__ = "iec_event_delivery_outbox"

    delivery_id = Column(String(256), primary_key=True)
    event_id = Column(String(128), ForeignKey("iec_connection_events.event_id", ondelete="CASCADE"), nullable=False)
    workspace_id = Column(Integer, nullable=False)
    institutional_profile_id = Column(String(128), nullable=False)
    destination = Column(String(32), nullable=False)
    status = Column(String(32), nullable=False, default="PENDING")
    attempts = Column(Integer, nullable=False, default=0)
    last_error = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)
    delivered_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("event_id", "destination", name="uq_iec_event_delivery_destination"),
        CheckConstraint("destination IN ('AUDIT', 'TEMPORAL_TRUST')", name="ck_iec_event_delivery_destination"),
        CheckConstraint("status IN ('PENDING', 'RETRY', 'DELIVERED')", name="ck_iec_event_delivery_status"),
        CheckConstraint("attempts >= 0", name="ck_iec_event_delivery_attempts_nonnegative"),
        Index("ix_iec_event_delivery_event", "event_id"),
        Index("ix_iec_event_delivery_workspace", "workspace_id"),
        Index("ix_iec_event_delivery_profile", "institutional_profile_id"),
        Index("ix_iec_event_delivery_status", "status"),
        Index("ix_iec_event_delivery_workspace_status", "workspace_id", "status", "created_at"),
    )


class IECCoverageSnapshotModel(Base):
    __tablename__ = "iec_coverage_snapshots"

    snapshot_id = Column(String(128), primary_key=True)
    workspace_id = Column(Integer, nullable=False, index=True)
    institutional_profile_id = Column(String(128), nullable=False, index=True)
    request_id = Column(String(128), nullable=False, index=True)
    run_id = Column(String(128), nullable=True, index=True)
    scope_json = Column(JSON, nullable=False, default=dict)
    time_scope_json = Column(JSON, nullable=False, default=dict)
    items_json = Column(JSON, nullable=False, default=list)
    computed_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    version = Column(Integer, nullable=False, default=1)
    metadata_json = Column(JSON, nullable=False, default=dict)

    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "institutional_profile_id"],
            ["iec_institutional_profiles.workspace_id", "iec_institutional_profiles.institutional_profile_id"],
            ondelete="CASCADE",
            name="fk_iec_coverage_profile_workspace",
        ),
        UniqueConstraint("workspace_id", "institutional_profile_id", "snapshot_id", name="uq_iec_coverage_scope_snapshot"),
        Index("ix_iec_coverage_request", "workspace_id", "institutional_profile_id", "request_id", "computed_at"),
    )


class IECInstitutionalSystemConnectionModel(Base):
    """Reference-only connection profile for an institution-owned system.

    This stores connection/configuration metadata, never resolved credentials or
    acquired evidence payloads. The canonical source identity remains the PSC.
    """

    __tablename__ = "iec_institutional_system_connections"

    system_connection_id = Column(String(128), primary_key=True)
    workspace_id = Column(Integer, nullable=False, index=True)
    institutional_profile_id = Column(String(128), nullable=False, index=True)
    source_node_id = Column(String(128), nullable=False, index=True)
    psc_id = Column(String(128), nullable=False, index=True)
    system_key = Column(String(256), nullable=False)
    system_name = Column(String(256), nullable=False)
    vendor_name = Column(String(256), nullable=False)
    source_role = Column(String(64), nullable=False, index=True)
    environment = Column(String(64), nullable=False, default="PRODUCTION")
    transport_type = Column(String(64), nullable=False, default="HTTPS_JSON_API")
    base_url = Column(String(2048), nullable=False)
    health_path = Column(String(512), nullable=False, default="/health")
    capabilities_path = Column(String(512), nullable=False, default="/.well-known/ttl-capabilities")
    acquisition_path = Column(String(512), nullable=False, default="/api/v1/ttl/acquire")
    auth_mode = Column(String(64), nullable=False, default="NONE")
    credential_reference = Column(String(512), nullable=True)
    expected_schema_version = Column(String(256), nullable=True)
    declared_evidence_families_json = Column(JSON, nullable=False, default=list)
    declared_record_types_json = Column(JSON, nullable=False, default=list)
    declared_fields_json = Column(JSON, nullable=False, default=list)
    declared_source_metric_keys_json = Column(JSON, nullable=False, default=list)
    discovered_capabilities_json = Column(JSON, nullable=False, default=dict)
    state = Column(String(64), nullable=False, default="DECLARED", index=True)
    last_test_at = Column(DateTime(timezone=True), nullable=True)
    last_discovery_at = Column(DateTime(timezone=True), nullable=True)
    last_http_status = Column(Integer, nullable=True)
    last_error_code = Column(String(128), nullable=True)
    created_by = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)
    lifecycle_status = Column(String(24), nullable=False, default="ACTIVE", server_default="ACTIVE")
    decommissioned_at = Column(DateTime(timezone=True), nullable=True)
    decommissioned_by = Column(String(255), nullable=True)
    decommission_reason = Column(Text, nullable=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "institutional_profile_id"],
            ["iec_institutional_profiles.workspace_id", "iec_institutional_profiles.institutional_profile_id"],
            ondelete="CASCADE",
            name="fk_iec_inst_system_profile_workspace",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "institutional_profile_id", "source_node_id"],
            ["iec_source_nodes.workspace_id", "iec_source_nodes.institutional_profile_id", "iec_source_nodes.source_node_id"],
            ondelete="CASCADE",
            name="fk_iec_inst_system_source_node",
        ),
        UniqueConstraint("workspace_id", "institutional_profile_id", "system_key", name="uq_iec_inst_system_profile_key"),
        UniqueConstraint("workspace_id", "system_connection_id", name="uq_iec_inst_system_workspace_id"),
        CheckConstraint(
            "(lifecycle_status = 'ACTIVE' AND decommissioned_at IS NULL AND decommissioned_by IS NULL AND decommission_reason IS NULL) "
            "OR (lifecycle_status = 'DECOMMISSIONED' AND decommissioned_at IS NOT NULL AND decommissioned_by IS NOT NULL "
            "AND trim(decommissioned_by) <> '' AND decommission_reason IS NOT NULL AND length(trim(decommission_reason)) >= 3)",
            name="ck_iec_system_lifecycle_v2",
        ),
        Index("ix_iec_inst_system_workspace_profile_state", "workspace_id", "institutional_profile_id", "state"),
        Index("ix_iec_system_workspace_profile_lifecycle_v2", "workspace_id", "institutional_profile_id", "lifecycle_status"),
    )


class IECInstitutionalAcquisitionCheckpointModel(Base):
    """Durable pagination state only; never stores source records or plaintext cursors."""

    __tablename__ = "iec_institutional_acquisition_checkpoints"

    checkpoint_key = Column(String(64), primary_key=True)
    workspace_id = Column(Integer, nullable=False)
    institutional_profile_id = Column(String(128), nullable=False)
    source_node_id = Column(String(128), nullable=False)
    psc_id = Column(String(128), nullable=False)
    connection_id = Column(String(128), nullable=False)
    authorization_grant_ref = Column(String(128), nullable=False)
    request_id = Column(String(128), nullable=False)
    requirement_id = Column(String(128), nullable=False)
    dataset_key = Column(String(64), nullable=False)
    cursor_ciphertext = Column(Text, nullable=True)
    cursor_fingerprint = Column(String(64), nullable=True)
    seen_cursor_fingerprints_json = Column(JSON, nullable=False, default=list)
    # Canonical Registry references are retained here so a resumed run can report
    # all pages committed by earlier attempts without storing source evidence or
    # metric payloads in the checkpoint table.
    registered_evidence_refs_json = Column(JSON, nullable=False, default=list)
    registered_source_metric_refs_json = Column(JSON, nullable=False, default=list)
    pages_committed = Column(Integer, nullable=False, default=0)
    records_committed = Column(Integer, nullable=False, default=0)
    metrics_committed = Column(Integer, nullable=False, default=0)
    bytes_committed = Column(Integer, nullable=False, default=0)
    source_snapshot_id = Column(String(256), nullable=True)
    state = Column(String(32), nullable=False, default="IN_PROGRESS")
    lease_owner = Column(String(128), nullable=True)
    lease_expires_at = Column(DateTime(timezone=True), nullable=True)
    page_retry_count = Column(Integer, nullable=False, default=0)
    started_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    last_error_code = Column(String(128), nullable=True)
    version = Column(Integer, nullable=False, default=1)

    __table_args__ = (
        CheckConstraint(
            "state IN ('IN_PROGRESS', 'PARTIAL', 'COMPLETED', 'FAILED', 'EXPIRED')",
            name="ck_iec_checkpoint_state",
        ),
        CheckConstraint(
            "pages_committed >= 0 AND records_committed >= 0 AND metrics_committed >= 0 AND bytes_committed >= 0 AND page_retry_count >= 0",
            name="ck_iec_checkpoint_counters_nonnegative",
        ),
        CheckConstraint("version >= 1", name="ck_iec_checkpoint_version_positive"),
        Index("ix_iec_checkpoint_scope_state", "workspace_id", "institutional_profile_id", "state"),
        Index("ix_iec_checkpoint_lease", "state", "lease_expires_at"),
        Index("ix_iec_checkpoint_expiry", "expires_at"),
    )


__all__ = [
    "IECInstitutionalProfileModel",
    "IECSourceNodeModel",
    "IECSourceRelationshipModel",
    "IECAuthorizationGrantModel",
    "IECConnectionEventModel",
    "IECEventDeliveryOutboxModel",
    "IECCoverageSnapshotModel",
    "IECInstitutionalSystemConnectionModel",
    "IECInstitutionalAcquisitionCheckpointModel",
]
