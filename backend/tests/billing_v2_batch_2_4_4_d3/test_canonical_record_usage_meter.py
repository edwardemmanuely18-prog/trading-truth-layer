from __future__ import annotations

import hashlib
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.models.evidence_registry import EvidenceRegistryModel
from app.services.entitlements_v2 import canonical_record_capacity as meter
from app.services.evidence_registry_v2.persistence.base import EvidenceRegistryPersistenceItem
from app.services.evidence_registry_v2.persistence.database import DatabaseEvidenceRegistryPersistence
from app.services.universal_evidence_adapter.synchronization.evidence_registry import (
    EvidenceLifecycle,
    EvidenceRegistryRecord,
    ProviderIdentity,
)


class FakeSession:
    pass


def _enable_all(monkeypatch):
    monkeypatch.setattr(settings, "TTL_BILLING_V2_ENABLED", True, raising=False)
    monkeypatch.setattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", True, raising=False)
    monkeypatch.setattr(settings, "TTL_USAGE_METERING_V2_ENABLED", True, raising=False)


def _records(count: int = 2, *, registered_at=None):
    stamp = registered_at or datetime(2026, 11, 29, 5, 30, tzinfo=timezone.utc)
    return [
        {
            "canonical_evidence_id": f"CE-PRIVATE-{index}",
            "workspace_id": 17,
            "evidence_hash": hashlib.sha256(f"evidence-{index}".encode()).hexdigest(),
            "evidence_type": "INSTITUTIONAL_SOURCE_RECORD",
            "registered_at": stamp + timedelta(seconds=index),
        }
        for index in range(count)
    ]


def test_all_three_flags_are_required(monkeypatch):
    _enable_all(monkeypatch)
    monkeypatch.setattr(settings, "TTL_USAGE_METERING_V2_ENABLED", False, raising=False)
    mapping_calls = []
    reservation_calls = []
    monkeypatch.setattr(meter, "require_validated_resource_mapping", lambda *a, **k: mapping_calls.append(True))
    monkeypatch.setattr(meter, "reserve_quota", lambda *a, **k: reservation_calls.append(True))

    assert meter.record_new_canonical_records(FakeSession(), workspace_id=17, records=_records()) is None
    assert mapping_calls == []
    assert reservation_calls == []


def test_new_rows_use_exact_mapping_shared_reservation_and_commit(monkeypatch):
    _enable_all(monkeypatch)
    db = FakeSession()
    calls = []
    monkeypatch.setattr(meter, "_resolve_actor_user_id", lambda session, actor: 73)

    def require_mapping(session, **kwargs):
        assert session is db
        calls.append(("mapping", kwargs))

    def reserve(session, **kwargs):
        assert session is db
        calls.append(("reserve", kwargs))
        return {"usage_reservation_id": "reservation-17", "idempotent_replay": False}

    def commit(session, **kwargs):
        assert session is db
        calls.append(("commit", kwargs))
        return {"usage_event_id": "event-17", "idempotent_replay": False}

    monkeypatch.setattr(meter, "require_validated_resource_mapping", require_mapping)
    monkeypatch.setattr(meter, "reserve_quota", reserve)
    monkeypatch.setattr(meter, "commit_quota_reservation", commit)

    result = meter.record_new_canonical_records(db, workspace_id=17, records=_records(3))

    assert [name for name, _ in calls] == ["mapping", "reserve", "commit"]
    assert calls[0][1] == {
        "entitlement_key": "quota.records.monthly",
        "resource_type": "operation",
        "resource_key": "v2_evidence_registry.newly_inserted_canonical_record",
    }
    reserve_args = calls[1][1]
    assert reserve_args["workspace_id"] == 17
    assert reserve_args["quota_key"] == "quota.records.monthly"
    assert reserve_args["requested_quantity"] == 3
    assert reserve_args["operation_key"] == "evidence.registry.accepted_canonical_record"
    assert reserve_args["actor_user_id"] == 73
    assert reserve_args["ttl_seconds"] == 900
    assert reserve_args["idempotency_key"].startswith("v2-canonical-records-v1:")
    assert len(reserve_args["idempotency_key"]) <= 200
    assert len(reserve_args["operation_reference"]) <= 200
    assert "CE-PRIVATE" not in reserve_args["operation_reference"]
    assert calls[2][1]["reservation_id"] == "reservation-17"
    assert calls[2][1]["committed_quantity"] == 3
    assert result == {
        "quota_key": "quota.records.monthly",
        "quantity": 3,
        "usage_reservation_id": "reservation-17",
        "usage_event_id": "event-17",
        "idempotent_replay": False,
    }


