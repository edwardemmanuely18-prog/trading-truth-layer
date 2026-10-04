from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy import JSON
from sqlalchemy import BigInteger

from app.core.db import Base


class ProviderSourceContextModel(Base):
    __tablename__ = "provider_source_contexts"

    psc_id = Column(String(128), primary_key=True)
    workspace_id = Column(Integer, nullable=False, index=True)
    source_key = Column(String(512), nullable=False)
    provider_id = Column(String(128), nullable=False, index=True)
    provider_name = Column(String(255), nullable=False)
    vendor = Column(String(255), nullable=False)
    system_name = Column(String(255), nullable=False)
    environment = Column(String(64), nullable=False, index=True)
    source_type = Column(String(64), nullable=False, default="PROVIDER_BACKED")
    external_source_reference = Column(String(512), nullable=True)
    provider_version = Column(String(255), nullable=True)
    schema_identity = Column(String(255), nullable=True)
    source_role = Column(String(64), nullable=False, index=True)
    state = Column(String(64), nullable=False, default="DRAFT", index=True)
    current_version = Column(Integer, nullable=False, default=1)
    scope_json = Column(JSON, nullable=False, default=dict)
    representation_json = Column(JSON, nullable=False, default=dict)
    authority_json = Column(JSON, nullable=False, default=dict)
    provenance_json = Column(JSON, nullable=False, default=dict)
    health_json = Column(JSON, nullable=False, default=dict)
    created_by = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    archived_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("workspace_id", "source_key", name="uq_psc_workspace_source_key"),
        Index("ix_psc_workspace_state", "workspace_id", "state"),
        Index("ix_psc_workspace_provider", "workspace_id", "provider_id"),
    )


AutoBigInteger = BigInteger().with_variant(Integer, "sqlite")


class ProviderSourceContextVersionModel(Base):
    __tablename__ = "provider_source_context_versions"

    id = Column(AutoBigInteger, primary_key=True, autoincrement=True)
    psc_id = Column(String(128), nullable=False, index=True)
    workspace_id = Column(Integer, nullable=False, index=True)
    version_number = Column(Integer, nullable=False)
    snapshot_hash = Column(String(64), nullable=False, index=True)
    snapshot_json = Column(JSON, nullable=False)
    change_type = Column(String(64), nullable=False)
    change_reason = Column(Text, nullable=True)
    effective_at = Column(DateTime(timezone=True), nullable=False)
    actor_type = Column(String(64), nullable=False)
    actor_id = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        UniqueConstraint("psc_id", "version_number", name="uq_psc_version_number"),
        Index("ix_psc_version_workspace_created", "workspace_id", "created_at"),
    )


class ProviderSourceContextEventModel(Base):
    __tablename__ = "provider_source_context_events"

    id = Column(AutoBigInteger, primary_key=True, autoincrement=True)
    event_id = Column(String(128), nullable=False, unique=True, index=True)
    workspace_id = Column(Integer, nullable=False, index=True)
    psc_id = Column(String(128), nullable=False, index=True)
    event_type = Column(String(128), nullable=False, index=True)
    old_state = Column(String(64), nullable=True)
    new_state = Column(String(64), nullable=True)
    before_hash = Column(String(64), nullable=True)
    after_hash = Column(String(64), nullable=True)
    actor_type = Column(String(64), nullable=False)
    actor_id = Column(String(255), nullable=True)
    reason = Column(Text, nullable=True)
    metadata_json = Column(JSON, nullable=False, default=dict)
    occurred_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), index=True)

    __table_args__ = (
        Index("ix_psc_event_workspace_occurred", "workspace_id", "occurred_at"),
        Index("ix_psc_event_psc_occurred", "psc_id", "occurred_at"),
    )


class ProviderSourceConnectionBindingModel(Base):
    __tablename__ = "provider_source_connection_bindings"

    binding_id = Column(String(128), primary_key=True)
    workspace_id = Column(Integer, nullable=False, index=True)
    psc_id = Column(String(128), nullable=False, index=True)
    provider_connection_id = Column(String(255), nullable=False, index=True)
    binding_role = Column(String(32), nullable=False, default="PRIMARY")
    state = Column(String(32), nullable=False, default="ACTIVE", index=True)
    credential_reference = Column(String(512), nullable=True)
    effective_from = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    effective_to = Column(DateTime(timezone=True), nullable=True)
    authorization_json = Column(JSON, nullable=False, default=dict)
    notes = Column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("psc_id", "provider_connection_id", name="uq_psc_connection_binding"),
        Index("ix_psc_binding_workspace_state", "workspace_id", "state"),
    )


class ProviderCapabilityModel(Base):
    __tablename__ = "provider_source_capabilities"

    capability_id = Column(AutoBigInteger, primary_key=True, autoincrement=True)
    workspace_id = Column(Integer, nullable=False, index=True)
    psc_id = Column(String(128), nullable=False, index=True)
    capability_key = Column(String(255), nullable=False)
    evidence_domain = Column(String(128), nullable=False, index=True)
    record_types_json = Column(JSON, nullable=False, default=list)
    fields_json = Column(JSON, nullable=False, default=list)
    acquisition_engines_json = Column(JSON, nullable=False, default=list)
    supported_operations_json = Column(JSON, nullable=False, default=list)
    historical_coverage_json = Column(JSON, nullable=False, default=dict)
    state = Column(String(64), nullable=False, index=True)
    discovered_at = Column(DateTime(timezone=True), nullable=True)
    effective_from = Column(DateTime(timezone=True), nullable=True)
    effective_to = Column(DateTime(timezone=True), nullable=True)
    evidence_basis = Column(Text, nullable=True)
    notes = Column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("psc_id", "capability_key", name="uq_psc_capability_key"),
        Index("ix_psc_cap_workspace_domain", "workspace_id", "evidence_domain"),
    )


class ProviderEvidenceProfileModel(Base):
    __tablename__ = "provider_evidence_profiles"

    profile_id = Column(String(128), primary_key=True)
    workspace_id = Column(Integer, nullable=False, index=True)
    psc_id = Column(String(128), nullable=False, index=True)
    report_family = Column(String(128), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    source_format = Column(String(64), nullable=True)
    expected_fields_json = Column(JSON, nullable=False, default=list)
    native_identifiers_json = Column(JSON, nullable=False, default=list)
    schema_identity = Column(String(255), nullable=True)
    fingerprints_json = Column(JSON, nullable=False, default=dict)
    coverage_rules_json = Column(JSON, nullable=False, default=dict)
    acquisition_methods_json = Column(JSON, nullable=False, default=list)
    active = Column(Boolean, nullable=False, default=True, index=True)
    effective_from = Column(DateTime(timezone=True), nullable=True)
    effective_to = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        UniqueConstraint("psc_id", "report_family", "version", name="uq_psc_profile_family_version"),
    )


__all__ = [
    "ProviderSourceContextModel",
    "ProviderSourceContextVersionModel",
    "ProviderSourceContextEventModel",
    "ProviderSourceConnectionBindingModel",
    "ProviderCapabilityModel",
    "ProviderEvidenceProfileModel",
]
