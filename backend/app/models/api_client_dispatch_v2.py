"""SQLAlchemy mappings for the B2-07 V2 API-client and generic dispatch ledgers.

These mappings intentionally mirror the already-installed isolated-acceptance
schema. They do not create tables, issue credentials, activate clients, authorize
operations, or enable quota metering.
"""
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
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.core.db import Base


class TTLAPIClientV2(Base):
    __tablename__ = "ttl_api_clients_v2"

    api_client_id = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=False)
    client_name = Column(Text, nullable=False)
    client_status = Column(Text, nullable=False, server_default=text("'pending'::text"))
    client_purpose = Column(Text, nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    activated_at = Column(DateTime(timezone=True), nullable=True)
    suspended_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    client_metadata = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))

    __table_args__ = (
        UniqueConstraint("workspace_id", "api_client_id", name="uq_ttl_api_clients_workspace_identity_v2"),
        CheckConstraint("client_status IN ('pending','active','suspended','revoked')", name="ck_ttl_api_clients_status_v2"),
        CheckConstraint("length(btrim(client_name)) BETWEEN 1 AND 120", name="ck_ttl_api_clients_name_v2"),
        CheckConstraint("jsonb_typeof(client_metadata) = 'object'", name="ck_ttl_api_clients_metadata_object_v2"),
        CheckConstraint("client_status <> 'active' OR activated_at IS NOT NULL", name="ck_ttl_api_clients_active_timestamp_v2"),
        CheckConstraint("client_status <> 'suspended' OR suspended_at IS NOT NULL", name="ck_ttl_api_clients_suspended_timestamp_v2"),
        CheckConstraint("client_status <> 'revoked' OR revoked_at IS NOT NULL", name="ck_ttl_api_clients_revoked_timestamp_v2"),
        Index("ix_ttl_api_clients_workspace_status_v2", "workspace_id", "client_status", text("created_at DESC")),
    )


class TTLAPIClientEventV2(Base):
    __tablename__ = "ttl_api_client_events_v2"

    api_client_event_id = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    workspace_id = Column(Integer, nullable=False)
    api_client_id = Column(UUID(as_uuid=True), nullable=False)
    event_type = Column(Text, nullable=False)
    event_identity = Column(Text, nullable=False)
    actor_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    event_metadata = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    occurred_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))

    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "api_client_id"],
            ["ttl_api_clients_v2.workspace_id", "ttl_api_clients_v2.api_client_id"],
            ondelete="RESTRICT",
            name="ttl_api_client_events_v2_client_fkey",
        ),
        UniqueConstraint("workspace_id", "api_client_id", "event_identity", name="uq_ttl_api_client_event_workspace_identity_v2"),
        CheckConstraint("event_type IN ('registered','activated','suspended','reinstated','revoked','metadata_updated')", name="ck_ttl_api_client_event_type_v2"),
        CheckConstraint("length(btrim(event_identity)) BETWEEN 1 AND 200", name="ck_ttl_api_client_event_identity_v2"),
        CheckConstraint("jsonb_typeof(event_metadata) = 'object'", name="ck_ttl_api_client_event_metadata_object_v2"),
    )


