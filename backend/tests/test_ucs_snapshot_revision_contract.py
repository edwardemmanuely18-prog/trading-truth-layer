from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace

import pytest
from psycopg.types.json import Jsonb

from app.core.db import Base
from app.models.ucs_claim_snapshot_revision import (
    UCSClaimSnapshotRequest,
    UCSClaimSnapshotRequestEvent,
    UCSClaimSnapshotRevision,
)
from app.models.ucs_claim import UCSClaim
from app.services.claim_operations_v2.snapshot_revision_repository import (
    canonical_request_sha256,
    hash_idempotency_key,
    resolve_current_snapshot,
    record_lifecycle_transition,
    load_snapshot_request,
    _latest_snapshot_revision_identity,
    _revision_resolution,
    _orjson_jsonb_dumps,
    _jsonb_insert_parameter,
    _insert_snapshot_revision_postgresql,
)




def test_revision_jsonb_encoder_preserves_production_sized_canonical_bundle():
    # Match the observed 11.23 MB Claim 51 revision payload size. Reuse the
    # source string to keep the fixture itself compact while serialization
    # still has to emit every record and every repeated canonical value.
    repeated_payload = "canonical-evidence-" + ("x" * 16_384)
    bundle = {
        "bundle_version": 2,
        "components": [
            {
                "component": f"evidence-{index}",
                "canonical_payload": {
                    "source_record": repeated_payload,
                    "record_index": index,
                    "metadata": {"complete": True, "source": "EVIDENCE_REGISTRY_V2"},
                },
            }
            for index in range(720)
        ],
    }

    encoded = _orjson_jsonb_dumps(bundle)
    assert isinstance(encoded, bytes)
    assert len(encoded) >= 11 * 1024 * 1024
    assert json.loads(encoded) == bundle


def test_revision_jsonb_encoder_preserves_large_integers_and_rejects_non_finite_values():
    large_integer = 2**100
    encoded = _orjson_jsonb_dumps({"large_integer": large_integer})
    assert json.loads(encoded) == {"large_integer": large_integer}

    with pytest.raises(ValueError, match="finite numbers"):
        _orjson_jsonb_dumps({"invalid_number": float("nan")})


def test_revision_jsonb_encoder_matches_standard_json_semantics_for_json_values():
    payload = {
        "unicode": "Zürich · 核心证据 · 🔒",
        "numbers": [0, 1, -17, 1.25, 1e-8, 1e20],
        "nested": {"true": True, "false": False, "null": None},
        "legacy_numeric_keys": {1: "one", 2.5: "two-point-five", None: "null-key"},
    }
    expected = json.loads(json.dumps(payload, ensure_ascii=True))
    assert json.loads(_orjson_jsonb_dumps(payload)) == expected


def test_revision_postgresql_insert_uses_per_value_jsonb_serialization():
    recorded_at = datetime(2027, 1, 1, tzinfo=timezone.utc)
    bundle = {"evidence": [{"canonical_evidence_id": "ev-1", "value": "complete"}]}
    trust_projection = {"analytics": {"available": True}, "projection_version": 13}
    governance_context = {"lifecycle": "DRAFT", "lineage": {"root_claim_id": 101}}
    revision = SimpleNamespace(
        snapshot_revision_id="revision-id",
        workspace_id=7,
        claim_id=101,
        version_number=3,
        revision_number=4,
        request_id="request-id",
        operation_id="operation-id",
        composite_snapshot_id="composite-id",
        source_claim_hash="a" * 64,
        supersedes_snapshot_revision_id="previous-revision-id",
        supersedes_composite_snapshot_id="previous-composite-id",
        evidence_snapshot_id="evidence-id",
        performance_snapshot_id="performance-id",
        verification_snapshot_id="verification-id",
        generated_at=recorded_at,
        bundle_json=bundle,
        trust_projection_json=trust_projection,
        public_claim_directory_projection_json=None,
        data_governance_context_json=governance_context,
        recorded_at=None,
    )

    class FakeResult:
        def scalar_one(self):
            return recorded_at

    class FakeDB:
        def __init__(self):
            self.flush_count = 0
            self.statement = None
            self.parameters = None

        def flush(self):
            self.flush_count += 1

        def execute(self, statement, parameters):
            self.statement = str(statement)
            self.parameters = parameters
            return FakeResult()

    db = FakeDB()
    _insert_snapshot_revision_postgresql(db, revision)

    assert db.flush_count == 1
    assert "INSERT INTO public.ucs_claim_snapshot_revisions" in db.statement
    assert "RETURNING recorded_at" in db.statement
    assert revision.recorded_at == recorded_at

    for field, expected in (
        ("bundle_json", bundle),
        ("trust_projection_json", trust_projection),
        ("data_governance_context_json", governance_context),
    ):
        value = db.parameters[field]
        assert isinstance(value, Jsonb)
        assert value.obj is expected
        encoded = _orjson_jsonb_dumps(value.obj)
        assert isinstance(encoded, bytes)
        assert json.loads(encoded) == expected

    null_value = db.parameters["public_claim_directory_projection_json"]
    assert isinstance(null_value, Jsonb)
    assert null_value.obj is None
    assert json.loads(_orjson_jsonb_dumps(null_value.obj)) is None


