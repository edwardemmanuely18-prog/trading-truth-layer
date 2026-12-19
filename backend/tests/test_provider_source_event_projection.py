from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.services.event_intelligence_v2 import source_ingestion
from app.services.provider_source_context.models.enums import SourceLifecycleActorType
from app.services.provider_source_context.repository import ProviderSourceContextRepository


def _scoped_db(workspace_id: int = 21):
    return SimpleNamespace(info={"ttl_rls_context": {
        "user_id": "7", "workspace_id": str(workspace_id), "api_client_id": ""
    }})


def _event(**overrides):
    values = {
        "workspace_id": 21, "psc_id": "psc:mt5:primary",
        "event_id": "psc-event:source-0001", "event_type": "PSC_STATE_CHANGED",
        "old_state": "ACTIVE", "new_state": "REVOKED",
        "before_hash": "a" * 64, "after_hash": "b" * 64,
        "actor_type": "USER", "actor_id": "7",
        "reason": "credential rotation completed",
        "metadata": {"operation": "credential_rotation",
                     "provider_connection_id": "connection-17",
                     "credential_reference": "must-not-be-projected"},
        "occurred_at": datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc),
    }
    values.update(overrides)
    return values


def test_provider_source_event_projects_source_identity_and_idempotency(monkeypatch):
    event_calls, temporal_calls = [], []

    def capture_event(db, *, workspace_id, payload, idempotency_key):
        event_calls.append((db, workspace_id, payload, idempotency_key))
        return {"event_created": True, "observation_created": True}

    class FakeTemporalTrustService:
        def __init__(self, db): self.db = db
        def record_event(self, **kwargs):
            temporal_calls.append((self.db, kwargs))
            return {"event_id": "temporal-event-1"}

    monkeypatch.setattr(source_ingestion, "create_event_with_observation", capture_event)
    monkeypatch.setattr(source_ingestion, "TemporalTrustService", FakeTemporalTrustService)
    db = _scoped_db()
    result = source_ingestion.project_provider_source_context_event(db, **_event())
    assert result["source_event_id"] == "psc-event:source-0001"
    payload = event_calls[0][2]
    assert event_calls[0][0] is db and event_calls[0][1] == 21
    assert payload["source_owner_domain"] == "PROVIDER_SOURCE_CONTEXT"
    assert payload["source_object_type"] == "LIFECYCLE_EVENT"
    assert payload["source_canonical_id"] == "psc:mt5:primary"
    assert payload["source_event_id"] == "psc-event:source-0001"
    assert payload["source_snapshot_id"] == "b" * 64
    assert payload["time_precision"] == "INSTANT"
    assert payload["occurred_at"] == datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)
    assert payload["source_hash"] == "b" * 64
    assert payload["acquired_at"] == payload["ingested_at"]
    assert "must-not-be-projected" not in repr(payload)
    key = "provider-source-context-v1:21:psc-event:source-0001"
    assert event_calls[0][3] == key
    temporal = temporal_calls[0][1]
    assert temporal["dependency_key"] == "psc:psc:mt5:primary"
    assert temporal["materiality"] == "MATERIAL"
    assert temporal["idempotency_key"] == key
    assert temporal["idempotency_event_prefix"] == "tevt:src:"
    assert temporal["metadata"]["source_event_idempotency_key"] == key
    assert "iec_event_id" not in temporal["metadata"]
    assert temporal["before_state"]["snapshot_hash"] == "a" * 64
    assert temporal["after_state"]["snapshot_hash"] == "b" * 64


def test_provider_source_creation_is_non_material(monkeypatch):
    temporal_calls = []
    monkeypatch.setattr(source_ingestion, "create_event_with_observation",
                        lambda *_a, **_k: {"event_created": True, "observation_created": True})
    class FakeTemporalTrustService:
        def __init__(self, db): pass
        def record_event(self, **kwargs): temporal_calls.append(kwargs); return {}
    monkeypatch.setattr(source_ingestion, "TemporalTrustService", FakeTemporalTrustService)
    source_ingestion.project_provider_source_context_event(
        _scoped_db(), **_event(event_type="PSC_CREATED", old_state=None,
        new_state="DRAFT", before_hash=None, after_hash=None, reason=None, metadata={})
    )
    assert temporal_calls[0]["materiality"] == "NON_MATERIAL"


