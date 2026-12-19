from __future__ import annotations

from datetime import datetime, timezone
import hashlib

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models.evidence_registry import EvidenceRegistryModel
from app.services.evidence_registry_v2.persistence.base import EvidenceRegistryPersistenceItem
from app.services.evidence_registry_v2.persistence.database import DatabaseEvidenceRegistryPersistence
from app.services.universal_evidence_adapter.synchronization.evidence_registry import (
    EvidenceLifecycle,
    EvidenceRegistryRecord,
    ProviderIdentity,
)


def _item(canonical_id: str, evidence_hash: str, *, workspace_id: int = 7, evidence_type: str = "INSTITUTIONAL_SOURCE_RECORD") -> EvidenceRegistryPersistenceItem:
    record = EvidenceRegistryRecord(
        canonical_evidence_id=canonical_id,
        provider=ProviderIdentity(provider_name="test-provider", provider_platform="test"),
        workspace_id=workspace_id,
        provider_id=None,
        evidence_hash=evidence_hash,
        evidence_type=evidence_type,
        lifecycle=EvidenceLifecycle.REGISTERED,
        synchronization_batch="batch-test",
        synchronization_session="session-test",
        registered_at=datetime.now(timezone.utc),
        metadata={"test_only": True},
    )
    return EvidenceRegistryPersistenceItem(
        record=record,
        canonical_payload={"test_only": True},
        provenance_payload={"lineage": []},
        payload_hash=evidence_hash,
        evidence_payload_size=1,
    )


def _persistence(*, registry_batch_event_writer=None):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    EvidenceRegistryModel.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    return engine, DatabaseEvidenceRegistryPersistence(
        session_factory=session_factory,
        registry_batch_event_writer=registry_batch_event_writer,
    )