def test_revision_request_and_event_models_register_on_the_shared_base():
    assert UCSClaimSnapshotRevision.__table__.metadata is Base.metadata
    assert UCSClaimSnapshotRequest.__table__.metadata is Base.metadata
    assert UCSClaimSnapshotRequestEvent.__table__.metadata is Base.metadata
    assert UCSClaimSnapshotRevision.__tablename__ == "ucs_claim_snapshot_revisions"
    assert UCSClaimSnapshotRequest.__tablename__ == "ucs_claim_snapshot_requests"
    assert UCSClaimSnapshotRequestEvent.__tablename__ == "ucs_claim_snapshot_request_events"


def test_revision_identity_is_distinct_from_composite_snapshot_identity():
    columns = UCSClaimSnapshotRevision.__table__.c
    assert "snapshot_revision_id" in columns
    assert "composite_snapshot_id" in columns
    assert columns.snapshot_revision_id is not columns.composite_snapshot_id
    assert columns.source_claim_hash.nullable is False


def test_request_idempotency_persists_only_digests_and_has_distinct_operation_id():
    columns = UCSClaimSnapshotRequest.__table__.c
    assert "idempotency_key_sha256" in columns
    assert "request_sha256" in columns
    assert "operation_id" in columns
    assert "idempotency_key" not in columns
    assert columns.idempotency_key_sha256.nullable is False
    assert columns.request_sha256.nullable is False


def test_request_events_are_sequence_addressable_and_revision_data_is_complete():
    event_constraints = {
        getattr(item, "name", None)
        for item in UCSClaimSnapshotRequestEvent.__table__.constraints
    }
    revision_columns = UCSClaimSnapshotRevision.__table__.c
    assert "uq_ucs_snapshot_request_event_sequence" in event_constraints
    for name in (
        "bundle_json",
        "trust_projection_json",
        "public_claim_directory_projection_json",
        "data_governance_context_json",
    ):
        assert name in revision_columns


def test_idempotency_key_and_semantic_request_hash_are_stable_and_separate():
    key = "client-intent-000000000001"
    assert hash_idempotency_key(key) == hash_idempotency_key(key)
    assert hash_idempotency_key(key) != hash_idempotency_key(key + "-different")
    payload_a = {"operation": "MATERIALIZE", "workspace_id": 7, "claim_id": 101, "version_number": 3}
    payload_b = {"version_number": 3, "claim_id": 101, "workspace_id": 7, "operation": "MATERIALIZE"}
    payload_c = {**payload_a, "claim_id": 102}
    assert canonical_request_sha256(payload_a) == canonical_request_sha256(payload_b)
    assert canonical_request_sha256(payload_a) != canonical_request_sha256(payload_c)


def test_revision_and_event_foreign_keys_pin_full_workspace_claim_version_identity():
    request_constraints = {
        getattr(item, "name", None): item
        for item in UCSClaimSnapshotRequest.__table__.constraints
    }
    revision_constraints = {
        getattr(item, "name", None): item
        for item in UCSClaimSnapshotRevision.__table__.constraints
    }
    event_constraints = {
        getattr(item, "name", None): item
        for item in UCSClaimSnapshotRequestEvent.__table__.constraints
    }
    assert "fk_ucs_snapshot_request_revision_identity" in request_constraints
    assert "fk_ucs_snapshot_revision_request_scope" in revision_constraints
    assert "fk_ucs_snapshot_revision_supersedes_scope" in revision_constraints
    assert "fk_ucs_snapshot_request_event_scope" in event_constraints
    assert "uq_ucs_snapshot_request_full_identity" in request_constraints
    assert "operation_id" in UCSClaimSnapshotRequestEvent.__table__.c

class _FakeSnapshotQuery:
    def __init__(self, entity, db):
        self.entity = entity
        self.db = db
        self.rows = list(db.revisions)
        self.limit_value = None
        self.is_claim_hash_query = entity is UCSClaim.claim_hash

    def filter(self, *criteria):
        if self.is_claim_hash_query:
            return self
        for criterion in criteria:
            key = getattr(getattr(criterion, "left", None), "key", None)
            right = getattr(criterion, "right", None)
            value = getattr(right, "value", None)
            if key in {"workspace_id", "claim_id", "version_number", "source_claim_hash"}:
                self.rows = [row for row in self.rows if getattr(row, key) == value]
        return self

    def order_by(self, *_ordering):
        if not self.is_claim_hash_query:
            self.rows.sort(key=lambda row: row.revision_number, reverse=True)
        return self

    def limit(self, value):
        self.limit_value = value
        return self

    def first(self):
        if self.is_claim_hash_query:
            return (self.db.claim_hash,)
        rows = self.all()
        return rows[0] if rows else None

    def all(self):
        if self.is_claim_hash_query:
            return []
        if self.limit_value is not None:
            return self.rows[: self.limit_value]
        return list(self.rows)


