from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.db import Base
from app.models.evidence_registry import EvidenceRegistryModel
from app.services.data_governance_v2.registration_context import (
    REGISTRATION_CONTEXT_METADATA_KEY,
    REGISTERED_EVIDENCE_RECORD_TYPE,
    attach_registered_evidence_context,
    resolve_registered_evidence_context,
)
from app.services.evidence_registry_v2.persistence.base import EvidenceRegistryPersistenceItem
from app.services.evidence_registry_v2.persistence.database import DatabaseEvidenceRegistryPersistence
from app.services.universal_evidence_adapter.synchronization.evidence_registry import (
    EvidenceLifecycle,
    EvidenceRegistryRecord,
    ProviderIdentity,
)


@pytest.fixture(autouse=True)
def _isolate_entitlement_meter(monkeypatch):
    """Keep the tests focused on DG/Registry writes, not Billing quota tables."""
    import app.services.evidence_registry_v2.persistence.database as persistence_module

    monkeypatch.setattr(
        persistence_module,
        "record_new_canonical_records",
        lambda *args, **kwargs: None,
    )


def _resolver_payload(workspace_id: int, *, status: str = "UNCLASSIFIED") -> dict:
    classified = status == "CLASSIFIED"
    return {
        "schema_version": "1.0",
        "workspace_id": workspace_id,
        "record_type_code": REGISTERED_EVIDENCE_RECORD_TYPE,
        "catalogue_status": "ACTIVE_AND_EFFECTIVE",
        "classification_status": status,
        "classification_level": "CONFIDENTIAL" if classified else None,
        "sensitivity_level": "RESTRICTED" if classified else None,
        "assignment_version": 3 if classified else None,
        "source_mapping_status": "MAPPED_METADATA_ONLY",
        "source_mapping_binding_status": "MATCH",
        "record_path_status": "READY_METADATA_ONLY" if classified else "CLASSIFICATION_REQUIRED",
        "activation_enabled": False,
        "catalogue_default_used": False,
    }


def _record(workspace_id: int, suffix: str = "a") -> EvidenceRegistryRecord:
    return EvidenceRegistryRecord(
        canonical_evidence_id=f"CE-DG02B-{workspace_id}-{suffix}",
        provider=ProviderIdentity(
            provider_name="SYNTHETIC_PROVIDER",
            provider_platform="SYNTHETIC_PLATFORM",
        ),
        workspace_id=workspace_id,
        provider_id=f"synthetic:{suffix}",
        evidence_hash=hashlib.sha256(f"dg02b:{workspace_id}:{suffix}".encode()).hexdigest(),
        evidence_type="TRADE",
        evidence_version=1,
        lifecycle=EvidenceLifecycle.REGISTERED,
        synchronization_batch="DG02B_TEST_BATCH",
        synchronization_session="DG02B_TEST_SESSION",
        registered_at=datetime.now(timezone.utc),
        metadata={"source_marker": "SYNTHETIC_FIXTURE_ONLY"},
    )


class _FakeBind:
    class _Dialect:
        name = "postgresql"

    dialect = _Dialect()


class _FakeScopeResult:
    def __init__(self, payload):
        self.payload = payload

    def mappings(self):
        return self

    def first(self):
        return self.payload


class _FakeResolverSession:
    def __init__(self, *, user_id="41", workspace_id="3"):
        self.user_id = user_id
        self.workspace_id = workspace_id

    def get_bind(self):
        return _FakeBind()

    def execute(self, _statement):
        if not self.user_id or not self.workspace_id:
            return _FakeScopeResult(None)
        return _FakeScopeResult({"user_id": self.user_id, "workspace_id": self.workspace_id})


