"""Durable Provider Enrollment and connector control-plane records.

These rows model enrollment and authorization independently from the canonical
ProviderConnection record. Secret values are never stored here; OAuth grants
reference the existing encrypted credential vault, and connector private keys
remain on customer devices.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Column,
    DateTime,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.core.db import Base

JSON_TYPE = JSON().with_variant(JSONB(), "postgresql")


class ProviderEnrollmentModel(Base):
    __tablename__ = "provider_enrollments"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "idempotency_key",
            name="uq_provider_enrollments_workspace_idempotency",
        ),
        Index(
            "ix_provider_enrollments_workspace_status_expiry",
            "workspace_id", "status", "expires_at",
        ),
    )

    id = Column(String(36), primary_key=True)
    workspace_id = Column(Integer, nullable=False, index=True)
    created_by_user_id = Column(Integer, nullable=False, index=True)
    provider_key = Column(String(64), nullable=False, index=True)
    authorization_method = Column(String(32), nullable=False)
    status = Column(String(40), nullable=False, default="created", index=True)
    connection_name = Column(String(160), nullable=False)
    synchronization_profile = Column(String(64), nullable=False)
    requested_evidence_categories = Column(JSON_TYPE, nullable=False, default=list)
    idempotency_key = Column(String(128), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
    selected_snapshot_id = Column(String(36), nullable=True)
    selected_snapshot_revision = Column(String(64), nullable=True)
    selected_account_ref = Column(String(96), nullable=True)
    terminal_reason_code = Column(String(64), nullable=True)
    metadata_json = Column(JSON_TYPE, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    updated_at = Column(
        DateTime(timezone=True), nullable=False,
        default=datetime.utcnow, onupdate=datetime.utcnow,
    )


class ProviderAuthorizationModel(Base):
    __tablename__ = "provider_authorizations"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "enrollment_id",
            name="uq_provider_authorizations_workspace_enrollment",
        ),
        Index(
            "ix_provider_authorizations_workspace_provider_status",
            "workspace_id", "provider_key", "status",
        ),
    )

    id = Column(String(36), primary_key=True)
    workspace_id = Column(Integer, nullable=False, index=True)
    enrollment_id = Column(String(36), nullable=False, index=True)
    provider_key = Column(String(64), nullable=False, index=True)
    provider_subject_ref_hash = Column(String(64), nullable=True)
    scopes = Column(JSON_TYPE, nullable=False, default=list)
    credential_vault_ref = Column(String(256), nullable=True)
    credential_ciphertext = Column(Text, nullable=True)
    state_hash = Column(String(64), nullable=True, index=True)
    authorization_context_json = Column(JSON_TYPE, nullable=False, default=dict)
    status = Column(String(32), nullable=False, default="pending", index=True)
    expires_at = Column(DateTime(timezone=True), nullable=True, index=True)
    authorized_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    updated_at = Column(
        DateTime(timezone=True), nullable=False,
        default=datetime.utcnow, onupdate=datetime.utcnow,
    )


class ProviderConnectorModel(Base):
    __tablename__ = "provider_connectors"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "public_key_fingerprint",
            name="uq_provider_connectors_workspace_key_fingerprint",
        ),
        UniqueConstraint(
            "credential_token_hash",
            name="uq_provider_connectors_credential_token_hash",
        ),
        Index(
            "ix_provider_connectors_workspace_provider_status",
            "workspace_id", "provider_key", "status",
        ),
    )

    id = Column(String(36), primary_key=True)
    workspace_id = Column(Integer, nullable=False, index=True)
    enrollment_id = Column(String(36), nullable=False, index=True)
    provider_key = Column(String(64), nullable=False, index=True)
    public_key = Column(Text, nullable=False)
    public_key_fingerprint = Column(String(64), nullable=False)
    software_name = Column(String(96), nullable=False)
    software_version = Column(String(64), nullable=False)
    device_label = Column(String(128), nullable=False)
    status = Column(String(32), nullable=False, default="pending", index=True)
    pairing_challenge_hash = Column(String(64), nullable=True)
    pairing_expires_at = Column(DateTime(timezone=True), nullable=True)
    credential_token_hash = Column(String(64), nullable=True)
    credential_issued_at = Column(DateTime(timezone=True), nullable=True)
    credential_expires_at = Column(DateTime(timezone=True), nullable=True)
    paired_at = Column(DateTime(timezone=True), nullable=True)
    last_seen_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    revocation_reason = Column(String(96), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    updated_at = Column(
        DateTime(timezone=True), nullable=False,
        default=datetime.utcnow, onupdate=datetime.utcnow,
    )


class ProviderAccountDiscoverySnapshotModel(Base):
    __tablename__ = "provider_account_discovery_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "enrollment_id", "revision",
            name="uq_provider_account_snapshots_workspace_enrollment_revision",
        ),
        Index(
            "ix_provider_account_snapshots_workspace_enrollment_observed",
            "workspace_id", "enrollment_id", "observed_at",
        ),
    )

    id = Column(String(36), primary_key=True)
    workspace_id = Column(Integer, nullable=False, index=True)
    enrollment_id = Column(String(36), nullable=False, index=True)
    connector_id = Column(String(36), nullable=True, index=True)
    authorization_id = Column(String(36), nullable=True, index=True)
    provider_key = Column(String(64), nullable=False, index=True)
    revision = Column(String(64), nullable=False)
    snapshot_sha256 = Column(String(64), nullable=False)
    accounts_json = Column(JSON_TYPE, nullable=False, default=list)
    observed_at = Column(DateTime(timezone=True), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)


class ProviderConnectionAccountBindingModel(Base):
    __tablename__ = "provider_connection_account_bindings"
    __table_args__ = (
        UniqueConstraint(
            "provider_connection_id",
            name="uq_provider_connection_account_bindings_connection",
        ),
        UniqueConstraint(
            "workspace_id", "enrollment_id",
            name="uq_provider_connection_account_bindings_workspace_enrollment",
        ),
        Index(
            "ix_provider_connection_account_bindings_workspace_account_ref",
            "workspace_id", "account_ref",
        ),
    )

    id = Column(String(36), primary_key=True)
    workspace_id = Column(Integer, nullable=False, index=True)
    provider_connection_id = Column(String(128), nullable=False, index=True)
    enrollment_id = Column(String(36), nullable=False, index=True)
    authorization_id = Column(String(36), nullable=True, index=True)
    connector_id = Column(String(36), nullable=True, index=True)
    snapshot_id = Column(String(36), nullable=False, index=True)
    account_ref = Column(String(96), nullable=False)
    account_identity_ciphertext = Column(Text, nullable=True)
    account_projection_json = Column(JSON_TYPE, nullable=False, default=dict)
    approved_by_user_id = Column(Integer, nullable=False)
    approved_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)


class ProviderConnectorCommandModel(Base):
    __tablename__ = "provider_connector_commands"
    __table_args__ = (
        UniqueConstraint(
            "connector_id", "idempotency_key",
            name="uq_provider_connector_commands_connector_idempotency",
        ),
        Index(
            "ix_provider_connector_commands_workspace_status_expiry",
            "workspace_id", "status", "expires_at",
        ),
        Index(
            "ix_provider_connector_commands_connector_status_created",
            "connector_id", "status", "created_at",
        ),
    )

    id = Column(String(36), primary_key=True)
    workspace_id = Column(Integer, nullable=False, index=True)
    connector_id = Column(String(36), nullable=False, index=True)
    provider_key = Column(String(64), nullable=False, index=True)
    account_ref = Column(String(96), nullable=True, index=True)
    command_type = Column(String(48), nullable=False)
    idempotency_key = Column(String(128), nullable=False)
    payload_json = Column(JSON_TYPE, nullable=False, default=dict)
    response_json = Column(JSON_TYPE, nullable=True)
    status = Column(String(32), nullable=False, default="queued", index=True)
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
    claimed_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    updated_at = Column(
        DateTime(timezone=True), nullable=False,
        default=datetime.utcnow, onupdate=datetime.utcnow,
    )


__all__ = [
    "ProviderEnrollmentModel",
    "ProviderAuthorizationModel",
    "ProviderConnectorModel",
    "ProviderAccountDiscoverySnapshotModel",
    "ProviderConnectionAccountBindingModel",
    "ProviderConnectorCommandModel",
]
