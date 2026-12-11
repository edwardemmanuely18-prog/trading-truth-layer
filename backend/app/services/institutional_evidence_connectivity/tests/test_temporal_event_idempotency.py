from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from sqlalchemy import text

from app.services.temporal_trust_v2.service import TemporalTrustError, TemporalTrustService


class FakeResult:
    def __init__(self, rows=(), scalar=None):
        self._rows = list(rows)
        self._scalar = scalar

    def fetchall(self):
        return list(self._rows)

    def first(self):
        return self._rows[0] if self._rows else None

    def scalar_one_or_none(self):
        return self._scalar


class FakeTemporalDB:
    def __init__(self):
        self.events = {}
        self.insert_count = 0
        self.commits = 0

    def execute(self, statement, params=None):
        sql = str(statement)
        params = params or {}
        if "FROM ttl_claim_temporal_dependency" in sql:
            return FakeResult(rows=())
        if "INSERT INTO ttl_temporal_change_event" in sql:
            self.insert_count += 1
            event_id = params["event_id"]
            if event_id in self.events:
                return FakeResult(scalar=None)
            self.events[event_id] = {
                "workspace_id": int(params["workspace_id"]),
                "event_type": params["event_type"],
                "source_type": params["source_type"],
                "dependency_key": params["dependency_key"],
                "materiality": params["materiality"],
                "effective_at": params["effective_at"],
                "source_reference": params["source_reference"],
                "actor_id": params["actor_id"],
                "before_state": json.loads(params["before_state"]),
                "after_state": json.loads(params["after_state"]),
                "metadata": json.loads(params["metadata"]),
                "event_id": event_id,
            }
            return FakeResult(scalar=event_id)
        if "SELECT workspace_id, event_type, source_type, dependency_key" in sql and "FROM ttl_temporal_change_event" in sql:
            event = self.events.get(params["event_id"])
            if event is None:
                return FakeResult(rows=())
            row = (
                event["workspace_id"], event["event_type"], event["source_type"],
                event["dependency_key"], event["materiality"], event["effective_at"],
                event["source_reference"], event["actor_id"], event["before_state"],
                event["after_state"], event["metadata"],
            )
            return FakeResult(rows=(row,))
        raise AssertionError(f"Unexpected SQL in temporal idempotency test: {sql[:100]}")

    def commit(self):
        self.commits += 1


def test_temporal_event_idempotency_returns_same_event_without_duplicate_insert():
    db = FakeTemporalDB()
    service = TemporalTrustService(db)
    kwargs = dict(
        workspace_id=991,
        event_type="IEC_SOURCE_CHANGED",
        source_type="IEC",
        dependency_key="iec-source:test-1",
        materiality="NON_MATERIAL",
        effective_at=datetime(2026, 10, 12, 9, 0, tzinfo=timezone.utc),
        source_reference="source-node:test-1",
        actor_id="test-actor",
        before_state={"state": "OLD"},
        after_state={"state": "NEW"},
        metadata={"iec_event_id": "iec-event:test-1", "iec_profile_id": "profile:test-1"},
        idempotency_key="iec-event:test-1",
    )

    first = service.record_event(**kwargs)
    second = service.record_event(**kwargs)

    assert first.event.event_id == second.event.event_id
    assert len(db.events) == 1
    assert db.insert_count == 2  # second insert is conflict-safe and returns no row
    assert second.affected_claims == ()
    assert second.materiality_requires_revalidation is False


def test_temporal_event_idempotency_rejects_key_reuse_with_changed_payload():
    db = FakeTemporalDB()
    service = TemporalTrustService(db)
    kwargs = dict(
        workspace_id=991,
        event_type="IEC_SOURCE_CHANGED",
        source_type="IEC",
        dependency_key="iec-source:test-1",
        materiality="NON_MATERIAL",
        effective_at=datetime(2026, 10, 12, 9, 0, tzinfo=timezone.utc),
        source_reference="source-node:test-1",
        actor_id="test-actor",
        before_state={"state": "OLD"},
        after_state={"state": "NEW"},
        metadata={"iec_event_id": "iec-event:test-1", "iec_profile_id": "profile:test-1"},
        idempotency_key="iec-event:test-1",
    )
    service.record_event(**kwargs)
    kwargs["after_state"] = {"state": "DIFFERENT"}
    with pytest.raises(TemporalTrustError, match="reused with a different"):
        service.record_event(**kwargs)
    assert len(db.events) == 1