def test_resolver_uses_exact_registered_evidence_family_and_workspace():
    calls = []
    workspace_id = 8103
    fake = _FakeResolverSession(workspace_id=str(workspace_id))

    def resolver(db, *, workspace_id, record_type_code):
        calls.append((db, workspace_id, record_type_code))
        return {**_resolver_payload(workspace_id), "unapproved_secret_field": "must_not_escape"}

    result = resolve_registered_evidence_context(
        fake,
        workspace_id=workspace_id,
        resolver=resolver,
    )

    assert calls == [(fake, workspace_id, "REGISTERED_EVIDENCE")]
    assert result["workspace_id"] == workspace_id
    assert result["classification_status"] == "UNCLASSIFIED"
    assert result["classification_level"] is None
    assert result["sensitivity_level"] is None
    assert result["assignment_version"] is None
    assert result["catalogue_default_used"] is False
    assert result["activation_enabled"] is False
    assert "unapproved_secret_field" not in result




@pytest.mark.parametrize("workspace_id", [True, 0, -1, "03", 3.0, None])
def test_resolver_rejects_noncanonical_workspace_identity(workspace_id):
    with pytest.raises((TypeError, ValueError)):
        resolve_registered_evidence_context(
            _FakeResolverSession(workspace_id="3"),
            workspace_id=workspace_id,
            resolver=lambda db, **kwargs: _resolver_payload(3),
        )


def test_classified_resolver_context_preserves_explicit_assignment_version():
    result = resolve_registered_evidence_context(
        _FakeResolverSession(workspace_id="8104"),
        workspace_id=8104,
        resolver=lambda db, **kwargs: _resolver_payload(8104, status="CLASSIFIED"),
    )
    assert result["classification_status"] == "CLASSIFIED"
    assert result["classification_level"] == "CONFIDENTIAL"
    assert result["sensitivity_level"] == "RESTRICTED"
    assert result["assignment_version"] == 3


@pytest.mark.parametrize(
    "payload, error",
    [
        ({**_resolver_payload(3), "workspace_id": 4}, "WORKSPACE_MISMATCH"),
        ({**_resolver_payload(3), "record_type_code": "TRADING_RECORD"}, "RECORD_TYPE_MISMATCH"),
        ({**_resolver_payload(3), "catalogue_status": "NOT_FOUND"}, "CATALOGUE_STATE_INVALID"),
        ({**_resolver_payload(3), "catalogue_default_used": True}, "DEFAULT_FALLBACK_FORBIDDEN"),
        ({**_resolver_payload(3), "activation_enabled": True}, "ACTIVATION_FORBIDDEN"),
        ({**_resolver_payload(3), "classification_level": "INTERNAL"}, "MUST_NOT_USE_DEFAULTS"),
    ],
)
def test_resolver_rejects_mismatched_or_unsafe_context(payload, error):
    with pytest.raises(RuntimeError, match=error):
        resolve_registered_evidence_context(
            _FakeResolverSession(workspace_id="3"),
            workspace_id=3,
            resolver=lambda db, **kwargs: payload,
        )




def test_inactive_catalogue_state_is_recorded_without_default_or_activation():
    payload = {
        **_resolver_payload(3),
        "catalogue_status": "INACTIVE",
        "classification_status": "NOT_APPLICABLE",
        "classification_level": None,
        "sensitivity_level": None,
        "assignment_version": None,
        "record_path_status": "CATALOGUE_INACTIVE",
    }
    result = resolve_registered_evidence_context(
        _FakeResolverSession(workspace_id="3"),
        workspace_id=3,
        resolver=lambda db, **kwargs: payload,
    )
    assert result["catalogue_status"] == "INACTIVE"
    assert result["classification_status"] == "NOT_APPLICABLE"
    assert result["catalogue_default_used"] is False
    assert result["activation_enabled"] is False


def test_non_postgresql_test_store_does_not_issue_unavailable_dg_sql():
    class SQLiteSession:
        class Bind:
            class Dialect:
                name = "sqlite"
            dialect = Dialect()
        def get_bind(self):
            return self.Bind()

    assert resolve_registered_evidence_context(SQLiteSession(), workspace_id=4) is None