class _FakeSnapshotDB:
    def __init__(self, claim_hash, revisions):
        self.claim_hash = claim_hash
        self.revisions = list(revisions)

    def query(self, entity):
        return _FakeSnapshotQuery(entity, self)


def _revision(revision_number, source_claim_hash):
    return SimpleNamespace(
        snapshot_revision_id=f"revision-{revision_number}",
        workspace_id=7,
        claim_id=101,
        version_number=3,
        revision_number=revision_number,
        composite_snapshot_id=f"composite-{revision_number}",
        source_claim_hash=source_claim_hash,
        generated_at=None,
        recorded_at=None,
        bundle_json={},
        trust_projection_json=None,
        public_claim_directory_projection_json=None,
        data_governance_context_json=None,
    )


def test_current_resolver_does_not_fall_back_to_an_older_hash_matching_revision():
    current_hash = "a" * 64
    db = _FakeSnapshotDB(
        current_hash,
        [
            _revision(1, current_hash),
            _revision(2, "b" * 64),
        ],
    )

    result = resolve_current_snapshot(
        db,
        workspace_id=7,
        claim_id=101,
        version_number=3,
    )

    # Revision 2 is the newest append-only record but its source claim hash is
    # stale. The resolver must return no current snapshot, not revision 1.
    assert result is None


def test_current_resolver_returns_latest_revision_when_its_claim_hash_matches():
    current_hash = "a" * 64
    db = _FakeSnapshotDB(
        current_hash,
        [
            _revision(1, current_hash),
            _revision(2, current_hash.upper()),
        ],
    )

    result = resolve_current_snapshot(
        db,
        workspace_id=7,
        claim_id=101,
        version_number=3,
    )

    assert result is not None
    assert result.snapshot_revision_id == "revision-2"
    assert result.provenance_status == "CURRENT_HASH_MATCH"
    assert result.is_current is True


# The repository execution tests use a minimal in-memory SQLite schema. They do
# not contact Neon or create the full application schema. The production path
# remains PostgreSQL with RLS, append-only triggers and advisory locks from V1.3.
from sqlalchemy import create_engine, text, inspect as sa_inspect
from sqlalchemy.orm import defer
from sqlalchemy.orm import Session

from app.services.claim_operations_v2.snapshot_revision_repository import (
    SnapshotRevisionRequestConflict,
    SnapshotRevisionSourceChanged,
    SnapshotRevisionResolutionError,
    append_snapshot_revision,
    assert_snapshot_request_lease,
    renew_snapshot_request_lease,
    derive_snapshot_revision_id,
    reserve_snapshot_request,
    transition_snapshot_request,
)