class TTLAPIClientRequestLedgerV2(Base):
    __tablename__ = "ttl_api_client_request_ledger_v2"

    api_request_id = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    workspace_id = Column(Integer, nullable=False)
    api_client_id = Column(UUID(as_uuid=True), nullable=False)
    request_identity_kind = Column(Text, nullable=False)
    request_identity = Column(Text, nullable=False)
    request_body_sha256 = Column(CHAR(64), nullable=False)
    operation_key = Column(Text, nullable=False)
    route_key = Column(Text, nullable=False)
    http_method = Column(Text, nullable=False)
    request_status = Column(Text, nullable=False, server_default=text("'reserved'::text"))
    metering_status = Column(Text, nullable=False, server_default=text("'pending_catalogue'::text"))
    usage_reservation_id = Column(UUID(as_uuid=True), ForeignKey("ttl_usage_reservations_v2.usage_reservation_id", ondelete="RESTRICT"), nullable=True)
    usage_event_id = Column(UUID(as_uuid=True), ForeignKey("ttl_usage_events_v2.usage_event_id", ondelete="RESTRICT"), nullable=True)
    accepted_at = Column(DateTime(timezone=True), nullable=True)
    rejected_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    response_status_code = Column(Integer, nullable=True)
    result_reference = Column(Text, nullable=True)
    request_metadata = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))

    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "api_client_id"],
            ["ttl_api_clients_v2.workspace_id", "ttl_api_clients_v2.api_client_id"],
            ondelete="RESTRICT",
            name="ttl_api_client_request_ledger_client_fkey",
        ),
        UniqueConstraint("workspace_id", "api_client_id", "request_identity_kind", "request_identity", name="uq_ttl_api_request_workspace_identity_v2"),
        UniqueConstraint("workspace_id", "api_request_id", name="uq_ttl_api_request_workspace_id_v2"),
        CheckConstraint("request_identity_kind IN ('client_idempotency_key','server_request_id')", name="ck_ttl_api_request_identity_kind_v2"),
        CheckConstraint("length(btrim(request_identity)) BETWEEN 1 AND 200", name="ck_ttl_api_request_identity_v2"),
        CheckConstraint("request_body_sha256 ~ '^[0-9a-f]{64}$'", name="ck_ttl_api_request_body_hash_v2"),
        CheckConstraint("length(btrim(operation_key)) BETWEEN 1 AND 128", name="ck_ttl_api_request_operation_key_v2"),
        CheckConstraint("length(btrim(route_key)) BETWEEN 1 AND 200", name="ck_ttl_api_request_route_key_v2"),
        CheckConstraint("http_method IN ('GET','HEAD','POST','PUT','PATCH','DELETE','OPTIONS')", name="ck_ttl_api_request_method_v2"),
        CheckConstraint("request_status IN ('identified','reserved','accepted','processing','completed','failed_after_accept','rejected_pre_accept','released')", name="ck_ttl_api_request_status_v2"),
        CheckConstraint("metering_status IN ('pending_catalogue','reserved','committed','released','reconciliation_hold','not_billable')", name="ck_ttl_api_request_metering_status_v2"),
        CheckConstraint("metering_status <> 'pending_catalogue' OR (usage_reservation_id IS NULL AND usage_event_id IS NULL)", name="ck_ttl_api_request_pending_catalogue_v2"),
        CheckConstraint("metering_status <> 'reserved' OR usage_reservation_id IS NOT NULL", name="ck_ttl_api_request_metering_reservation_v2"),
        CheckConstraint("metering_status <> 'committed' OR usage_event_id IS NOT NULL", name="ck_ttl_api_request_metering_event_v2"),
        CheckConstraint("request_status <> 'reserved' OR (metering_status = 'reserved' AND usage_reservation_id IS NOT NULL)", name="ck_ttl_api_request_reserved_state_v2"),
        CheckConstraint("request_status NOT IN ('accepted','processing','completed','failed_after_accept') OR (metering_status = 'committed' AND usage_event_id IS NOT NULL)", name="ck_ttl_api_request_accepted_metered_v2"),
        CheckConstraint("request_status NOT IN ('accepted','processing','completed','failed_after_accept') OR accepted_at IS NOT NULL", name="ck_ttl_api_request_accepted_timestamp_v2"),
        CheckConstraint("request_status <> 'rejected_pre_accept' OR rejected_at IS NOT NULL", name="ck_ttl_api_request_rejected_timestamp_v2"),
        CheckConstraint("request_status NOT IN ('rejected_pre_accept','released') OR metering_status IN ('released','not_billable')", name="ck_ttl_api_request_rejected_released_v2"),
        CheckConstraint("response_status_code IS NULL OR response_status_code BETWEEN 100 AND 599", name="ck_ttl_api_request_response_code_v2"),
        CheckConstraint("jsonb_typeof(request_metadata) = 'object'", name="ck_ttl_api_request_metadata_object_v2"),
        Index("ix_ttl_api_client_request_ledger_workspace_created_v2", "workspace_id", text("created_at DESC")),
        Index("ix_ttl_api_client_request_ledger_client_created_v2", "workspace_id", "api_client_id", text("created_at DESC")),
    )


