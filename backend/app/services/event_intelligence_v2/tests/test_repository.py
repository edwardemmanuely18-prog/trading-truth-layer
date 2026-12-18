from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.schemas.subject_pillar_profile_v2 import CanonicalObjectReference
from app.schemas.event_intelligence_v2 import (
    CanonicalEventIdentity,
    EventIdentityAdjudication,
    EventRelationship,
    EventSourceObservation,
)
from app.services.event_intelligence_v2.repository import (
    EventIntelligenceConflict,
    EventIntelligenceNotFound,
    EventIntelligenceRepository,
)
from app.services.event_intelligence_v2.identity import (
    source_event_identity_fingerprint,
    source_observation_fingerprint,
)


class _Result:
    def __init__(self, row=None, rows=None):
        self.row = row
        self.rows = rows if rows is not None else ([] if row is None else [row])

    def mappings(self):
        return self

    def first(self):
        return self.row

    def all(self):
        return self.rows


class _FakeDB:
    def __init__(self, *results):
        self.results = list(results)
        self.calls = []
        self.commit_count = 0

    def execute(self, statement, params=None):
        self.calls.append((str(statement), dict(params or {})))
        if not self.results:
            return _Result()
        return _Result(self.results.pop(0))


def _ref(
    *,
    workspace_id=41,
    owner_domain="EVENT_INTELLIGENCE",
    object_type="CANONICAL_EVENT",
    canonical_id=None,
    version=None,
    snapshot_id=None,
):
    return CanonicalObjectReference(
        workspace_id=workspace_id,
        owner_domain=owner_domain,
        object_type=object_type,
        canonical_id=canonical_id or str(uuid4()),
        version=version,
        snapshot_id=snapshot_id,
    )


def _event(*, workspace_id=41, event_id=None, title="Material drawdown event"):
    source_ref = _ref(
        workspace_id=workspace_id,
        owner_domain="BROKER_ADAPTER",
        object_type="SOURCE_RECORD",
        canonical_id="broker-record-001",
    )
    return CanonicalEventIdentity(
        workspace_id=workspace_id,
        event_reference=_ref(
            workspace_id=workspace_id,
            canonical_id=event_id or str(uuid4()),
        ),
        event_type="TRADING_DRAWDOWN",
        title=title,
        occurrence_status="OBSERVED",
        identity_basis="SOURCE_NATIVE_ID",
        source_identity_reference=source_ref,
        source_event_id="broker-event-001",
        time_precision="INSTANT",
        occurred_at=datetime(2026, 12, 18, 8, tzinfo=timezone.utc),
        created_at=datetime(2026, 12, 18, 9, tzinfo=timezone.utc),
    )


def _observation(
    *,
    workspace_id=41,
    event_id=None,
    source_event_id="broker-event-001",
    source_version=None,
    source_snapshot_id=None,
):
    return EventSourceObservation(
        observation_id=uuid4(),
        workspace_id=workspace_id,
        event_reference=_ref(
            workspace_id=workspace_id,
            canonical_id=event_id or str(uuid4()),
        ),
        source_reference=_ref(
            workspace_id=workspace_id,
            owner_domain="BROKER_ADAPTER",
            object_type="SOURCE_RECORD",
            canonical_id="broker-record-001",
            version=source_version,
            snapshot_id=source_snapshot_id,
        ),
        source_domain="BROKER_ADAPTER",
        source_event_id=source_event_id,
        observation_idempotency_key="broker-observation-0001",
        event_type="TRADING_DRAWDOWN",
        epistemic_status="OBSERVED_IN_SOURCE",
        time_precision="INSTANT",
        source_event_time=datetime(2026, 12, 18, 8, tzinfo=timezone.utc),
        source_published_at=datetime(2026, 12, 18, 8, 5, tzinfo=timezone.utc),
        source_available_at=datetime(2026, 12, 18, 8, 5, tzinfo=timezone.utc),
        source_observed_at=datetime(2026, 12, 18, 8, 6, tzinfo=timezone.utc),
        acquired_at=datetime(2026, 12, 18, 8, 7, tzinfo=timezone.utc),
        ingested_at=datetime(2026, 12, 18, 8, 8, tzinfo=timezone.utc),
    )


def _relationship(*, workspace_id=41, event_id=None, relationship_id=None, supersedes_relationship_id=None):
    return EventRelationship(
        relationship_id=relationship_id or uuid4(),
        supersedes_relationship_id=supersedes_relationship_id,
        workspace_id=workspace_id,
        event_reference=_ref(
            workspace_id=workspace_id,
            canonical_id=event_id or str(uuid4()),
        ),
        relationship_type="INVOLVES_SUBJECT",
        target_reference=_ref(
            workspace_id=workspace_id,
            owner_domain="PTL_SUBJECT_REGISTRY",
            object_type="FUND",
            canonical_id="fund-001",
        ),
        relationship_state="ACTIVE",
        effective_from=datetime(2026, 12, 1, tzinfo=timezone.utc),
        basis="EXACT_CANONICAL_REFERENCE",
    )