@pytest.mark.parametrize("event_type,new_state,expected", [
    ("PSC_STATE_CHANGED", "DEGRADED", "MATERIAL"),
    ("PSC_STATE_CHANGED", "ACTIVE", "UNKNOWN"),
    ("PSC_ESTABLISHED", "ESTABLISHED", "UNKNOWN"),
    ("PSC_DISCOVERY_CONTEXT_UPDATED", "DISCOVERING", "UNKNOWN"),
    ("PROVIDER_CONNECTION_BINDING_DEACTIVATED", "INACTIVE", "MATERIAL"),
])
def test_provider_source_materiality_is_conservative(event_type, new_state, expected):
    assert source_ingestion._temporal_materiality(event_type, new_state) == expected


def test_provider_source_projection_requires_matching_workspace_scope(monkeypatch):
    called = False
    def forbidden(*_a, **_k):
        nonlocal called
        called = True
        raise AssertionError("writer called without verified scope")
    monkeypatch.setattr(source_ingestion, "create_event_with_observation", forbidden)
    with pytest.raises(RuntimeError, match="VERIFIED_WORKSPACE_SCOPE_REQUIRED"):
        source_ingestion.project_provider_source_context_event(
            _scoped_db(22), **_event(workspace_id=21)
        )
    assert not called


def test_provider_source_projection_rejects_naive_timestamps(monkeypatch):
    called = False
    def forbidden(*_a, **_k):
        nonlocal called
        called = True
        raise AssertionError("writer called with naive timestamp")
    monkeypatch.setattr(source_ingestion, "create_event_with_observation", forbidden)
    with pytest.raises(ValueError, match="occurred_at must be timezone-aware"):
        source_ingestion.project_provider_source_context_event(
            _scoped_db(), **_event(occurred_at=datetime(2026, 12, 18, 10, 0))
        )
    assert not called


class _FakeRepositorySession:
    def __init__(self):
        self.committed = False
        self.commit_count = self.rollback_count = self.close_count = 0
        self.rows = []
    def add(self, row): self.rows.append(row)
    def commit(self): self.committed = True; self.commit_count += 1
    def rollback(self): self.rollback_count += 1
    def close(self): self.close_count += 1


def test_repository_commits_source_before_projecting(monkeypatch):
    db, calls = _FakeRepositorySession(), []
    def project(session, **kwargs):
        assert session.committed
        calls.append(kwargs)
        return {}
    monkeypatch.setattr(source_ingestion, "project_provider_source_context_event", project)
    repository = ProviderSourceContextRepository(session_factory=lambda: db)
    repository.record_event(
        event_id="psc-event:source-0002", workspace_id=21, psc_id="psc:mt5:primary",
        event_type="PSC_CREATED", old_state=None, new_state="DRAFT",
        before_hash=None, after_hash="c"*64, actor_type=SourceLifecycleActorType.USER,
        actor_id="7", reason="created", metadata={},
        occurred_at=datetime(2026, 12, 18, 11, 0, tzinfo=timezone.utc),
    )
    assert db.commit_count == 1 and db.close_count == 1
    assert calls[0]["event_id"] == "psc-event:source-0002"
    assert len(db.rows) == 1


def test_projection_failure_preserves_committed_source_event(monkeypatch):
    db = _FakeRepositorySession()
    def fail(*_a, **_k): raise RuntimeError("projection temporarily unavailable")
    monkeypatch.setattr(source_ingestion, "project_provider_source_context_event", fail)
    repository = ProviderSourceContextRepository(session_factory=lambda: db)
    repository.record_event(
        event_id="psc-event:source-0003", workspace_id=21, psc_id="psc:mt5:primary",
        event_type="PSC_ESTABLISHED", old_state="DISCOVERING", new_state="ESTABLISHED",
        before_hash="d"*64, after_hash="e"*64, actor_type=SourceLifecycleActorType.SYSTEM,
        actor_id=None, reason=None, metadata={},
        occurred_at=datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc),
    )
    assert db.commit_count == 1 and db.rollback_count == 1 and db.close_count == 1
    assert len(db.rows) == 1



def test_provider_source_context_route_exposes_one_operator_scoped_projection_retry():
    from app.api.routes.provider_source_context import router

    route = next(
        item for item in router.routes
        if item.path.endswith("/{psc_id}/events/{source_event_id}/retry-projection")
    )
    assert route.methods == {"POST"}
    assert "workspace_id" in route.path
    source = __import__("inspect").getsource(route.endpoint)
    assert "_TRUST_INTELLIGENCE_OPERATING" in source
    assert "require_v2_intelligence_access" in source
    assert "_MATERIAL_CHANGE_PAGE_ACCESS" in source