class TTLAPIClientRequestEventV2(Base):
    __tablename__ = "ttl_api_client_request_events_v2"

    api_request_event_id = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    workspace_id = Column(Integer, nullable=False)
    api_request_id = Column(UUID(as_uuid=True), nullable=False)
    event_type = Column(Text, nullable=False)
    event_identity = Column(Text, nullable=False)
    actor_type = Column(Text, nullable=False, server_default=text("'system'::text"))
    actor_reference = Column(Text, nullable=True)
    event_metadata = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    occurred_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))

    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "api_request_id"],
            ["ttl_api_client_request_ledger_v2.workspace_id", "ttl_api_client_request_ledger_v2.api_request_id"],
            ondelete="RESTRICT",
            name="ttl_api_client_request_events_v2_request_fkey",
        ),
        UniqueConstraint("workspace_id", "api_request_id", "event_identity", name="uq_ttl_api_request_event_identity_v2"),
        CheckConstraint("event_type IN ('identity_registered','reserved','accepted','rejected_pre_accept','released','processing','completed','failed_after_accept','replayed','conflicting_replay','meter_committed','reconciliation_required')", name="ck_ttl_api_request_event_type_v2"),
        CheckConstraint("length(btrim(event_identity)) BETWEEN 1 AND 200", name="ck_ttl_api_request_event_identity_v2"),
        CheckConstraint("actor_type IN ('client','user','system','worker')", name="ck_ttl_api_request_event_actor_type_v2"),
        CheckConstraint("jsonb_typeof(event_metadata) = 'object'", name="ck_ttl_api_request_event_metadata_object_v2"),
    )


class TTLExternalDispatchOutboxV2(Base):
    __tablename__ = "ttl_external_dispatch_outbox_v2"

    outbox_event_id = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=False)
    dispatch_family = Column(Text, nullable=False, server_default=text("'generic_provider'::text"))
    source_domain = Column(Text, nullable=False)
    operation_key = Column(Text, nullable=False)
    provider_key = Column(Text, nullable=False)
    provider_operation_key = Column(Text, nullable=False)
    source_reference = Column(Text, nullable=True)
    payload_sha256 = Column(CHAR(64), nullable=True)
    idempotency_key = Column(Text, nullable=False)
    dispatch_status = Column(Text, nullable=False, server_default=text("'pending'::text"))
    dispatch_metadata = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    ready_at = Column(DateTime(timezone=True), nullable=True)
    cancelled_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))

    __table_args__ = (
        UniqueConstraint("workspace_id", "outbox_event_id", name="uq_ttl_external_dispatch_workspace_identity_v2"),
        UniqueConstraint("workspace_id", "provider_key", "idempotency_key", name="uq_ttl_external_dispatch_idempotency_v2"),
        CheckConstraint("dispatch_family = 'generic_provider'", name="ck_ttl_external_dispatch_family_v2"),
        CheckConstraint("source_domain ~ '^[a-z][a-z0-9_.-]{0,79}$'", name="ck_ttl_external_dispatch_source_domain_v2"),
        CheckConstraint("operation_key ~ '^[a-z][a-z0-9_.-]{0,127}$'", name="ck_ttl_external_dispatch_operation_key_v2"),
        CheckConstraint("provider_key ~ '^[a-z][a-z0-9_.-]{0,79}$'", name="ck_ttl_external_dispatch_provider_key_v2"),
        CheckConstraint("length(btrim(provider_operation_key)) BETWEEN 1 AND 200", name="ck_ttl_external_dispatch_provider_operation_v2"),
        CheckConstraint("length(btrim(idempotency_key)) BETWEEN 1 AND 200", name="ck_ttl_external_dispatch_idempotency_key_v2"),
        CheckConstraint("payload_sha256 IS NULL OR payload_sha256 ~ '^[0-9a-f]{64}$'", name="ck_ttl_external_dispatch_payload_hash_v2"),
        CheckConstraint("dispatch_status IN ('pending','ready','dispatching','completed','cancelled_pre_dispatch','failed_pre_dispatch','reconciliation_required','dead_letter')", name="ck_ttl_external_dispatch_status_v2"),
        CheckConstraint("jsonb_typeof(dispatch_metadata) = 'object'", name="ck_ttl_external_dispatch_metadata_object_v2"),
        Index("ix_ttl_external_dispatch_outbox_status_v2", "dispatch_status", "ready_at", "created_at"),
        Index("ix_ttl_external_dispatch_outbox_workspace_status_v2", "workspace_id", "dispatch_status", text("created_at DESC")),
    )


