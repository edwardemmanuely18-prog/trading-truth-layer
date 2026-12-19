from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from app.services.event_intelligence_v2 import registry_batch


def _item(
    *,
    workspace_id: int = 7,
    provider_name: str = "Test Broker",
    provider_platform: str = "desktop",
    provider_id: str | None = "provider-7",
    source_context_id: str | None = None,
    connection_id: str | None = None,
    synchronization_session: str = "session-1",
    synchronization_batch: str = "batch-1",
    canonical_id: str = "CE-1",
    evidence_hash: str = "a" * 64,
    registered_at: datetime | None = None,
):
    metadata = {}
    if source_context_id:
        metadata["provider_source_context_id"] = source_context_id
    if connection_id:
        metadata["institutional_source_connection_id"] = connection_id
    record = SimpleNamespace(
        workspace_id=workspace_id,
        provider=SimpleNamespace(
            provider_name=provider_name,
            provider_platform=provider_platform,
        ),
        provider_id=provider_id,
        synchronization_session=synchronization_session,
        synchronization_batch=synchronization_batch,
        canonical_evidence_id=canonical_id,
        evidence_hash=evidence_hash,
        registered_at=registered_at or datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc),
        metadata=metadata,
    )
    return SimpleNamespace(record=record)


def test_newly_registered_registry_batch_emits_one_event_not_one_per_record(monkeypatch):
    calls = []

    def capture(_db, *, workspace_id, payload, idempotency_key):
        calls.append((workspace_id, payload, idempotency_key))
        return {"event": {"event_id": f"event-{len(calls)}"}}

    monkeypatch.setattr(registry_batch, "create_event_with_observation", capture)
    records = (
        _item(canonical_id="CE-1", evidence_hash="1" * 64),
        _item(canonical_id="CE-2", evidence_hash="2" * 64),
        _item(canonical_id="CE-3", evidence_hash="3" * 64),
    )

    result = registry_batch.record_evidence_registry_batch_events(
        object(), workspace_id=7, records=records,
    )

    assert len(result) == 1
    assert len(calls) == 1
    workspace_id, payload, idempotency_key = calls[0]
    assert workspace_id == 7
    assert payload["event_type"] == "EVIDENCE_REGISTRY_BATCH_REGISTERED"
    assert payload["source_object_type"] == "EVIDENCE_REGISTRY_BATCH"
    assert "3 new canonical evidence records" in payload["description"]
    assert payload["source_hash"] != idempotency_key.removeprefix("uea-registry-batch:")


def test_distinct_source_batches_emit_distinct_events(monkeypatch):
    calls = []
    monkeypatch.setattr(
        registry_batch, "create_event_with_observation",
        lambda _db, **kwargs: calls.append(kwargs) or {"ok": True},
    )
    records = (
        _item(canonical_id="CE-1", evidence_hash="1" * 64, synchronization_batch="batch-a"),
        _item(canonical_id="CE-2", evidence_hash="2" * 64, synchronization_batch="batch-a"),
        _item(canonical_id="CE-3", evidence_hash="3" * 64, synchronization_batch="batch-b"),
    )

    registry_batch.record_evidence_registry_batch_events(
        object(), workspace_id=7, records=records,
    )

    assert len(calls) == 2


def test_source_contexts_are_not_merged_into_one_batch_event(monkeypatch):
    calls = []
    monkeypatch.setattr(
        registry_batch, "create_event_with_observation",
        lambda _db, **kwargs: calls.append(kwargs) or {"ok": True},
    )
    records = (
        _item(canonical_id="CE-1", evidence_hash="1" * 64, source_context_id="PSC-A", connection_id="CONN-A"),
        _item(canonical_id="CE-2", evidence_hash="2" * 64, source_context_id="PSC-B", connection_id="CONN-B"),
    )

    registry_batch.record_evidence_registry_batch_events(
        object(), workspace_id=7, records=records,
    )

    assert len(calls) == 2


def test_event_identity_is_stable_for_same_native_source_batch(monkeypatch):
    calls = []
    monkeypatch.setattr(
        registry_batch, "create_event_with_observation",
        lambda _db, **kwargs: calls.append(kwargs) or {"ok": True},
    )
    original = _item(canonical_id="CE-1", evidence_hash="1" * 64)
    later_part = _item(canonical_id="CE-2", evidence_hash="2" * 64)

    registry_batch.record_evidence_registry_batch_events(
        object(), workspace_id=7, records=(original,),
    )
    registry_batch.record_evidence_registry_batch_events(
        object(), workspace_id=7, records=(later_part,),
    )

    assert len(calls) == 2
    assert calls[0]["payload"]["source_event_id"] == calls[1]["payload"]["source_event_id"]
    assert calls[0]["idempotency_key"] == calls[1]["idempotency_key"]


def test_registry_batch_event_rejects_cross_workspace_records(monkeypatch):
    calls = []
    monkeypatch.setattr(
        registry_batch, "create_event_with_observation",
        lambda _db, **kwargs: calls.append(kwargs) or {"ok": True},
    )

    try:
        registry_batch.record_evidence_registry_batch_events(
            object(), workspace_id=7,
            records=(_item(workspace_id=7), _item(workspace_id=8, canonical_id="CE-8")),
        )
    except ValueError as exc:
        assert "workspace boundaries" in str(exc)
    else:
        raise AssertionError("cross-workspace registry batches must be rejected")
    assert calls == []


def test_missing_source_native_batch_id_fails_closed(monkeypatch):
    calls = []
    monkeypatch.setattr(
        registry_batch, "create_event_with_observation",
        lambda _db, **kwargs: calls.append(kwargs) or {"ok": True},
    )
    try:
        registry_batch.record_evidence_registry_batch_events(
            object(), workspace_id=7,
            records=(_item(synchronization_batch=""),),
        )
    except ValueError as exc:
        assert "source-native synchronization_batch" in str(exc)
    else:
        raise AssertionError("batch event must not invent source-native batch identity")
    assert calls == []


def test_empty_registry_batch_does_not_emit_event(monkeypatch):
    calls = []
    monkeypatch.setattr(
        registry_batch, "create_event_with_observation",
        lambda _db, **kwargs: calls.append(kwargs) or {"ok": True},
    )
    assert registry_batch.record_evidence_registry_batch_events(
        object(), workspace_id=7, records=(),
    ) == ()
    assert calls == []