def _snapshot_revision_test_session():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    ddl = (
        """CREATE TABLE ucs_claims (
            id INTEGER PRIMARY KEY, workspace_id INTEGER NOT NULL,
            version_number INTEGER NOT NULL, claim_hash VARCHAR(64) NOT NULL,
            claim_type VARCHAR(64) NOT NULL DEFAULT 'IDENTITY'
        )""",
        """CREATE TABLE ucs_claim_snapshots (
            workspace_id INTEGER NOT NULL, claim_id INTEGER NOT NULL,
            version_number INTEGER NOT NULL, composite_snapshot_id VARCHAR(255) NOT NULL
        )""",
        """CREATE TABLE ucs_claim_snapshot_requests (
            id VARCHAR(36) PRIMARY KEY, workspace_id INTEGER NOT NULL,
            claim_id INTEGER NOT NULL, version_number INTEGER NOT NULL,
            operation_code VARCHAR(32) NOT NULL, idempotency_key_sha256 VARCHAR(64) NOT NULL,
            request_sha256 VARCHAR(64) NOT NULL, operation_id VARCHAR(36) NOT NULL,
            requested_by_user_id INTEGER NULL, status VARCHAR(16) NOT NULL,
            attempt_count INTEGER NOT NULL, lease_owner VARCHAR(36) NULL,
            lease_expires_at DATETIME NULL, snapshot_revision_id VARCHAR(36) NULL,
            failure_code VARCHAR(96) NULL, requested_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            started_at DATETIME NULL, completed_at DATETIME NULL,
            updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(workspace_id, operation_code, idempotency_key_sha256),
            UNIQUE(operation_id)
        )""",
        """CREATE TABLE ucs_claim_snapshot_revisions (
            snapshot_revision_id VARCHAR(36) PRIMARY KEY, workspace_id INTEGER NOT NULL,
            claim_id INTEGER NOT NULL, version_number INTEGER NOT NULL, revision_number INTEGER NOT NULL,
            request_id VARCHAR(36) NOT NULL, operation_id VARCHAR(36) NOT NULL,
            composite_snapshot_id VARCHAR(255) NOT NULL, source_claim_hash VARCHAR(128) NOT NULL,
            supersedes_snapshot_revision_id VARCHAR(36) NULL,
            supersedes_composite_snapshot_id VARCHAR(255) NULL,
            evidence_snapshot_id VARCHAR(255) NULL, performance_snapshot_id VARCHAR(255) NULL,
            verification_snapshot_id VARCHAR(255) NULL, generated_at DATETIME NULL,
            recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            bundle_json JSON NOT NULL, trust_projection_json JSON NULL,
            public_claim_directory_projection_json JSON NULL,
            data_governance_context_json JSON NULL,
            UNIQUE(request_id), UNIQUE(workspace_id, claim_id, version_number, revision_number),
            UNIQUE(workspace_id, composite_snapshot_id)
        )""",
        """CREATE TABLE ucs_ti_history_projections (
            workspace_id INTEGER NOT NULL, claim_id BIGINT NOT NULL,
            version_number INTEGER NOT NULL, composite_snapshot_id VARCHAR(255) NOT NULL,
            projection_schema_version SMALLINT NOT NULL DEFAULT 2,
            snapshot_revision_id VARCHAR(36) NULL, source_kind VARCHAR(24) NOT NULL,
            source_claim_hash VARCHAR(128) NULL, source_hash_verified BOOLEAN NOT NULL DEFAULT 0,
            source_projection_version SMALLINT NULL,
            analytics_available BOOLEAN NOT NULL DEFAULT 0,
            analytics_json JSON NOT NULL DEFAULT '{}',
            performance_json JSON NOT NULL DEFAULT '{}',
            verification_json JSON NOT NULL DEFAULT '{}',
            claim_intelligence_json JSON NOT NULL DEFAULT '{}',
            coverage_json JSON NOT NULL DEFAULT '{}',
            projection_status VARCHAR(16) NOT NULL DEFAULT 'PARTIAL',
            missing_fields JSON NOT NULL DEFAULT '[]', payload_zlib BLOB NULL,
            source_generated_at DATETIME NULL,
            projected_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (
                workspace_id, claim_id, version_number,
                composite_snapshot_id, projection_schema_version
            )
        )""",
        """CREATE TABLE ucs_claim_snapshot_request_events (
            event_id VARCHAR(36) PRIMARY KEY, request_id VARCHAR(36) NOT NULL,
            workspace_id INTEGER NOT NULL, claim_id INTEGER NOT NULL,
            version_number INTEGER NOT NULL, operation_id VARCHAR(36) NOT NULL,
            sequence_number INTEGER NOT NULL, event_type VARCHAR(48) NOT NULL,
            actor_user_id INTEGER NULL, event_payload_json JSON NOT NULL,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(request_id, sequence_number)
        )""",
    )
    with engine.begin() as connection:
        for statement in ddl:
            connection.execute(text(statement))
        connection.execute(
            text("INSERT INTO ucs_claims(id, workspace_id, version_number, claim_hash) VALUES (101, 7, 3, :hash)"),
            {"hash": "a" * 64},
        )
        connection.execute(
            text("INSERT INTO ucs_claim_snapshots(workspace_id, claim_id, version_number, composite_snapshot_id) VALUES (7, 101, 3, 'legacy-composite-v1')")
        )
    return engine, Session(engine, expire_on_commit=False)


def _reserve_test_request(db, *, key="materialize-intent-00000001", semantic=None, operation_code="MATERIALIZE"):
    return reserve_snapshot_request(
        db,
        workspace_id=7,
        claim_id=101,
        version_number=3,
        operation_code=operation_code,
        idempotency_key=key,
        semantic_request=semantic or {"source_claim_hash": "a" * 64, "mode": "FULL"},
        requested_by_user_id=501,
    )


def test_durable_request_reservation_is_idempotent_and_stores_only_key_digest():
    engine, db = _snapshot_revision_test_session()
    try:
        first = _reserve_test_request(db)
        replay = _reserve_test_request(db)
        assert first.created is True
        assert replay.created is False
        assert replay.request_id == first.request_id
        assert replay.operation_id == first.operation_id
        assert replay.source_claim_hash == "a" * 64
        assert replay.deterministic_revision_id == derive_snapshot_revision_id(first.request_id)
        row = db.execute(text("SELECT idempotency_key_sha256, request_sha256 FROM ucs_claim_snapshot_requests")).one()
        assert len(row[0]) == 64
        assert "materialize-intent-00000001" not in str(row)
        events = db.execute(text("SELECT sequence_number, event_type FROM ucs_claim_snapshot_request_events ORDER BY sequence_number")).all()
        assert events == [(1, "REQUEST_QUEUED")]
    finally:
        db.close()
        engine.dispose()