class TTLExternalDispatchAttemptV2(Base):
    __tablename__ = "ttl_external_dispatch_attempts_v2"

    dispatch_attempt_id = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    workspace_id = Column(Integer, nullable=False)
    outbox_event_id = Column(UUID(as_uuid=True), nullable=False)
    attempt_number = Column(Integer, nullable=False)
    attempt_identity_key = Column(Text, nullable=True)
    attempt_status = Column(Text, nullable=False, server_default=text("'prepared'::text"))
    metering_status = Column(Text, nullable=False, server_default=text("'pending_catalogue'::text"))
    usage_reservation_id = Column(UUID(as_uuid=True), ForeignKey("ttl_usage_reservations_v2.usage_reservation_id", ondelete="RESTRICT"), nullable=True)
    usage_event_id = Column(UUID(as_uuid=True), ForeignKey("ttl_usage_events_v2.usage_event_id", ondelete="RESTRICT"), nullable=True)
    dispatch_started_at = Column(DateTime(timezone=True), nullable=True)
    provider_sent_at = Column(DateTime(timezone=True), nullable=True)
    response_received_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    provider_request_reference = Column(Text, nullable=True)
    provider_status_code = Column(Integer, nullable=True)
    transport_error_code = Column(Text, nullable=True)
    request_payload_sha256 = Column(CHAR(64), nullable=True)
    response_payload_sha256 = Column(CHAR(64), nullable=True)
    attempt_metadata = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))

    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "outbox_event_id"],
            ["ttl_external_dispatch_outbox_v2.workspace_id", "ttl_external_dispatch_outbox_v2.outbox_event_id"],
            ondelete="RESTRICT",
            name="ttl_external_dispatch_attempts_outbox_fkey",
        ),
        UniqueConstraint("workspace_id", "outbox_event_id", "attempt_number", name="uq_ttl_external_dispatch_attempt_scope_v2"),
        UniqueConstraint("workspace_id", "dispatch_attempt_id", name="uq_ttl_external_dispatch_attempt_workspace_id_v2"),
        CheckConstraint("attempt_number > 0", name="ck_ttl_external_dispatch_attempt_number_v2"),
        CheckConstraint("attempt_status IN ('prepared','dispatch_started','sent','sent_provider_error','unknown_after_send','failed_pre_dispatch','cancelled_pre_dispatch','reconciled_sent','reconciled_not_sent')", name="ck_ttl_external_dispatch_attempt_status_v2"),
        CheckConstraint("metering_status IN ('pending_catalogue','reserved','committed','released','reconciliation_hold','not_billable')", name="ck_ttl_external_dispatch_attempt_metering_status_v2"),
        CheckConstraint("metering_status <> 'pending_catalogue' OR (usage_reservation_id IS NULL AND usage_event_id IS NULL)", name="ck_ttl_external_dispatch_attempt_pending_catalogue_v2"),
        CheckConstraint("metering_status <> 'reserved' OR usage_reservation_id IS NOT NULL", name="ck_ttl_external_dispatch_attempt_reservation_v2"),
        CheckConstraint("attempt_status NOT IN ('dispatch_started','sent','sent_provider_error','unknown_after_send','reconciled_sent') OR (metering_status IN ('reserved','committed','reconciliation_hold') AND usage_reservation_id IS NOT NULL)", name="ck_ttl_external_dispatch_attempt_dispatch_reserved_v2"),
        CheckConstraint("metering_status <> 'committed' OR usage_event_id IS NOT NULL", name="ck_ttl_external_dispatch_attempt_usage_event_v2"),
        CheckConstraint("attempt_status NOT IN ('sent','sent_provider_error','reconciled_sent') OR (metering_status = 'committed' AND usage_event_id IS NOT NULL AND provider_sent_at IS NOT NULL)", name="ck_ttl_external_dispatch_attempt_sent_committed_v2"),
        CheckConstraint("attempt_status NOT IN ('sent','sent_provider_error','reconciled_sent') OR provider_sent_at IS NOT NULL", name="ck_ttl_external_dispatch_attempt_sent_timestamp_v2"),
        CheckConstraint("attempt_status <> 'unknown_after_send' OR (metering_status = 'reconciliation_hold' AND usage_reservation_id IS NOT NULL)", name="ck_ttl_external_dispatch_attempt_unknown_held_v2"),
        CheckConstraint("attempt_status <> 'unknown_after_send' OR dispatch_started_at IS NOT NULL", name="ck_ttl_external_dispatch_attempt_unknown_timestamp_v2"),
        CheckConstraint("metering_status <> 'reconciliation_hold' OR attempt_status = 'unknown_after_send'", name="ck_ttl_external_dispatch_attempt_reconciliation_v2"),
        CheckConstraint("metering_status <> 'released' OR attempt_status IN ('failed_pre_dispatch','cancelled_pre_dispatch','reconciled_not_sent')", name="ck_ttl_external_dispatch_attempt_release_v2"),
        CheckConstraint("provider_status_code IS NULL OR provider_status_code BETWEEN 100 AND 599", name="ck_ttl_external_dispatch_attempt_provider_code_v2"),
        CheckConstraint("transport_error_code IS NULL OR transport_error_code ~ '^[a-z0-9_.-]{1,80}$'", name="ck_ttl_external_dispatch_attempt_transport_error_v2"),
        CheckConstraint("request_payload_sha256 IS NULL OR request_payload_sha256 ~ '^[0-9a-f]{64}$'", name="ck_ttl_external_dispatch_attempt_request_hash_v2"),
        CheckConstraint("response_payload_sha256 IS NULL OR response_payload_sha256 ~ '^[0-9a-f]{64}$'", name="ck_ttl_external_dispatch_attempt_response_hash_v2"),
        CheckConstraint("jsonb_typeof(attempt_metadata) = 'object'", name="ck_ttl_external_dispatch_attempt_metadata_object_v2"),
        Index("ix_ttl_external_dispatch_attempts_outbox_v2", "workspace_id", "outbox_event_id", text("attempt_number DESC")),
        Index("ix_ttl_external_dispatch_attempts_status_v2", "attempt_status", "created_at"),
        Index("uq_ttl_external_dispatch_attempt_identity_v2", "attempt_identity_key", unique=True),
    )