def test_batch_idempotency_is_order_independent_but_distinguishes_recreation():
    batch = _records(3)
    first = meter._batch_identity(workspace_id=17, records=batch)
    second = meter._batch_identity(workspace_id=17, records=list(reversed(batch)))
    recreated = meter._batch_identity(
        workspace_id=17,
        records=_records(3, registered_at=datetime(2026, 11, 29, 6, 0, tzinfo=timezone.utc)),
    )
    assert first == second
    assert first != recreated


def test_mapping_failure_fails_closed_before_reservation(monkeypatch):
    _enable_all(monkeypatch)
    monkeypatch.setattr(
        meter,
        "require_validated_resource_mapping",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("resource_mapping_not_exactly_validated")),
    )
    reservation_calls = []
    monkeypatch.setattr(meter, "reserve_quota", lambda *a, **k: reservation_calls.append(True))
    with pytest.raises(RuntimeError, match="resource_mapping_not_exactly_validated"):
        meter.record_new_canonical_records(FakeSession(), workspace_id=17, records=_records())
    assert reservation_calls == []




def test_cross_workspace_record_identity_is_rejected(monkeypatch):
    _enable_all(monkeypatch)
    record = _records(1)[0]
    record["workspace_id"] = 18
    mapping_calls = []
    monkeypatch.setattr(meter, "require_validated_resource_mapping", lambda *a, **k: mapping_calls.append(True))
    with pytest.raises(ValueError, match="cross-workspace"):
        meter.record_new_canonical_records(FakeSession(), workspace_id=17, records=[record])
    assert mapping_calls == []

def test_duplicate_identity_inside_meter_batch_is_rejected(monkeypatch):
    _enable_all(monkeypatch)
    duplicate = _records(1)[0]
    calls = []
    monkeypatch.setattr(meter, "require_validated_resource_mapping", lambda *a, **k: calls.append("mapping"))
    with pytest.raises(ValueError, match="duplicate durable identities"):
        meter.record_new_canonical_records(FakeSession(), workspace_id=17, records=[duplicate, duplicate])
    assert calls == ["mapping"]


def _item(canonical_id: str, evidence_hash: str, *, workspace_id: int = 17):
    record = EvidenceRegistryRecord(
        canonical_evidence_id=canonical_id,
        provider=ProviderIdentity(provider_name="meter-test", provider_platform="test"),
        workspace_id=workspace_id,
        provider_id=None,
        evidence_hash=evidence_hash,
        evidence_type="INSTITUTIONAL_SOURCE_RECORD",
        lifecycle=EvidenceLifecycle.REGISTERED,
        synchronization_batch="meter-batch",
        synchronization_session="meter-session",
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


def _persistence():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    EvidenceRegistryModel.__table__.create(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    return engine, DatabaseEvidenceRegistryPersistence(session_factory=factory)


def test_batch_boundary_meters_only_insert_returning_rows_before_commit(monkeypatch):
    import app.services.evidence_registry_v2.persistence.database as database_module

    engine, persistence = _persistence()
    calls = []

    def meter_hook(db, **kwargs):
        assert db.in_transaction()
        assert db.query(EvidenceRegistryModel).filter_by(workspace_id=17).count() == 1
        calls.append((db, kwargs))

    monkeypatch.setattr(database_module, "record_new_canonical_records", meter_hook)
    try:
        first = persistence.save_many_with_receipts([_item("CE-NEW", "a" * 64)])
        replay = persistence.save_many_with_receipts([_item("CE-REPLAY", "a" * 64)])
    finally:
        engine.dispose()

    assert set(first) == {"a" * 64}
    assert set(replay) == {"a" * 64}
    assert len(calls) == 1
    assert calls[0][1]["workspace_id"] == 17
    assert len(calls[0][1]["records"]) == 1
    assert calls[0][1]["records"][0]["canonical_evidence_id"] == "CE-NEW"


def test_single_record_boundary_meters_after_flush_before_commit(monkeypatch):
    import app.services.evidence_registry_v2.persistence.database as database_module

    engine, persistence = _persistence()
    calls = []

    def meter_hook(db, **kwargs):
        assert db.in_transaction()
        assert db.query(EvidenceRegistryModel).filter_by(canonical_evidence_id="CE-SINGLE").count() == 1
        calls.append(kwargs)

    monkeypatch.setattr(database_module, "record_new_canonical_records", meter_hook)
    item = _item("CE-SINGLE", "b" * 64)
    try:
        persistence.save(
            item.record,
            canonical_payload=item.canonical_payload,
            provenance_payload=item.provenance_payload,
            payload_hash=item.payload_hash,
            evidence_payload_size=item.evidence_payload_size,
        )
    finally:
        engine.dispose()

    assert len(calls) == 1
    assert calls[0]["workspace_id"] == 17
    assert len(calls[0]["records"]) == 1
    assert calls[0]["records"][0]["canonical_evidence_id"] == "CE-SINGLE"


def test_meter_failure_rolls_back_new_canonical_registry_row(monkeypatch):
    import app.services.evidence_registry_v2.persistence.database as database_module

    engine, persistence = _persistence()
    monkeypatch.setattr(
        database_module,
        "record_new_canonical_records",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("quota_exceeded")),
    )
    try:
        with pytest.raises(RuntimeError, match="quota_exceeded"):
            persistence.save_many_with_receipts([_item("CE-ROLLBACK", "c" * 64)])
        assert persistence.get("CE-ROLLBACK") is None
    finally:
        engine.dispose()


def test_meter_failure_rolls_back_single_canonical_registry_row(monkeypatch):
    import app.services.evidence_registry_v2.persistence.database as database_module

    engine, persistence = _persistence()
    monkeypatch.setattr(
        database_module,
        "record_new_canonical_records",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("quota_exceeded")),
    )
    item = _item("CE-ROLLBACK-SINGLE", "d" * 64)
    try:
        with pytest.raises(RuntimeError, match="quota_exceeded"):
            persistence.save(
                item.record,
                canonical_payload=item.canonical_payload,
                provenance_payload=item.provenance_payload,
                payload_hash=item.payload_hash,
                evidence_payload_size=item.evidence_payload_size,
            )
        assert persistence.get("CE-ROLLBACK-SINGLE") is None
    finally:
        engine.dispose()