def test_reusing_idempotency_key_for_different_semantics_conflicts():
    engine, db = _snapshot_revision_test_session()
    try:
        _reserve_test_request(db)
        try:
            _reserve_test_request(db, semantic={"source_claim_hash": "a" * 64, "mode": "PARTIAL"})
        except SnapshotRevisionRequestConflict:
            pass
        else:
            raise AssertionError("different semantic request reused an idempotency key")
    finally:
        db.close()
        engine.dispose()


def test_request_state_transitions_are_audited_and_completion_is_revision_gated():
    engine, db = _snapshot_revision_test_session()
    try:
        reservation = _reserve_test_request(db)
        running = transition_snapshot_request(
            db,
            workspace_id=7,
            request_id=reservation.request_id,
            target_status="RUNNING",
            actor_user_id=501,
            lease_owner="worker-01",
            event_payload={"stage": "MATERIALIZATION_STARTED"},
        )
        assert running.status == "RUNNING"
        assert running.attempt_count == 1
        try:
            transition_snapshot_request(
                db,
                workspace_id=7,
                request_id=reservation.request_id,
                target_status="COMPLETED",
            )
        except ValueError:
            pass
        else:
            raise AssertionError("request completion bypassed immutable revision append")
        transitions = db.execute(text("SELECT sequence_number, event_type FROM ucs_claim_snapshot_request_events ORDER BY sequence_number")).all()
        assert transitions == [(1, "REQUEST_QUEUED"), (2, "REQUEST_RUNNING")]
    finally:
        db.close()
        engine.dispose()


def test_append_revision_compact_result_preserves_full_immutable_bundle():
    engine, db = _snapshot_revision_test_session()
    try:
        reservation = _reserve_test_request(db, key="materialize-compact-write-0001")
        transition_snapshot_request(
            db, workspace_id=7, request_id=reservation.request_id,
            target_status="RUNNING", actor_user_id=501,
        )
        canonical_bundle = {
            "bundle_version": 3,
            "claim": {"id": 101, "scope": {"period": "2026-10"}},
            "claim_intelligence": {
                "claim_evidence_intelligence": [
                    {"evidence_id": f"evidence-{index}", "detail": "x" * 128}
                    for index in range(128)
                ]
            },
        }
        written = append_snapshot_revision(
            db, workspace_id=7, request_id=reservation.request_id,
            source_claim_hash="a" * 64, bundle_json=canonical_bundle,
            actor_user_id=501, include_bundle_json=False,
        )
        assert written.snapshot_revision_id == reservation.deterministic_revision_id
        assert written.materialization_revision == 1
        assert written.bundle_json == {}
        row = (
            db.query(UCSClaimSnapshotRevision)
            .options(defer(UCSClaimSnapshotRevision.bundle_json))
            .filter(UCSClaimSnapshotRevision.snapshot_revision_id == written.snapshot_revision_id)
            .one()
        )
        assert "bundle_json" in sa_inspect(row).unloaded
        assert row.bundle_json == canonical_bundle
        # The default read resolution still returns the entire immutable JSON.
        resolved = _revision_resolution(row, current_claim_hash="a" * 64)
        assert resolved.bundle_json == canonical_bundle
        replay = append_snapshot_revision(
            db, workspace_id=7, request_id=reservation.request_id,
            source_claim_hash="a" * 64, bundle_json={"bundle_version": "ignored"},
            actor_user_id=501, include_bundle_json=False,
        )
        assert replay.snapshot_revision_id == written.snapshot_revision_id
        assert replay.bundle_json == {}
    finally:
        db.close()
        engine.dispose()