def test_postgresql_resolver_requires_verified_rls_user_and_exact_workspace():
    with pytest.raises(RuntimeError, match="VERIFIED_WORKSPACE_RLS_CONTEXT_REQUIRED"):
        resolve_registered_evidence_context(
            _FakeResolverSession(user_id=None, workspace_id=None),
            workspace_id=3,
            resolver=lambda db, **kwargs: _resolver_payload(3),
        )

    with pytest.raises(RuntimeError, match="VERIFIED_WORKSPACE_RLS_CONTEXT_MISMATCH"):
        resolve_registered_evidence_context(
            _FakeResolverSession(user_id="41", workspace_id="4"),
            workspace_id=3,
            resolver=lambda db, **kwargs: _resolver_payload(3),
        )


def test_postgresql_bind_failures_do_not_silently_skip_dg_context():
    class UnboundSession:
        def get_bind(self):
            raise RuntimeError("SESSION_BIND_UNAVAILABLE")

    with pytest.raises(RuntimeError, match="SESSION_BIND_UNAVAILABLE"):
        resolve_registered_evidence_context(UnboundSession(), workspace_id=3)


def test_metadata_attachment_is_copy_only_and_does_not_overwrite_reserved_key():
    source = {"source_marker": "SYNTHETIC_FIXTURE_ONLY"}
    context = resolve_registered_evidence_context(
        _FakeResolverSession(workspace_id="99"),
        workspace_id=99,
        resolver=lambda db, **kwargs: _resolver_payload(99),
    )
    attached = attach_registered_evidence_context(source, context)

    assert REGISTRATION_CONTEXT_METADATA_KEY in attached
    assert source == {"source_marker": "SYNTHETIC_FIXTURE_ONLY"}
    assert attached[REGISTRATION_CONTEXT_METADATA_KEY] == context

    with pytest.raises(RuntimeError, match="NAMESPACE_COLLISION"):
        attach_registered_evidence_context(
            {REGISTRATION_CONTEXT_METADATA_KEY: {"forged": True}},
            context,
        )

    with pytest.raises(RuntimeError, match="CONTEXT_FIELD_SET_INVALID"):
        attach_registered_evidence_context(source, {**context, "unapproved_secret_field": "x"})


def _sqlite_repository(tmp_path: Path, resolver):
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'dg02b_registry.sqlite3').as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    Base.metadata.create_all(bind=engine, tables=[EvidenceRegistryModel.__table__])
    session_factory = sessionmaker(
        bind=engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )
    repository = DatabaseEvidenceRegistryPersistence(
        session_factory=session_factory,
        governance_resolver=resolver,
    )
    return engine, session_factory, repository


def test_uea_single_write_persists_context_inside_same_operation_session(tmp_path):
    resolved_sessions = []
    created_sessions = []
    workspace_id = 771

    def session_factory():
        session = test_session_factory()
        created_sessions.append(session)
        return session

    # The resolver must receive the very same Session used by persistence.
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'dg02b_single.sqlite3').as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    Base.metadata.create_all(bind=engine, tables=[EvidenceRegistryModel.__table__])
    test_session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)

    def resolver(db, *, workspace_id, record_type_code):
        resolved_sessions.append(db)
        assert record_type_code == REGISTERED_EVIDENCE_RECORD_TYPE
        return _resolver_payload(workspace_id)

    repository = DatabaseEvidenceRegistryPersistence(
        session_factory=session_factory,
        governance_resolver=resolver,
    )
    record = _record(workspace_id)
    original_metadata = dict(record.metadata)
    canonical_payload = {"canonical_marker": "UNCHANGED"}
    provenance_payload = {"provenance_marker": "UNCHANGED"}

    try:
        repository.save(
            record,
            canonical_payload=canonical_payload,
            provenance_payload=provenance_payload,
        )
        assert len(created_sessions) == 1
        assert resolved_sessions == created_sessions
        with test_session_factory() as read_session:
            row = read_session.query(EvidenceRegistryModel).filter_by(
                canonical_evidence_id=record.canonical_evidence_id
            ).one()
            assert row.metadata_payload[REGISTRATION_CONTEXT_METADATA_KEY]["classification_status"] == "UNCLASSIFIED"
            assert row.metadata_payload[REGISTRATION_CONTEXT_METADATA_KEY]["workspace_id"] == workspace_id
            assert row.metadata_payload["source_marker"] == "SYNTHETIC_FIXTURE_ONLY"
            assert row.canonical_payload == canonical_payload
            assert row.provenance_payload == provenance_payload
        assert record.metadata == original_metadata
    finally:
        engine.dispose()


