"""Offline contract tests for B2-07.1 generic provider dispatch preparation."""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

import pytest

from app.services.api_clients_v2 import provider_dispatch as dispatch


class _Mappings:
    def __init__(self, row):
        self._row = row

    def first(self):
        return self._row


class _Result:
    def __init__(self, row=None):
        self._row = row

    def mappings(self):
        return _Mappings(self._row)


class _FakeDB:
    def __init__(self, responses=None):
        self.responses = dict(responses or {})
        self.calls = []
        self.commit_calls = 0
        self.rollback_calls = 0

    def execute(self, statement, params=None):
        sql = str(statement)
        marker = next(
            (part for part in (
                "lock_identity",
                "load_dispatch",
                "insert_dispatch",
                "load_latest_attempt",
                "insert_attempt_event",
                "insert_attempt",
                "load_prepared_event",
            ) if f"b2_07_external_dispatch:{part}" in sql),
            "unmarked",
        )
        self.calls.append((marker, dict(params or {})))
        if marker not in self.responses:
            return _Result(None)
        return _Result(self.responses[marker])

    def commit(self):
        self.commit_calls += 1

    def rollback(self):
        self.rollback_calls += 1


WORKSPACE_CONTEXT = {"workspace_id": 31, "api_client_id": "11111111-1111-4111-8111-111111111111", "user_id": None}
OUTBOX_ID = "22222222-2222-4222-8222-222222222222"
ATTEMPT_ID = "33333333-3333-4333-8333-333333333333"
EVENT_ID = "44444444-4444-4444-8444-444444444444"


def _kwargs():
    return {
        "workspace_id": 31,
        "source_domain": "institutional_iec",
        "operation_key": "general_acquisition.create",
        "provider_key": "institutional_source_abc",
        "provider_operation_key": "acquire_evidence_page",
        "idempotency_key": "iec-page-key-0001",
        "source_reference": "source-connection-17",
        "payload_sha256": "a" * 64,
        "dispatch_metadata": {"api_request_id": "55555555-5555-4555-8555-555555555555", "page_number": 1},
        "attempt_metadata": {"transport": "institutional_https_json_v1"},
        "occurred_at": datetime(2026, 12, 3, 6, 0, tzinfo=timezone.utc),
    }


def _new_dispatch_responses():
    return {
        "load_dispatch": None,
        "insert_dispatch": {
            "outbox_event_id": OUTBOX_ID,
            "workspace_id": 31,
            "dispatch_status": "pending",
        },
        "insert_attempt": {
            "dispatch_attempt_id": ATTEMPT_ID,
            "workspace_id": 31,
            "outbox_event_id": OUTBOX_ID,
            "attempt_number": 1,
            "attempt_status": "prepared",
            "metering_status": "pending_catalogue",
        },
        "insert_attempt_event": {"dispatch_attempt_event_id": EVENT_ID},
    }


def test_prepare_provider_dispatch_creates_outbox_attempt_and_prepared_event(monkeypatch):
    db = _FakeDB(_new_dispatch_responses())
    monkeypatch.setattr(dispatch, "context_values", lambda _db: WORKSPACE_CONTEXT)
    generated_ids = iter((UUID(OUTBOX_ID), UUID(ATTEMPT_ID), UUID(EVENT_ID)))
    monkeypatch.setattr(dispatch, "uuid4", lambda: next(generated_ids))

    result = dispatch.prepare_provider_dispatch(db, **_kwargs())

    assert result.workspace_id == 31
    assert result.outbox_event_id == OUTBOX_ID
    assert result.dispatch_status == "pending"
    assert result.dispatch_idempotent_replay is False
    assert result.dispatch_attempt_id == ATTEMPT_ID
    assert result.attempt_number == 1
    assert result.attempt_status == "prepared"
    assert result.metering_status == "pending_catalogue"
    assert result.attempt_idempotent_replay is False
    assert [marker for marker, _ in db.calls] == [
        "lock_identity", "load_dispatch", "insert_dispatch", "insert_attempt", "insert_attempt_event"
    ]
    event_params = db.calls[-1][1]
    assert event_params["actor_type"] == "client"
    assert event_params["actor_reference"] == WORKSPACE_CONTEXT["api_client_id"]
    assert event_params["event_identity"] == f"{ATTEMPT_ID}:prepared"
    assert db.commit_calls == 0
    assert db.rollback_calls == 0