def test_append_revision_is_idempotent_monotonic_and_preserves_legacy_snapshot():
    engine, db = _snapshot_revision_test_session()
    try:
        first_request = _reserve_test_request(db)
        transition_snapshot_request(
            db, workspace_id=7, request_id=first_request.request_id,
            target_status="RUNNING", actor_user_id=501,
        )
        first = append_snapshot_revision(
            db,
            workspace_id=7,
            request_id=first_request.request_id,
            source_claim_hash="a" * 64,
            bundle_json={"bundle_version": 1, "claim": {"id": 101}},
            trust_projection_json={"status": "READY"},
            data_governance_context_json={"classification_status": "UNCLASSIFIED"},
            actor_user_id=501,
        )
        assert first.materialization_revision == 1
        assert first.source_relation == "ucs_claim_snapshot_revisions"
        assert first.is_current is True
        replay = append_snapshot_revision(
            db,
            workspace_id=7,
            request_id=first_request.request_id,
            source_claim_hash="a" * 64,
            bundle_json={"bundle_version": 999},
            actor_user_id=501,
        )
        assert replay.snapshot_revision_id == first.snapshot_revision_id
        assert replay.composite_snapshot_id == first.composite_snapshot_id

        second_request = _reserve_test_request(db, key="materialize-intent-00000002")
        transition_snapshot_request(
            db, workspace_id=7, request_id=second_request.request_id,
            target_status="RUNNING", actor_user_id=501,
        )
        second = append_snapshot_revision(
            db,
            workspace_id=7,
            request_id=second_request.request_id,
            source_claim_hash="a" * 64,
            bundle_json={"bundle_version": 2, "claim": {"id": 101}},
            actor_user_id=501,
        )
        assert second.materialization_revision == 2
        assert second.snapshot_revision_id != first.snapshot_revision_id
        revisions = db.execute(text("SELECT revision_number FROM ucs_claim_snapshot_revisions ORDER BY revision_number")).scalars().all()
        assert revisions == [1, 2]
        legacy = db.execute(text("SELECT composite_snapshot_id FROM ucs_claim_snapshots")).scalar_one()
        assert legacy == "legacy-composite-v1"
        supersedes = db.execute(text("SELECT supersedes_composite_snapshot_id FROM ucs_claim_snapshot_revisions WHERE revision_number = 1")).scalar_one()
        assert supersedes == "legacy-composite-v1"
        second_prior = db.execute(text("SELECT supersedes_snapshot_revision_id FROM ucs_claim_snapshot_revisions WHERE revision_number = 2")).scalar_one()
        assert second_prior == first.snapshot_revision_id
    finally:
        db.close()
        engine.dispose()


def test_request_reservation_refuses_a_stale_canonical_claim_hash():
    engine, db = _snapshot_revision_test_session()
    try:
        db.execute(text("UPDATE ucs_claims SET claim_hash = :hash WHERE id = 101"), {"hash": "b" * 64})
        try:
            _reserve_test_request(db)
        except SnapshotRevisionSourceChanged:
            pass
        else:
            raise AssertionError("stale source claim hash was reserved")
        count = db.execute(text("SELECT COUNT(*) FROM ucs_claim_snapshot_requests")).scalar_one()
        assert count == 0
    finally:
        db.close()
        engine.dispose()


def test_idempotent_reservation_replay_survives_later_claim_hash_change():
    engine, db = _snapshot_revision_test_session()
    try:
        first = _reserve_test_request(db)
        db.commit()

        # A later authoring edit changes the live claim hash. The original
        # Idempotency-Key still identifies the earlier durable request and must
        # resolve to that exact reservation instead of being rejected as stale.
        db.execute(
            text("UPDATE ucs_claims SET claim_hash = :hash WHERE id = 101"),
            {"hash": "b" * 64},
        )
        db.commit()

        replay = _reserve_test_request(db)
        assert replay.created is False
        assert replay.request_id == first.request_id
        assert replay.operation_id == first.operation_id
        assert replay.source_claim_hash == "a" * 64
    finally:
        db.close()
        engine.dispose()



def test_idempotency_replay_uses_same_intent_even_when_retry_observes_new_hash():
    engine, db = _snapshot_revision_test_session()
    try:
        first = _reserve_test_request(
            db,
            semantic={"source_claim_hash": "a" * 64, "mode": "FULL", "reason": "manual"},
        )
        db.commit()
        db.execute(
            text("UPDATE ucs_claims SET claim_hash = :hash WHERE id = 101"),
            {"hash": "b" * 64},
        )
        db.commit()
        replay = _reserve_test_request(
            db,
            semantic={"source_claim_hash": "b" * 64, "mode": "FULL", "reason": "manual"},
        )
        assert replay.created is False
        assert replay.request_id == first.request_id
        assert replay.source_claim_hash == "a" * 64
    finally:
        db.close()
        engine.dispose()