def test_save_many_with_receipts_avoids_preinsert_select_for_new_rows():
    engine, persistence = _persistence()
    select_statements: list[str] = []

    def count_selects(_conn, _cursor, statement, _parameters, _context, _executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            select_statements.append(statement)

    event.listen(engine, "before_cursor_execute", count_selects)
    try:
        receipts = persistence.save_many_with_receipts([
            _item("CE-RAW-A", "a" * 64),
            _item("CE-RAW-B", "b" * 64),
        ])
    finally:
        event.remove(engine, "before_cursor_execute", count_selects)

    assert len(select_statements) == 0
    assert set(receipts) == {"a" * 64, "b" * 64}
    assert receipts["a" * 64]["canonical_evidence_id"] == "CE-RAW-A"
    assert receipts["a" * 64]["workspace_id"] == 7
    assert receipts["a" * 64]["evidence_type"] == "INSTITUTIONAL_SOURCE_RECORD"

    # Independent readback is deliberately outside the measured operation and
    # proves that returned commit receipts correspond to durable rows.
    persisted = persistence.get_receipts_by_evidence_hashes(
        ("a" * 64, "b" * 64), workspace_id=7,
    )
    assert {key: value["canonical_evidence_id"] for key, value in persisted.items()} == {
        key: value["canonical_evidence_id"] for key, value in receipts.items()
    }
    engine.dispose()


def test_save_many_with_receipts_returns_existing_workspace_receipt_for_idempotent_retry():
    engine, persistence = _persistence()
    first = persistence.save_many_with_receipts([_item("CE-RAW-A", "a" * 64)])

    retry = persistence.save_many_with_receipts([_item("CE-RAW-RETRY", "a" * 64)])

    assert retry["a" * 64]["canonical_evidence_id"] == first["a" * 64]["canonical_evidence_id"] == "CE-RAW-A"
    assert len(persistence.workspace_records(7)) == 1
    engine.dispose()


def test_same_hash_remains_isolated_between_workspaces():
    engine, persistence = _persistence()
    workspace_7 = persistence.save_many_with_receipts([_item("CE-WS7", "c" * 64, workspace_id=7)])
    workspace_8 = persistence.save_many_with_receipts([_item("CE-WS8", "c" * 64, workspace_id=8)])

    assert workspace_7["c" * 64]["canonical_evidence_id"] == "CE-WS7"
    assert workspace_8["c" * 64]["canonical_evidence_id"] == "CE-WS8"
    assert workspace_7["c" * 64]["workspace_id"] == 7
    assert workspace_8["c" * 64]["workspace_id"] == 8
    engine.dispose()


def test_large_batch_uses_bounded_conflict_safe_inserts_without_losing_receipts():
    engine, persistence = _persistence()
    select_statements: list[str] = []

    def count_selects(_conn, _cursor, statement, _parameters, _context, _executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            select_statements.append(statement)

    items = [
        _item(f"CE-LARGE-{index:04d}", hashlib.sha256(f"hash-{index}".encode()).hexdigest())
        for index in range(401)
    ]
    event.listen(engine, "before_cursor_execute", count_selects)
    try:
        receipts = persistence.save_many_with_receipts(items)
    finally:
        event.remove(engine, "before_cursor_execute", count_selects)

    assert len(select_statements) == 0
    assert len(receipts) == 401
    assert receipts[hashlib.sha256(b"hash-400").hexdigest()]["canonical_evidence_id"] == "CE-LARGE-0400"
    engine.dispose()



def test_canonical_id_collision_does_not_return_a_false_receipt():
    engine, persistence = _persistence()
    persistence.save_many_with_receipts([_item("CE-COLLISION", "d" * 64)])

    # The canonical ID is globally occupied by a different hash. Conflict-safe
    # insert must not pretend the second hash was durably registered.
    result = persistence.save_many_with_receipts([_item("CE-COLLISION", "e" * 64)])

    assert "e" * 64 not in result
    assert len(persistence.workspace_records(7)) == 1
    engine.dispose()


def test_duplicate_hash_inside_one_batch_is_inserted_once():
    engine, persistence = _persistence()
    receipts = persistence.save_many_with_receipts([
        _item("CE-DUP-A", "f" * 64),
        _item("CE-DUP-B", "f" * 64),
    ])

    assert set(receipts) == {"f" * 64}
    assert len(persistence.workspace_records(7)) == 1
    assert receipts["f" * 64]["canonical_evidence_id"] == "CE-DUP-A"
    engine.dispose()


def test_duplicate_canonical_id_with_distinct_hash_aborts_batch():
    engine, persistence = _persistence()

    try:
        persistence.save_many_with_receipts([
            _item("CE-DUP-ID", "1" * 64),
            _item("CE-DUP-ID", "2" * 64),
        ])
    except ValueError as exc:
        assert "repeated canonical_evidence_id" in str(exc)
    else:
        raise AssertionError("duplicate canonical ID should reject the full batch")

    assert len(persistence.workspace_records(7)) == 0
    engine.dispose()


def test_batch_session_scope_reuses_one_session_for_prefetch_and_insert():
    engine, persistence = _persistence()
    original_factory = persistence.session_factory
    created_sessions: list[object] = []

    def counting_session_factory():
        session = original_factory()
        created_sessions.append(session)
        return session

    persistence.session_factory = counting_session_factory
    statements: list[str] = []

    def capture_statements(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement.strip())

    event.listen(engine, "before_cursor_execute", capture_statements)
    try:
        with persistence.batch_session_scope():
            found = persistence.existing_hashes(["a" * 64], workspace_id=7)
            assert found == set()
            receipts = persistence.save_many_with_receipts([
                _item("CE-SCOPED-BATCH", "a" * 64),
            ])
    finally:
        event.remove(engine, "before_cursor_execute", capture_statements)

    assert len(created_sessions) == 1
    assert set(receipts) == {"a" * 64}
    # One scoped prefetch SELECT and the conflict-safe INSERT ... RETURNING;
    # no extra session checkout/readback occurs for newly inserted rows.
    normalized = [statement.upper() for statement in statements]
    assert sum(statement.startswith("SELECT") for statement in normalized) == 1
    assert sum(statement.startswith("INSERT") for statement in normalized) == 1
    assert any("ON CONFLICT" in statement for statement in normalized)

    # The scope reset is verified by an independent read in a new Session.
    persisted = persistence.get_receipts_by_evidence_hashes(
        ("a" * 64,), workspace_id=7,
    )
    assert persisted["a" * 64]["canonical_evidence_id"] == "CE-SCOPED-BATCH"
    assert len(created_sessions) == 2
    engine.dispose()


def test_nested_batch_session_scope_reuses_outer_session():
    engine, persistence = _persistence()
    original_factory = persistence.session_factory
    created_sessions: list[object] = []

    def counting_session_factory():
        session = original_factory()
        created_sessions.append(session)
        return session

    persistence.session_factory = counting_session_factory

    with persistence.batch_session_scope():
        outer = persistence._session()
        with persistence.batch_session_scope():
            inner = persistence._session()
            assert inner is outer

    assert len(created_sessions) == 1
    engine.dispose()


def test_synchronize_batch_enters_registry_batch_scope(monkeypatch):
    from contextlib import contextmanager

    import app.services.evidence_registry_v2.persistence.database as database_module
    from app.services.universal_evidence_adapter.synchronization.synchronizer import (
        EvidenceSynchronizer,
    )

    calls: list[str] = []

    class ScopedPersistence:
        @contextmanager
        def batch_session_scope(self):
            calls.append("enter")
            try:
                yield None
            finally:
                calls.append("exit")

    monkeypatch.setattr(
        database_module,
        "database_evidence_registry_persistence",
        ScopedPersistence(),
    )
    synchronizer = object.__new__(EvidenceSynchronizer)
    synchronizer._synchronize_batch_scoped = lambda evidences: ("processed", tuple(evidences))

    result = synchronizer.synchronize_batch(["one", "two"])

    assert result == ("processed", ("one", "two"))
    assert calls == ["enter", "exit"]



def test_registry_batch_event_writer_receives_only_rows_inserted_by_this_transaction():
    captured = []

    def capture(_db, *, workspace_id, records):
        captured.append((workspace_id, tuple(records)))

    engine, persistence = _persistence(registry_batch_event_writer=capture)
    try:
        persistence.save_many_with_receipts([
            _item("CE-BATCH-A", "a" * 64),
            _item("CE-BATCH-B", "b" * 64),
        ])
        assert len(captured) == 1
        assert captured[0][0] == 7
        assert {
            item.record.canonical_evidence_id for item in captured[0][1]
        } == {"CE-BATCH-A", "CE-BATCH-B"}

        # An idempotent retry returns existing durable receipts but has no
        # INSERT-returned rows, so it must not emit another batch event.
        retry = persistence.save_many_with_receipts([
            _item("CE-BATCH-A-RETRY", "a" * 64),
            _item("CE-BATCH-B-RETRY", "b" * 64),
        ])
        assert set(retry) == {"a" * 64, "b" * 64}
        assert len(captured) == 1
    finally:
        engine.dispose()


def test_event_write_failure_rolls_back_the_registry_batch():
    def fail(_db, *, workspace_id, records):
        raise RuntimeError("event write rejected")

    engine, persistence = _persistence(registry_batch_event_writer=fail)
    try:
        try:
            persistence.save_many_with_receipts([
                _item("CE-ROLLBACK-A", "c" * 64),
            ])
        except RuntimeError as exc:
            assert "event write rejected" in str(exc)
        else:
            raise AssertionError("failed Event Intelligence write must abort Registry transaction")

        assert persistence.workspace_records(7) == []
    finally:
        engine.dispose()