def test_uea_batch_resolves_once_for_exact_workspace_and_keeps_receipts_and_payloads(tmp_path):
    resolved_sessions = []
    created_sessions = []
    workspace_id = 772

    engine = create_engine(
        f"sqlite:///{(tmp_path / 'dg02b_batch.sqlite3').as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    Base.metadata.create_all(bind=engine, tables=[EvidenceRegistryModel.__table__])
    test_session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)

    def session_factory():
        session = test_session_factory()
        created_sessions.append(session)
        return session

    def resolver(db, *, workspace_id, record_type_code):
        resolved_sessions.append((db, workspace_id, record_type_code))
        return _resolver_payload(workspace_id, status="CLASSIFIED")

    repository = DatabaseEvidenceRegistryPersistence(
        session_factory=session_factory,
        governance_resolver=resolver,
    )
    record_a = _record(workspace_id, "a")
    record_b = _record(workspace_id, "b")
    items = [
        EvidenceRegistryPersistenceItem(record=record_a, canonical_payload={"a": 1}, provenance_payload={"p": "a"}),
        EvidenceRegistryPersistenceItem(record=record_b, canonical_payload={"b": 2}, provenance_payload={"p": "b"}),
    ]

    try:
        receipts = repository.save_many_with_receipts(items)
        assert len(resolved_sessions) == 1
        assert resolved_sessions[0][0] is created_sessions[0]
        assert resolved_sessions[0][1:] == (workspace_id, REGISTERED_EVIDENCE_RECORD_TYPE)
        assert set(receipts) == {record_a.evidence_hash, record_b.evidence_hash}
        with test_session_factory() as read_session:
            rows = read_session.query(EvidenceRegistryModel).filter_by(workspace_id=workspace_id).all()
            assert len(rows) == 2
            for row in rows:
                context = row.metadata_payload[REGISTRATION_CONTEXT_METADATA_KEY]
                assert context["classification_status"] == "CLASSIFIED"
                assert context["assignment_version"] == 3
                assert context["catalogue_default_used"] is False
                assert row.canonical_payload in ({"a": 1}, {"b": 2})
                assert row.provenance_payload in ({"p": "a"}, {"p": "b"})
    finally:
        engine.dispose()




def test_uea_batch_scope_reuses_the_existing_active_session(tmp_path):
    created_sessions = []
    resolver_sessions = []
    workspace_id = 773

    engine = create_engine(
        f"sqlite:///{(tmp_path / 'dg02b_batch_scope.sqlite3').as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    Base.metadata.create_all(bind=engine, tables=[EvidenceRegistryModel.__table__])
    test_session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)

    def session_factory():
        session = test_session_factory()
        created_sessions.append(session)
        return session

    def resolver(db, *, workspace_id, record_type_code):
        resolver_sessions.append(db)
        return _resolver_payload(workspace_id)

    repository = DatabaseEvidenceRegistryPersistence(
        session_factory=session_factory,
        governance_resolver=resolver,
    )
    try:
        with repository.batch_session_scope() as active_session:
            receipts = repository.save_many_with_receipts([
                EvidenceRegistryPersistenceItem(record=_record(workspace_id, "scope")),
            ])
            assert resolver_sessions == [active_session]
            assert len(receipts) == 1
        assert created_sessions == [active_session]
        with test_session_factory() as read_session:
            row = read_session.query(EvidenceRegistryModel).one()
            assert row.metadata_payload[REGISTRATION_CONTEXT_METADATA_KEY]["workspace_id"] == workspace_id
    finally:
        engine.dispose()


