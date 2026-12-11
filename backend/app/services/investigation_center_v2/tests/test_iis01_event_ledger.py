from __future__ import annotations

from app.services.investigation_center_v2.events.case_event_handlers import append_event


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


class _FakeSession:
    def __init__(self, previous=None):
        self.previous = previous
        self.calls = []

    def execute(self, statement, params=None):
        sql = str(statement)
        self.calls.append((sql, params or {}))
        if "SELECT event_id, event_sequence, event_hash" in sql:
            return _Result(self.previous)
        return _Result()


def test_event_append_uses_next_sequence_and_links_previous_hash_in_same_session():
    db = _FakeSession({"event_id": "legacy-event-7", "event_sequence": 7, "event_hash": "a" * 64})
    result = append_event(
        db,
        workspace_id=12,
        aggregate_type="case",
        aggregate_id="iis:case:1",
        investigation_id="iis:case:1",
        event_type="case_created_pending_authority",
        payload={"status": "AUTHORIZATION_PENDING"},
        actor_id="user:7",
        correlation_id="corr:1",
        causation_id="intake:1",
    )
    insert = next(params for sql, params in db.calls if "INSERT INTO ttl_investigation_events_v2" in sql)
    assert result["event_sequence"] == 8
    assert insert["event_sequence"] == 8
    assert insert["previous_event_id"] == "legacy-event-7"
    assert insert["previous_event_hash"] == "a" * 64
    assert result["previous_event_id"] == "legacy-event-7"
    assert len(insert["event_hash"]) == 64
    assert insert["aggregate_type"] == "CASE"


def test_first_event_starts_sequence_at_one_and_hash_chain_root_is_null():
    db = _FakeSession(None)
    result = append_event(
        db,
        workspace_id=12,
        aggregate_type="INTAKE",
        aggregate_id="iis-intake:1",
        event_type="INTAKE_CREATED",
        payload={"source": "INTERNAL_USER"},
        actor_id="user:7",
    )
    insert = next(params for sql, params in db.calls if "INSERT INTO ttl_investigation_events_v2" in sql)
    assert result["event_sequence"] == 1
    assert insert["previous_event_hash"] is None
    assert len(insert["event_hash"]) == 64


def test_event_chain_links_legacy_predecessor_even_when_legacy_hash_is_unavailable():
    db = _FakeSession({"event_id": "legacy-event-1", "event_sequence": 1, "event_hash": None})
    result = append_event(
        db,
        workspace_id=12,
        aggregate_type="CASE",
        aggregate_id="iis:case:legacy",
        event_type="CASE_IMPORTED_FOR_GOVERNED_TRIAGE",
        payload={"legacy_hash_state": "UNAVAILABLE"},
        actor_id="user:7",
    )
    insert = next(params for sql, params in db.calls if "INSERT INTO ttl_investigation_events_v2" in sql)
    assert result["event_sequence"] == 2
    assert insert["previous_event_id"] == "legacy-event-1"
    assert insert["previous_event_hash"] is None
    assert len(insert["event_hash"]) == 64