def test_lifecycle_transition_records_post_hash_before_revision_append():
    engine, db = _snapshot_revision_test_session()
    try:
        reservation = _reserve_test_request(
            db,
            key="lifecycle-verify-intent-0001",
            operation_code="LIFECYCLE_VERIFY",
            semantic={"source_claim_hash": "a" * 64, "action": "verify", "reason": "reviewed"},
        )
        transition_snapshot_request(
            db, workspace_id=7, request_id=reservation.request_id,
            target_status="RUNNING", actor_user_id=501, lease_owner="lifecycle-worker",
            lease_expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
        )
        post_hash = "b" * 64
        db.execute(
            text("UPDATE ucs_claims SET claim_hash = :hash WHERE id = 101"),
            {"hash": post_hash},
        )
        event_hash = record_lifecycle_transition(
            db, workspace_id=7, request_id=reservation.request_id,
            pre_transition_source_claim_hash="a" * 64,
            post_transition_source_claim_hash=post_hash, action="verify",
            actor_user_id=501, audit_source_event_id="audit:verify:101",
            lease_owner="lifecycle-worker",
        )
        assert event_hash == post_hash
        loaded = load_snapshot_request(db, workspace_id=7, request_id=reservation.request_id)
        assert loaded is not None and loaded.source_claim_hash == post_hash
        replay_hash = record_lifecycle_transition(
            db, workspace_id=7, request_id=reservation.request_id,
            pre_transition_source_claim_hash="a" * 64,
            post_transition_source_claim_hash=post_hash, action="verify",
            actor_user_id=501, audit_source_event_id="audit:verify:101",
            lease_owner="lifecycle-worker",
        )
        assert replay_hash == post_hash
        revision = append_snapshot_revision(
            db, workspace_id=7, request_id=reservation.request_id,
            source_claim_hash=post_hash, bundle_json={"lifecycle": "VERIFIED"},
            actor_user_id=501, lease_owner="lifecycle-worker",
        )
        assert revision.source_claim_hash == post_hash
        assert revision.is_current is True
        event_types = db.execute(
            text("SELECT event_type FROM ucs_claim_snapshot_request_events ORDER BY sequence_number")
        ).scalars().all()
        assert event_types.count("LIFECYCLE_TRANSITION_APPLIED") == 1
        assert event_types[-1] == "REVISION_APPENDED"
    finally:
        db.close()
        engine.dispose()

def test_append_refuses_claim_hash_change_without_creating_revision():
    engine, db = _snapshot_revision_test_session()
    try:
        reservation = _reserve_test_request(db)
        transition_snapshot_request(
            db, workspace_id=7, request_id=reservation.request_id,
            target_status="RUNNING", actor_user_id=501,
        )
        db.execute(text("UPDATE ucs_claims SET claim_hash = :hash WHERE id = 101"), {"hash": "b" * 64})
        try:
            append_snapshot_revision(
                db,
                workspace_id=7,
                request_id=reservation.request_id,
                source_claim_hash="a" * 64,
                bundle_json={"bundle_version": 1},
            )
        except SnapshotRevisionSourceChanged:
            pass
        else:
            raise AssertionError("claim hash change was not detected")
        count = db.execute(text("SELECT COUNT(*) FROM ucs_claim_snapshot_revisions")).scalar_one()
        assert count == 0
    finally:
        db.close()
        engine.dispose()


def test_active_snapshot_request_lease_rejects_a_second_worker_attempt():
    engine, db = _snapshot_revision_test_session()
    try:
        reservation = _reserve_test_request(db)
        expiry = datetime.now(timezone.utc) + timedelta(minutes=15)
        first = transition_snapshot_request(
            db, workspace_id=7, request_id=reservation.request_id,
            target_status="RUNNING", actor_user_id=501,
            lease_owner="attempt-one", lease_expires_at=expiry,
        )
        db.commit()

        with pytest.raises(SnapshotRevisionResolutionError, match="already owned"):
            transition_snapshot_request(
                db, workspace_id=7, request_id=reservation.request_id,
                target_status="RUNNING", actor_user_id=501,
                lease_owner="attempt-two",
                lease_expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
            )
        db.rollback()
        current = load_snapshot_request(db, workspace_id=7, request_id=reservation.request_id)
        assert current is not None
        assert current.lease_owner == "attempt-one"
        assert current.attempt_count == 1
        assert first.lease_owner == "attempt-one"
    finally:
        db.close()
        engine.dispose()


def test_expired_snapshot_request_lease_can_be_reclaimed_and_fences_old_worker():
    engine, db = _snapshot_revision_test_session()
    try:
        reservation = _reserve_test_request(db)
        transition_snapshot_request(
            db, workspace_id=7, request_id=reservation.request_id,
            target_status="RUNNING", actor_user_id=501,
            lease_owner="attempt-one",
            lease_expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
        )
        db.commit()
        db.execute(
            text("UPDATE ucs_claim_snapshot_requests SET lease_expires_at = :expired WHERE id = :request_id"),
            {"expired": datetime.now(timezone.utc) - timedelta(minutes=1), "request_id": reservation.request_id},
        )
        db.commit()

        recovered = transition_snapshot_request(
            db, workspace_id=7, request_id=reservation.request_id,
            target_status="RUNNING", actor_user_id=501,
            lease_owner="attempt-two",
            lease_expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
        )
        db.commit()
        assert recovered.lease_owner == "attempt-two"
        assert recovered.attempt_count == 2
        with pytest.raises(SnapshotRevisionResolutionError, match="missing, expired, or no longer owned"):
            assert_snapshot_request_lease(
                db, workspace_id=7, request_id=reservation.request_id,
                lease_owner="attempt-one",
            )
        assert_snapshot_request_lease(
            db, workspace_id=7, request_id=reservation.request_id,
            lease_owner="attempt-two",
        ).lease_owner == "attempt-two"
    finally:
        db.close()
        engine.dispose()