def _adjudication(*, workspace_id=41, supersedes_adjudication_id=None, decision_state="APPROVED"):
    left_id, right_id = sorted((str(uuid4()), str(uuid4())))
    return EventIdentityAdjudication(
        adjudication_id=uuid4(),
        supersedes_adjudication_id=supersedes_adjudication_id,
        workspace_id=workspace_id,
        left_event_reference=_ref(workspace_id=workspace_id, canonical_id=left_id),
        right_event_reference=_ref(workspace_id=workspace_id, canonical_id=right_id),
        decision="SAME_OCCURRENCE",
        decision_state=decision_state,
        canonical_event_reference=(
            _ref(workspace_id=workspace_id, canonical_id=left_id)
            if decision_state == "APPROVED" else None
        ),
        basis="HUMAN_REVIEW",
        rationale="Both source records were independently reconciled.",
        decided_at=datetime(2026, 12, 18, 10, tzinfo=timezone.utc),
        adjudicator_reference=_ref(
            workspace_id=workspace_id,
            owner_domain="TTL_AUTHORIZATION",
            object_type="GOVERNED_ACTOR",
            canonical_id="reviewer-001",
        ),
    )


def test_create_event_derives_fingerprint_and_inserts_only_workspace_scoped_event():
    event = _event()
    db = _FakeDB({"event_id": event.event_reference.canonical_id})
    result = EventIntelligenceRepository(db).create_event(workspace_id=41, event=event)

    sql, params = db.calls[0]
    assert "INSERT INTO ttl_canonical_events_v2" in sql
    assert params["workspace_id"] == 41
    assert params["event_id"] == event.event_reference.canonical_id
    assert params["identity_fingerprint"] == source_event_identity_fingerprint(
        workspace_id=41,
        source_reference=event.source_identity_reference,
        source_event_id=event.source_event_id,
    )
    assert result["event_id"] == event.event_reference.canonical_id
    assert db.commit_count == 0


def test_create_event_exact_retry_returns_existing_source_identity():
    event = _event()
    db = _FakeDB(None, {
        "workspace_id": 41,
        "event_id": event.event_reference.canonical_id,
        "event_type": event.event_type,
        "identity_basis": "SOURCE_NATIVE_ID",
        "source_owner_domain": event.source_identity_reference.owner_domain,
        "source_object_type": event.source_identity_reference.object_type,
        "source_canonical_id": event.source_identity_reference.canonical_id,
        "source_event_id": event.source_event_id,
        "identity_fingerprint": source_event_identity_fingerprint(
            workspace_id=41,
            source_reference=event.source_identity_reference,
            source_event_id=event.source_event_id,
        ),
    })
    result = EventIntelligenceRepository(db).create_event(workspace_id=41, event=event)
    assert result["event_id"] == event.event_reference.canonical_id
    assert len(db.calls) == 2


def test_create_event_exact_source_retry_returns_established_canonical_event_id():
    event = _event()
    different_id = str(uuid4())
    db = _FakeDB(None, {
        "workspace_id": 41,
        "event_id": different_id,
        "event_type": event.event_type,
        "identity_basis": "SOURCE_NATIVE_ID",
        "source_owner_domain": event.source_identity_reference.owner_domain,
        "source_object_type": event.source_identity_reference.object_type,
        "source_canonical_id": event.source_identity_reference.canonical_id,
        "source_event_id": event.source_event_id,
        "identity_fingerprint": source_event_identity_fingerprint(
            workspace_id=41,
            source_reference=event.source_identity_reference,
            source_event_id=event.source_event_id,
        ),
    })
    result = EventIntelligenceRepository(db).create_event(workspace_id=41, event=event)
    assert result["event_id"] == different_id


def test_create_event_rejects_workspace_mismatch_before_database_access():
    event = _event(workspace_id=41)
    db = _FakeDB()
    with pytest.raises(ValueError, match="does not match repository workspace"):
        EventIntelligenceRepository(db).create_event(workspace_id=42, event=event)
    assert db.calls == []


