from __future__ import annotations

from sqlalchemy import (
    CHAR,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.core.db import Base


class TTLAPIClientCredentialV2(Base):
    """One-time-issued API credential verifier; plaintext is never persisted."""

    __tablename__ = "ttl_api_client_credentials_v2"

    credential_id = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    workspace_id = Column(Integer, nullable=False)
    api_client_id = Column(UUID(as_uuid=True), nullable=False)
    credential_prefix = Column(Text, nullable=False)
    credential_hash = Column(CHAR(64), nullable=False)
    credential_status = Column(Text, nullable=False, server_default=text("'active'::text"))
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    expires_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    revoked_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    revocation_reason = Column(Text, nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))

    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "api_client_id"],
            ["ttl_api_clients_v2.workspace_id", "ttl_api_clients_v2.api_client_id"],
            ondelete="RESTRICT",
            name="ttl_api_client_credentials_client_fkey_v2",
        ),
        UniqueConstraint("credential_hash", name="uq_ttl_api_client_credentials_hash_v2"),
        UniqueConstraint("workspace_id", "credential_id", name="uq_ttl_api_client_credentials_workspace_id_v2"),
        CheckConstraint("length(btrim(credential_prefix)) BETWEEN 8 AND 48", name="ck_ttl_api_client_credential_prefix_v2"),
        CheckConstraint("credential_hash ~ '^[0-9a-f]{64}$'", name="ck_ttl_api_client_credential_hash_v2"),
        CheckConstraint("credential_status IN ('active','revoked')", name="ck_ttl_api_client_credential_status_v2"),
        CheckConstraint("expires_at IS NULL OR expires_at > created_at", name="ck_ttl_api_client_credential_expiry_v2"),
        CheckConstraint("credential_status <> 'revoked' OR (revoked_at IS NOT NULL AND revoked_by_user_id IS NOT NULL)", name="ck_ttl_api_client_credential_revoked_v2"),
        CheckConstraint("credential_status <> 'active' OR (revoked_at IS NULL AND revoked_by_user_id IS NULL)", name="ck_ttl_api_client_credential_active_v2"),
        Index("ix_ttl_api_client_credentials_workspace_client_status_v2", "workspace_id", "api_client_id", "credential_status", text("created_at DESC")),
        Index("ix_ttl_api_client_credentials_prefix_v2", "credential_prefix"),
    )


class TTLAPIClientCredentialEventV2(Base):
    """Append-only issuance, rotation and revocation evidence for API credentials."""

    __tablename__ = "ttl_api_client_credential_events_v2"

    credential_event_id = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    workspace_id = Column(Integer, nullable=False)
    credential_id = Column(UUID(as_uuid=True), nullable=False)
    event_type = Column(Text, nullable=False)
    event_identity = Column(Text, nullable=False)
    actor_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    event_metadata = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    occurred_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))

    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "credential_id"],
            ["ttl_api_client_credentials_v2.workspace_id", "ttl_api_client_credentials_v2.credential_id"],
            ondelete="RESTRICT",
            name="ttl_api_client_credential_events_credential_fkey_v2",
        ),
        UniqueConstraint("workspace_id", "credential_id", "event_identity", name="uq_ttl_api_client_credential_event_identity_v2"),
        CheckConstraint("event_type IN ('issued','rotated','revoked')", name="ck_ttl_api_client_credential_event_type_v2"),
        CheckConstraint("length(btrim(event_identity)) BETWEEN 1 AND 200", name="ck_ttl_api_client_credential_event_identity_v2"),
        CheckConstraint("jsonb_typeof(event_metadata) = 'object'", name="ck_ttl_api_client_credential_event_metadata_v2"),
        Index("ix_ttl_api_client_credential_events_workspace_credential_v2", "workspace_id", "credential_id", "occurred_at"),
    )


__all__ = ["TTLAPIClientCredentialV2", "TTLAPIClientCredentialEventV2"]
