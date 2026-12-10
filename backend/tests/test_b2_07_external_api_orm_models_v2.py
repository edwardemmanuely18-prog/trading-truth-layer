"""Metadata-only parity checks for the preinstalled B2-07 V2 tables.

These tests do not connect to PostgreSQL or create/alter tables.
"""
from __future__ import annotations

from sqlalchemy import ForeignKeyConstraint, UniqueConstraint

from app.core.db import Base
from app.models.api_client_dispatch_v2 import (
    TTLAPIClientEventV2,
    TTLAPIClientRequestEventV2,
    TTLAPIClientRequestLedgerV2,
    TTLAPIClientV2,
    TTLExternalDispatchAttemptEventV2,
    TTLExternalDispatchAttemptV2,
    TTLExternalDispatchOutboxV2,
)


def test_b207_orm_registers_exactly_the_seven_existing_tables() -> None:
    expected = {
        "ttl_api_clients_v2",
        "ttl_api_client_events_v2",
        "ttl_api_client_request_ledger_v2",
        "ttl_api_client_request_events_v2",
        "ttl_external_dispatch_outbox_v2",
        "ttl_external_dispatch_attempts_v2",
        "ttl_external_dispatch_attempt_events_v2",
    }
    actual = {name for name in Base.metadata.tables if name in expected}
    assert actual == expected


def test_b207_models_have_expected_columns_primary_keys_and_nullability() -> None:
    expectations = {
        TTLAPIClientV2: {
            "columns": {"api_client_id", "workspace_id", "client_status", "created_by_user_id"},
            "not_null": {"api_client_id", "workspace_id", "client_name", "client_status", "client_metadata", "created_at", "updated_at"},
        },
        TTLAPIClientEventV2: {
            "columns": {"api_client_event_id", "workspace_id", "api_client_id", "event_identity"},
            "not_null": {"api_client_event_id", "workspace_id", "api_client_id", "event_type", "event_identity", "event_metadata", "occurred_at"},
        },
        TTLAPIClientRequestLedgerV2: {
            "columns": {"api_request_id", "workspace_id", "api_client_id", "request_body_sha256", "usage_reservation_id", "usage_event_id"},
            "not_null": {"api_request_id", "workspace_id", "api_client_id", "request_identity_kind", "request_identity", "request_body_sha256", "operation_key", "route_key", "http_method", "request_status", "metering_status", "request_metadata", "created_at", "updated_at"},
        },
        TTLAPIClientRequestEventV2: {
            "columns": {"api_request_event_id", "workspace_id", "api_request_id", "event_identity"},
            "not_null": {"api_request_event_id", "workspace_id", "api_request_id", "event_type", "event_identity", "actor_type", "event_metadata", "occurred_at"},
        },
        TTLExternalDispatchOutboxV2: {
            "columns": {"outbox_event_id", "workspace_id", "dispatch_family", "idempotency_key"},
            "not_null": {"outbox_event_id", "workspace_id", "dispatch_family", "source_domain", "operation_key", "provider_key", "provider_operation_key", "idempotency_key", "dispatch_status", "dispatch_metadata", "created_at", "updated_at"},
        },
        TTLExternalDispatchAttemptV2: {
            "columns": {"dispatch_attempt_id", "workspace_id", "outbox_event_id", "attempt_number", "usage_reservation_id", "usage_event_id"},
            "not_null": {"dispatch_attempt_id", "workspace_id", "outbox_event_id", "attempt_number", "attempt_status", "metering_status", "attempt_metadata", "created_at", "updated_at"},
        },
        TTLExternalDispatchAttemptEventV2: {
            "columns": {"dispatch_attempt_event_id", "workspace_id", "dispatch_attempt_id", "reconciliation_outcome"},
            "not_null": {"dispatch_attempt_event_id", "workspace_id", "dispatch_attempt_id", "event_type", "event_identity", "actor_type", "event_metadata", "occurred_at"},
        },
    }
    for model, expected in expectations.items():
        table = model.__table__
        assert expected["columns"].issubset(set(table.columns.keys()))
        assert len(table.primary_key.columns) == 1
        for column_name in expected["not_null"]:
            assert table.columns[column_name].nullable is False, (table.name, column_name)


def test_b207_ledgers_have_workspace_scoped_composite_foreign_keys() -> None:
    composite_targets = {
        TTLAPIClientEventV2: ("workspace_id", "api_client_id"),
        TTLAPIClientRequestLedgerV2: ("workspace_id", "api_client_id"),
        TTLAPIClientRequestEventV2: ("workspace_id", "api_request_id"),
        TTLExternalDispatchAttemptV2: ("workspace_id", "outbox_event_id"),
        TTLExternalDispatchAttemptEventV2: ("workspace_id", "dispatch_attempt_id"),
    }
    for model, columns in composite_targets.items():
        constraints = [c for c in model.__table__.constraints if isinstance(c, ForeignKeyConstraint)]
        assert any(tuple(element.parent.name for element in fk.elements) == columns for fk in constraints), model.__tablename__


def test_b207_event_models_expose_immutable_event_identity_fields() -> None:
    event_models = (
        TTLAPIClientEventV2,
        TTLAPIClientRequestEventV2,
        TTLExternalDispatchAttemptEventV2,
    )
    for model in event_models:
        table = model.__table__
        assert {"event_type", "event_identity", "occurred_at", "event_metadata"}.issubset(table.columns.keys())
        assert any(
            isinstance(constraint, UniqueConstraint)
            and "event_identity" in {column.name for column in constraint.columns}
            for constraint in table.constraints
        )