def test_prepare_provider_dispatch_replay_returns_latest_attempt_without_writes(monkeypatch):
    metadata = _kwargs()["dispatch_metadata"]
    existing_outbox = {
        "outbox_event_id": OUTBOX_ID,
        "workspace_id": 31,
        "dispatch_family": "generic_provider",
        "source_domain": "institutional_iec",
        "operation_key": "general_acquisition.create",
        "provider_key": "institutional_source_abc",
        "provider_operation_key": "acquire_evidence_page",
        "source_reference": "source-connection-17",
        "payload_sha256": "a" * 64,
        "idempotency_key": "iec-page-key-0001",
        "dispatch_status": "dispatching",
        "dispatch_metadata": metadata,
    }
    db = _FakeDB({
        "load_dispatch": existing_outbox,
        "load_latest_attempt": {
            "dispatch_attempt_id": ATTEMPT_ID,
            "workspace_id": 31,
            "outbox_event_id": OUTBOX_ID,
            "attempt_number": 2,
            "attempt_status": "dispatch_started",
            "metering_status": "reserved",
        },
        "load_prepared_event": {
            "dispatch_attempt_event_id": EVENT_ID,
            "event_type": "prepared",
            "event_identity": f"{ATTEMPT_ID}:prepared",
        },
    })
    monkeypatch.setattr(dispatch, "context_values", lambda _db: WORKSPACE_CONTEXT)

    result = dispatch.prepare_provider_dispatch(db, **_kwargs())

    assert result.dispatch_idempotent_replay is True
    assert result.dispatch_attempt_id == ATTEMPT_ID
    assert result.attempt_number == 2
    assert result.attempt_status == "dispatch_started"
    assert result.metering_status == "reserved"
    assert result.attempt_idempotent_replay is True
    assert [marker for marker, _ in db.calls] == [
        "lock_identity", "load_dispatch", "load_latest_attempt", "load_prepared_event"
    ]
    assert db.commit_calls == 0


def test_prepare_provider_dispatch_rejects_reuse_with_different_payload_hash(monkeypatch):
    existing_outbox = {
        "outbox_event_id": OUTBOX_ID,
        "workspace_id": 31,
        "dispatch_family": "generic_provider",
        "source_domain": "institutional_iec",
        "operation_key": "general_acquisition.create",
        "provider_key": "institutional_source_abc",
        "provider_operation_key": "acquire_evidence_page",
        "source_reference": "source-connection-17",
        "payload_sha256": "b" * 64,
        "idempotency_key": "iec-page-key-0001",
        "dispatch_status": "pending",
        "dispatch_metadata": _kwargs()["dispatch_metadata"],
    }
    db = _FakeDB({"load_dispatch": existing_outbox})
    monkeypatch.setattr(dispatch, "context_values", lambda _db: WORKSPACE_CONTEXT)

    with pytest.raises(dispatch.ProviderDispatchIdentityConflict):
        dispatch.prepare_provider_dispatch(db, **_kwargs())
    assert [marker for marker, _ in db.calls] == ["lock_identity", "load_dispatch"]


def test_prepare_provider_dispatch_rejects_metadata_replay_conflict(monkeypatch):
    kwargs = _kwargs()
    existing_outbox = {
        "outbox_event_id": OUTBOX_ID,
        "workspace_id": 31,
        "dispatch_family": "generic_provider",
        "source_domain": "institutional_iec",
        "operation_key": "general_acquisition.create",
        "provider_key": "institutional_source_abc",
        "provider_operation_key": "acquire_evidence_page",
        "source_reference": "source-connection-17",
        "payload_sha256": "a" * 64,
        "idempotency_key": "iec-page-key-0001",
        "dispatch_status": "pending",
        "dispatch_metadata": {"api_request_id": "other-request", "page_number": 1},
    }
    db = _FakeDB({"load_dispatch": existing_outbox})
    monkeypatch.setattr(dispatch, "context_values", lambda _db: WORKSPACE_CONTEXT)

    with pytest.raises(dispatch.ProviderDispatchIdentityConflict):
        dispatch.prepare_provider_dispatch(db, **kwargs)
    assert [marker for marker, _ in db.calls] == ["lock_identity", "load_dispatch"]


def test_prepare_provider_dispatch_rejects_workspace_context_mismatch_before_sql(monkeypatch):
    db = _FakeDB(_new_dispatch_responses())
    monkeypatch.setattr(dispatch, "context_values", lambda _db: {"workspace_id": 99})

    with pytest.raises(dispatch.ProviderDispatchContextError, match="workspace_context_mismatch"):
        dispatch.prepare_provider_dispatch(db, **_kwargs())
    assert db.calls == []


def test_prepare_provider_dispatch_rejects_noncanonical_identity_before_sql(monkeypatch):
    db = _FakeDB(_new_dispatch_responses())
    monkeypatch.setattr(dispatch, "context_values", lambda _db: WORKSPACE_CONTEXT)
    kwargs = _kwargs()
    kwargs["provider_key"] = "Not Canonical"

    with pytest.raises(ValueError, match="provider_key"):
        dispatch.prepare_provider_dispatch(db, **kwargs)
    assert db.calls == []