class TTLExternalDispatchAttemptEventV2(Base):
    __tablename__ = "ttl_external_dispatch_attempt_events_v2"

    dispatch_attempt_event_id = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    workspace_id = Column(Integer, nullable=False)
    dispatch_attempt_id = Column(UUID(as_uuid=True), nullable=False)
    event_type = Column(Text, nullable=False)
    event_identity = Column(Text, nullable=False)
    reconciliation_outcome = Column(Text, nullable=True)
    evidence_reference = Column(Text, nullable=True)
    actor_type = Column(Text, nullable=False, server_default=text("'worker'::text"))
    actor_reference = Column(Text, nullable=True)
    event_metadata = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    occurred_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))

    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "dispatch_attempt_id"],
            ["ttl_external_dispatch_attempts_v2.workspace_id", "ttl_external_dispatch_attempts_v2.dispatch_attempt_id"],
            ondelete="RESTRICT",
            name="ttl_external_dispatch_attempt_events_attempt_fkey",
        ),
        UniqueConstraint("workspace_id", "dispatch_attempt_id", "event_identity", name="uq_ttl_external_dispatch_attempt_event_identity_v2"),
        CheckConstraint("event_type IN ('prepared','dispatch_started','sent','sent_provider_error','unknown_after_send','failed_pre_dispatch','cancelled_pre_dispatch','reconciled_sent','reconciled_not_sent')", name="ck_ttl_external_dispatch_attempt_event_type_v2"),
        CheckConstraint("length(btrim(event_identity)) BETWEEN 1 AND 200", name="ck_ttl_external_dispatch_attempt_event_identity_v2"),
        CheckConstraint("actor_type IN ('client','user','system','worker')", name="ck_ttl_external_dispatch_attempt_event_actor_v2"),
        CheckConstraint("((event_type IN ('reconciled_sent','reconciled_not_sent') AND reconciliation_outcome IN ('confirmed_sent','confirmed_not_sent')) OR (event_type NOT IN ('reconciled_sent','reconciled_not_sent') AND reconciliation_outcome IS NULL))", name="ck_ttl_external_dispatch_reconciliation_outcome_v2"),
        CheckConstraint("jsonb_typeof(event_metadata) = 'object'", name="ck_ttl_external_dispatch_attempt_event_metadata_object_v2"),
        Index("ix_ttl_external_dispatch_attempt_events_attempt_v2", "workspace_id", "dispatch_attempt_id", "occurred_at"),
    )


__all__ = [
    "TTLAPIClientV2",
    "TTLAPIClientEventV2",
    "TTLAPIClientRequestLedgerV2",
    "TTLAPIClientRequestEventV2",
    "TTLExternalDispatchOutboxV2",
    "TTLExternalDispatchAttemptV2",
    "TTLExternalDispatchAttemptEventV2",
]