def test_create_source_observation_derives_both_fingerprints():
    observation = _observation()
    db = _FakeDB({"observation_id": str(observation.observation_id)})
    result = EventIntelligenceRepository(db).create_source_observation(
        workspace_id=41,
        observation=observation,
    )
    sql, params = db.calls[0]
    assert "INSERT INTO ttl_event_source_observations_v2" in sql
    assert params["observation_fingerprint"] == source_observation_fingerprint(
        workspace_id=41,
        source_reference=observation.source_reference,
        observation_idempotency_key=observation.observation_idempotency_key,
    )
    assert params["source_version"] == observation.source_reference.version
    assert params["source_snapshot_id"] == observation.source_reference.snapshot_id
    assert params["source_identity_fingerprint"] == source_event_identity_fingerprint(
        workspace_id=41,
        source_reference=observation.source_reference,
        source_event_id=observation.source_event_id,
    )
    assert result["observation_id"] == str(observation.observation_id)


def test_source_observation_retry_compares_payload_and_rejects_reuse():
    observation = _observation()
    source_fp = source_observation_fingerprint(
        workspace_id=41,
        source_reference=observation.source_reference,
        observation_idempotency_key=observation.observation_idempotency_key,
    )
    existing = {
        "workspace_id": 41,
        "event_id": observation.event_reference.canonical_id,
        "source_owner_domain": observation.source_reference.owner_domain,
        "source_object_type": observation.source_reference.object_type,
        "source_canonical_id": observation.source_reference.canonical_id,
        "source_event_id": "different-native-event",
        "observation_idempotency_key": observation.observation_idempotency_key,
        "observation_fingerprint": source_fp,
        "event_type": observation.event_type,
    }
    db = _FakeDB(None, existing)
    with pytest.raises(EventIntelligenceConflict, match="reused"):
        EventIntelligenceRepository(db).create_source_observation(
            workspace_id=41,
            observation=observation,
        )


def test_create_source_observation_rejects_workspace_mismatch_before_database_access():
    observation = _observation(workspace_id=41)
    db = _FakeDB()
    with pytest.raises(ValueError, match="does not match repository workspace"):
        EventIntelligenceRepository(db).create_source_observation(
            workspace_id=42,
            observation=observation,
        )
    assert db.calls == []


def test_create_relationship_uses_declared_primary_key_for_idempotency():
    relationship = _relationship()
    db = _FakeDB({"relationship_id": str(relationship.relationship_id)})
    result = EventIntelligenceRepository(db).create_relationship(
        workspace_id=41,
        relationship=relationship,
    )
    sql, params = db.calls[0]
    assert "ON CONFLICT DO NOTHING" in sql
    assert params["supersedes_relationship_id"] is None
    assert params["workspace_id"] == 41
    assert result["relationship_id"] == str(relationship.relationship_id)


def test_create_relationship_rejects_workspace_mismatch_before_database_access():
    relationship = _relationship(workspace_id=41)
    db = _FakeDB()
    with pytest.raises(ValueError, match="does not match repository workspace"):
        EventIntelligenceRepository(db).create_relationship(
            workspace_id=42,
            relationship=relationship,
        )
    assert db.calls == []


def test_create_identity_adjudication_inserts_sorted_exact_event_pair():
    adjudication = _adjudication()
    db = _FakeDB({"adjudication_id": str(adjudication.adjudication_id)})
    result = EventIntelligenceRepository(db).create_identity_adjudication(
        workspace_id=41,
        adjudication=adjudication,
    )
    sql, params = db.calls[0]
    assert "INSERT INTO ttl_event_identity_adjudications_v2" in sql
    assert params["left_event_id"] < params["right_event_id"]
    assert params["workspace_id"] == 41
    assert result["adjudication_id"] == str(adjudication.adjudication_id)


def test_create_identity_adjudication_rejects_workspace_mismatch_before_database_access():
    adjudication = _adjudication(workspace_id=41)
    db = _FakeDB()
    with pytest.raises(ValueError, match="does not match repository workspace"):
        EventIntelligenceRepository(db).create_identity_adjudication(
            workspace_id=42,
            adjudication=adjudication,
        )
    assert db.calls == []


def test_get_event_not_found_is_scoped_to_exact_workspace():
    db = _FakeDB(None)
    event_id = str(uuid4())
    with pytest.raises(EventIntelligenceNotFound):
        EventIntelligenceRepository(db).get_event(workspace_id=41, event_id=event_id)
    assert db.calls[0][1] == {"workspace_id": 41, "event_id": event_id}


def test_list_events_bounds_page_size_and_keeps_workspace_filter():
    db = _FakeDB()
    EventIntelligenceRepository(db).list_events(workspace_id=41, limit=5000, offset=-10)
    sql, params = db.calls[0]
    assert "workspace_id=:workspace_id" in sql
    assert params["workspace_id"] == 41
    assert params["limit"] == 500
    assert params["offset"] == 0