def test_snapshot_request_lease_heartbeat_extends_only_the_current_attempt():
    engine, db = _snapshot_revision_test_session()
    try:
        reservation = _reserve_test_request(db)
        transition_snapshot_request(
            db, workspace_id=7, request_id=reservation.request_id,
            target_status="RUNNING", actor_user_id=501,
            lease_owner="attempt-one",
            lease_expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
        )
        db.commit()
        before = load_snapshot_request(db, workspace_id=7, request_id=reservation.request_id)
        assert before is not None and before.lease_expires_at is not None

        assert renew_snapshot_request_lease(
            db, workspace_id=7, request_id=reservation.request_id,
            lease_owner="attempt-one", actor_user_id=501,
            lease_duration=timedelta(minutes=30),
        ) is True
        db.commit()
        after = load_snapshot_request(db, workspace_id=7, request_id=reservation.request_id)
        assert after is not None and after.lease_expires_at is not None
        assert after.lease_expires_at > before.lease_expires_at

        assert renew_snapshot_request_lease(
            db, workspace_id=7, request_id=reservation.request_id,
            lease_owner="stale-attempt", actor_user_id=501,
        ) is False
        events = db.execute(
            text("SELECT event_type FROM ucs_claim_snapshot_request_events ORDER BY sequence_number")
        ).scalars().all()
        assert events.count("REQUEST_LEASE_RENEWED") == 1
    finally:
        db.close()
        engine.dispose()


def test_stale_worker_cannot_append_revision_after_lease_recovery():
    engine, db = _snapshot_revision_test_session()
    try:
        reservation = _reserve_test_request(db)
        transition_snapshot_request(
            db, workspace_id=7, request_id=reservation.request_id,
            target_status="RUNNING", actor_user_id=501,
            lease_owner="old-worker",
            lease_expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        )
        # The intentionally expired RUNNING lease is reclaimed by a unique retry.
        recovered = transition_snapshot_request(
            db, workspace_id=7, request_id=reservation.request_id,
            target_status="RUNNING", actor_user_id=501,
            lease_owner="new-worker",
            lease_expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
        )
        db.commit()
        assert recovered.attempt_count == 2

        with pytest.raises(SnapshotRevisionResolutionError, match="missing, expired, or no longer owned"):
            append_snapshot_revision(
                db, workspace_id=7, request_id=reservation.request_id,
                source_claim_hash="a" * 64,
                bundle_json={"worker": "old"},
                actor_user_id=501,
                lease_owner="old-worker",
            )
        db.rollback()
        revision = append_snapshot_revision(
            db, workspace_id=7, request_id=reservation.request_id,
            source_claim_hash="a" * 64,
            bundle_json={"worker": "new"},
            actor_user_id=501,
            lease_owner="new-worker",
        )
        db.commit()
        assert revision.source_claim_hash == "a" * 64
        assert revision.is_current is True
        with pytest.raises(SnapshotRevisionResolutionError, match="stale replay is fenced"):
            append_snapshot_revision(
                db, workspace_id=7, request_id=reservation.request_id,
                source_claim_hash="a" * 64,
                bundle_json={"worker": "old-replay"},
                actor_user_id=501,
                lease_owner="old-worker",
            )
    finally:
        db.close()
        engine.dispose()

def test_latest_snapshot_revision_identity_does_not_select_jsonb_payloads():
    class FakeQuery:
        def __init__(self, selected):
            self.selected = selected
            self.limit_value = None
            self.result = SimpleNamespace(
                revision_number=4,
                snapshot_revision_id="revision-previous",
                composite_snapshot_id="ucs-v2r:101:3:revision-previous",
            )

        def filter(self, *criteria):
            return self

        def order_by(self, *ordering):
            return self

        def limit(self, value):
            self.limit_value = value
            return self

        def first(self):
            return self.result

    class FakeDB:
        def query(self, *selected):
            self.selected = selected
            self.query_object = FakeQuery(selected)
            return self.query_object

    db = FakeDB()
    result = _latest_snapshot_revision_identity(
        db,
        workspace_id=7,
        claim_id=101,
        version_number=3,
    )

    assert result.revision_number == 4
    assert result.snapshot_revision_id == "revision-previous"
    assert result.composite_snapshot_id == "ucs-v2r:101:3:revision-previous"
    assert db.query_object.limit_value == 1
    selected_keys = {getattr(column, "key", None) for column in db.selected}
    assert selected_keys == {
        "revision_number",
        "snapshot_revision_id",
        "composite_snapshot_id",
    }
    assert "bundle_json" not in selected_keys
    assert "trust_projection_json" not in selected_keys
    assert "public_claim_directory_projection_json" not in selected_keys