def test_repository_source_wires_meter_before_both_persistence_commits():
    import ast

    source_path = Path(__file__).resolve().parents[2] / "app" / "services" / "evidence_registry_v2" / "persistence" / "database.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    persistence_class = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef) and node.name == "DatabaseEvidenceRegistryPersistence"
    )
    methods = {
        node.name: node
        for node in persistence_class.body
        if isinstance(node, ast.FunctionDef)
    }
    for method_name in ("save", "save_many_with_receipts"):
        method = methods[method_name]
        calls = []
        for node in ast.walk(method):
            if not isinstance(node, ast.Call):
                continue
            if isinstance(node.func, ast.Attribute):
                calls.append((node.func.attr, node.lineno))
            elif isinstance(node.func, ast.Name):
                calls.append((node.func.id, node.lineno))
        meter_lines = [line for name, line in calls if name == "record_new_canonical_records"]
        commit_lines = [line for name, line in calls if name == "commit"]
        assert meter_lines and commit_lines
        assert min(meter_lines) < max(commit_lines)


def test_legacy_dialect_meters_every_flushed_model_and_rolls_back_bad_identity(monkeypatch):
    """The non-PG compatibility path must not skip rows lacking receipt hashes."""
    import app.services.evidence_registry_v2.persistence.database as database_module
    from types import SimpleNamespace

    engine, persistence = _persistence()
    db = persistence.session_factory()
    monkeypatch.setattr(persistence, "_session", lambda: db)
    real_get_bind = db.get_bind

    def legacy_get_bind(*args, **kwargs):
        if args or kwargs:
            return real_get_bind(*args, **kwargs)
        return SimpleNamespace(dialect=SimpleNamespace(name="legacy_test_dialect"))

    monkeypatch.setattr(db, "get_bind", legacy_get_bind)
    monkeypatch.setattr(meter, "canonical_record_metering_enabled", lambda: True)
    monkeypatch.setattr(meter, "require_validated_resource_mapping", lambda *a, **k: None)
    monkeypatch.setattr(meter, "_resolve_actor_user_id", lambda *a, **k: None)

    # Empty evidence hashes are malformed billable identities. Passing the
    # flushed ORM model to the meter must fail closed and roll back the row;
    # a receipt-only projection would silently omit it and undercount.
    item = _item("CE-EMPTY-HASH-LEGACY", "")
    try:
        with pytest.raises(ValueError, match="requires a bounded evidence_hash"):
            persistence.save_many_with_receipts([item])
        check = persistence.session_factory()
        try:
            assert check.query(EvidenceRegistryModel).filter_by(
                canonical_evidence_id="CE-EMPTY-HASH-LEGACY"
            ).first() is None
        finally:
            check.close()
    finally:
        db.close()
        engine.dispose()