def test_resolve_same_occurrence_adjudication_uses_exact_pair_and_workspace():
    db = _FakeDB(None)
    left = str(uuid4())
    right = str(uuid4())
    EventIntelligenceRepository(db).resolve_same_occurrence_adjudication(
        workspace_id=41,
        left_event_id=left,
        right_event_id=right,
    )
    sql, params = db.calls[0]
    assert "NOT EXISTS" in sql
    assert "successor.supersedes_adjudication_id=head.adjudication_id" in sql
    assert "head.decision='SAME_OCCURRENCE'" in sql
    assert "head.decision_state='APPROVED'" in sql
    assert params["workspace_id"] == 41
    assert params["left_event_id"] == min(left, right)
    assert params["right_event_id"] == max(left, right)


def test_create_relationship_revision_persists_predecessor_link():
    predecessor_id = uuid4()
    relationship = _relationship(supersedes_relationship_id=predecessor_id)
    db = _FakeDB({"relationship_id": str(relationship.relationship_id)})

    EventIntelligenceRepository(db).create_relationship(
        workspace_id=41,
        relationship=relationship,
    )

    sql, params = db.calls[0]
    assert "supersedes_relationship_id" in sql
    assert params["supersedes_relationship_id"] == str(predecessor_id)


def test_create_adjudication_revision_persists_predecessor_link():
    predecessor_id = uuid4()
    adjudication = _adjudication(supersedes_adjudication_id=predecessor_id)
    db = _FakeDB({"adjudication_id": str(adjudication.adjudication_id)})

    EventIntelligenceRepository(db).create_identity_adjudication(
        workspace_id=41,
        adjudication=adjudication,
    )

    sql, params = db.calls[0]
    assert "supersedes_adjudication_id" in sql
    assert params["supersedes_adjudication_id"] == str(predecessor_id)


def test_adjudication_resolver_returns_only_current_approved_chain_head():
    db = _FakeDB(None)
    left = str(uuid4())
    right = str(uuid4())

    EventIntelligenceRepository(db).resolve_same_occurrence_adjudication(
        workspace_id=41,
        left_event_id=left,
        right_event_id=right,
    )

    sql, params = db.calls[0]
    assert "NOT EXISTS" in sql
    assert "successor.supersedes_adjudication_id=head.adjudication_id" in sql
    assert "latest" not in sql.lower()
    assert params["left_event_id"] == min(left, right)
    assert params["right_event_id"] == max(left, right)



def test_source_observation_fingerprint_separates_source_versions_and_snapshots():
    base = _ref(
        owner_domain="BROKER_ADAPTER",
        object_type="SOURCE_RECORD",
        canonical_id="broker-record-001",
    )
    versioned = _ref(
        owner_domain="BROKER_ADAPTER",
        object_type="SOURCE_RECORD",
        canonical_id="broker-record-001",
        version="v2",
        snapshot_id="snapshot-2026-12",
    )
    base_fingerprint = source_observation_fingerprint(
        workspace_id=41,
        source_reference=base,
        observation_idempotency_key="broker-observation-0001",
    )
    versioned_fingerprint = source_observation_fingerprint(
        workspace_id=41,
        source_reference=versioned,
        observation_idempotency_key="broker-observation-0001",
    )
    assert base_fingerprint != versioned_fingerprint


def test_create_source_observation_persists_versioned_source_identity():
    observation = _observation(
        source_version="v2",
        source_snapshot_id="snapshot-2026-12",
    )
    db = _FakeDB({"observation_id": str(observation.observation_id)})
    EventIntelligenceRepository(db).create_source_observation(
        workspace_id=41,
        observation=observation,
    )
    _, params = db.calls[0]
    assert params["source_version"] == "v2"
    assert params["source_snapshot_id"] == "snapshot-2026-12"


def test_list_relationships_returns_current_heads_by_default():
    db = _FakeDB()
    EventIntelligenceRepository(db).list_relationships(
        workspace_id=41,
        event_id=str(uuid4()),
    )
    sql, params = db.calls[0]
    assert "NOT EXISTS" in sql
    assert "successor.supersedes_relationship_id=ttl_event_relationships_v2.relationship_id" in sql
    assert params["workspace_id"] == 41


def test_list_relationships_can_include_full_immutable_history():
    db = _FakeDB()
    EventIntelligenceRepository(db).list_relationships(
        workspace_id=41,
        event_id=str(uuid4()),
        include_history=True,
    )
    sql, params = db.calls[0]
    assert "NOT EXISTS" not in sql
    assert "workspace_id=:workspace_id AND event_id=:event_id" in sql
    assert params["workspace_id"] == 41