def test_prepare_provider_dispatch_rejects_naive_timestamp_before_sql(monkeypatch):
    db = _FakeDB(_new_dispatch_responses())
    monkeypatch.setattr(dispatch, "context_values", lambda _db: WORKSPACE_CONTEXT)
    kwargs = _kwargs()
    kwargs["occurred_at"] = datetime(2026, 12, 3, 6, 0)

    with pytest.raises(ValueError, match="timezone-aware"):
        dispatch.prepare_provider_dispatch(db, **kwargs)
    assert db.calls == []


def test_prepare_provider_dispatch_rejects_incomplete_existing_history(monkeypatch):
    existing_outbox = {
        "outbox_event_id": OUTBOX_ID,
        "workspace_id": 31,
        "dispatch_family": "generic_provider",
        "source_domain": "institutional_iec",
        "operation_key": "general_acquisition.create",
        "provider_key": "institutional_source_abc",
        "provider_operation_key": "acquire_evidence_page",
        "source_reference": "source-connection-17",
        "payload_sha256": "a" * 64,
        "idempotency_key": "iec-page-key-0001",
        "dispatch_status": "pending",
        "dispatch_metadata": _kwargs()["dispatch_metadata"],
    }
    db = _FakeDB({"load_dispatch": existing_outbox, "load_latest_attempt": None})
    monkeypatch.setattr(dispatch, "context_values", lambda _db: WORKSPACE_CONTEXT)

    with pytest.raises(dispatch.ProviderDispatchIntegrityError, match="missing_attempt"):
        dispatch.prepare_provider_dispatch(db, **_kwargs())
    assert [marker for marker, _ in db.calls] == ["lock_identity", "load_dispatch", "load_latest_attempt"]


def test_attempt_id_is_uuid_and_no_provider_transport_is_exposed():
    assert str(UUID(ATTEMPT_ID)) == ATTEMPT_ID
    assert not hasattr(dispatch, "send_provider_request")
    assert not hasattr(dispatch, "dispatch_provider")


def test_prepare_provider_dispatch_rejects_ambiguous_actor_context_before_sql(monkeypatch):
    db = _FakeDB(_new_dispatch_responses())
    monkeypatch.setattr(
        dispatch, "context_values",
        lambda _db: {"workspace_id": 31, "api_client_id": "client-id", "user_id": 7},
    )

    with pytest.raises(dispatch.ProviderDispatchContextError, match="actor_context_ambiguous"):
        dispatch.prepare_provider_dispatch(db, **_kwargs())
    assert db.calls == []


def test_prepare_provider_dispatch_rejects_missing_prepared_event_on_replay(monkeypatch):
    existing_outbox = {
        "outbox_event_id": OUTBOX_ID,
        "workspace_id": 31,
        "dispatch_family": "generic_provider",
        "source_domain": "institutional_iec",
        "operation_key": "general_acquisition.create",
        "provider_key": "institutional_source_abc",
        "provider_operation_key": "acquire_evidence_page",
        "source_reference": "source-connection-17",
        "payload_sha256": "a" * 64,
        "idempotency_key": "iec-page-key-0001",
        "dispatch_status": "pending",
        "dispatch_metadata": _kwargs()["dispatch_metadata"],
    }
    db = _FakeDB({
        "load_dispatch": existing_outbox,
        "load_latest_attempt": {
            "dispatch_attempt_id": ATTEMPT_ID,
            "workspace_id": 31,
            "outbox_event_id": OUTBOX_ID,
            "attempt_number": 1,
            "attempt_status": "prepared",
            "metering_status": "pending_catalogue",
        },
        "load_prepared_event": None,
    })
    monkeypatch.setattr(dispatch, "context_values", lambda _db: WORKSPACE_CONTEXT)

    with pytest.raises(dispatch.ProviderDispatchIntegrityError, match="prepared_event_missing"):
        dispatch.prepare_provider_dispatch(db, **_kwargs())
    assert [marker for marker, _ in db.calls] == [
        "lock_identity", "load_dispatch", "load_latest_attempt", "load_prepared_event"
    ]


def test_prepare_provider_dispatch_rejects_non_json_metadata_before_sql(monkeypatch):
    db = _FakeDB(_new_dispatch_responses())
    monkeypatch.setattr(dispatch, "context_values", lambda _db: WORKSPACE_CONTEXT)
    kwargs = _kwargs()
    kwargs["dispatch_metadata"] = {"not_json": object()}

    with pytest.raises(ValueError, match="JSON-compatible"):
        dispatch.prepare_provider_dispatch(db, **kwargs)
    assert db.calls == []