def test_idempotent_duplicate_batch_keeps_original_registration_context(tmp_path):
    resolver_calls = []
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'dg02b_duplicate.sqlite3').as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    Base.metadata.create_all(bind=engine, tables=[EvidenceRegistryModel.__table__])
    test_session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)

    def resolver(db, *, workspace_id, record_type_code):
        resolver_calls.append((workspace_id, record_type_code))
        # Simulate a later assignment version: an idempotent conflict must not
        # rewrite the original record's registration-time snapshot.
        version = len(resolver_calls) + 2
        payload = _resolver_payload(workspace_id, status="CLASSIFIED")
        payload["assignment_version"] = version
        return payload

    repository = DatabaseEvidenceRegistryPersistence(
        session_factory=test_session_factory,
        governance_resolver=resolver,
    )
    initial = _record(774, "first")
    duplicate = _record(774, "second")
    duplicate.evidence_hash = initial.evidence_hash
    try:
        first_receipts = repository.save_many_with_receipts([EvidenceRegistryPersistenceItem(record=initial)])
        assert resolver_calls == [(774, REGISTERED_EVIDENCE_RECORD_TYPE)]
        retry_receipts = repository.save_many_with_receipts([EvidenceRegistryPersistenceItem(record=duplicate)])
        assert resolver_calls == [
            (774, REGISTERED_EVIDENCE_RECORD_TYPE),
            (774, REGISTERED_EVIDENCE_RECORD_TYPE),
        ]
        assert retry_receipts[initial.evidence_hash]["canonical_evidence_id"] == initial.canonical_evidence_id
        with test_session_factory() as read_session:
            rows = read_session.query(EvidenceRegistryModel).filter_by(workspace_id=774).all()
            assert len(rows) == 1
            assert rows[0].metadata_payload[REGISTRATION_CONTEXT_METADATA_KEY]["assignment_version"] == 3
    finally:
        engine.dispose()


def test_mixed_workspace_batch_is_rejected_before_governance_resolution(tmp_path):
    resolver_calls = []
    engine, session_factory, repository = _sqlite_repository(
        tmp_path,
        lambda db, **kwargs: resolver_calls.append(kwargs) or _resolver_payload(kwargs["workspace_id"]),
    )
    try:
        with pytest.raises(ValueError, match="one non-null workspace_id"):
            repository.save_many_with_receipts([
                EvidenceRegistryPersistenceItem(record=_record(101, "a")),
                EvidenceRegistryPersistenceItem(record=_record(102, "b")),
            ])
        assert resolver_calls == []
    finally:
        engine.dispose()


def test_governance_resolution_failure_rolls_back_registry_write(tmp_path):
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'dg02b_failure.sqlite3').as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    Base.metadata.create_all(bind=engine, tables=[EvidenceRegistryModel.__table__])
    session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)

    def failing_resolver(db, **kwargs):
        raise RuntimeError("DG_RESOLUTION_UNAVAILABLE")

    repository = DatabaseEvidenceRegistryPersistence(
        session_factory=session_factory,
        governance_resolver=failing_resolver,
    )
    record = _record(991)
    try:
        with pytest.raises(RuntimeError, match="DG_RESOLUTION_UNAVAILABLE"):
            repository.save(record)
        with session_factory() as read_session:
            assert read_session.query(EvidenceRegistryModel).count() == 0
    finally:
        engine.dispose()
