from datetime import datetime, timezone
from hashlib import sha256
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.schema import CreateTable
from sqlalchemy.orm import sessionmaker

from app.core.db import Base
from app.models.audit_event import AuditEvent
from app.models.institutional_evidence_connectivity import (
    IECConnectionEventModel,
    IECEventDeliveryOutboxModel,
    IECInstitutionalProfileModel,
)
from institutional_evidence_connectivity.contracts.common import ContractValidationError
from institutional_evidence_connectivity.contracts.events import ConnectionEvent
from institutional_evidence_connectivity.contracts.topology import InstitutionalProfile
from institutional_evidence_connectivity.persistence import IECRecordRepository, SQLAlchemyTopologyRepository
from institutional_evidence_connectivity.event_delivery import IECEventDeliveryDispatcher


class FakeTemporalSink:
    def __init__(self):
        self.events = {}

    def record_event(self, **kwargs):
        key = kwargs["idempotency_key"]
        event_id = "tevt:iec:" + sha256(key.encode("utf-8")).hexdigest()[:48]
        comparable = {
            k: v for k, v in kwargs.items()
            if k not in {"idempotency_key"}
        }
        previous = self.events.get(event_id)
        if previous is not None and previous != comparable:
            raise AssertionError("non-idempotent Temporal Trust replay")
        self.events[event_id] = comparable
        return SimpleNamespace(event=SimpleNamespace(event_id=event_id))


def _session_factory():
    engine = create_engine("sqlite://", future=True)
    Base.metadata.create_all(
        engine,
        tables=[
            IECInstitutionalProfileModel.__table__,
            IECConnectionEventModel.__table__,
            IECEventDeliveryOutboxModel.__table__,
            AuditEvent.__table__,
        ],
    )
    return engine, sessionmaker(bind=engine, expire_on_commit=False, future=True)


def test_audit_provenance_constraint_compiles_for_postgresql_and_sqlite():
    postgres_ddl = str(
        CreateTable(AuditEvent.__table__).compile(dialect=postgresql.dialect())
    )
    sqlite_ddl = str(
        CreateTable(AuditEvent.__table__).compile(dialect=sqlite.dialect())
    )

    # PostgreSQL semantics remain unchanged; SQLite receives its REGEXP operator.
    assert "workspace_id ~ '^[1-9][0-9]*$'" in postgres_ddl
    assert "workspace_id REGEXP '^[1-9][0-9]*$'" in sqlite_ddl


def test_audit_provenance_check_rejects_malformed_workspace_id_in_sqlite():
    engine, Session = _session_factory()
    try:
        with Session.begin() as db:
            db.execute(AuditEvent.__table__.insert().values(
                event_type="TEST_EVENT",
                entity_type="test",
                entity_id="valid-workspace",
                workspace_id="7",
                provenance_scope="WORKSPACE",
            ))
        try:
            with Session.begin() as db:
                db.execute(AuditEvent.__table__.insert().values(
                    event_type="TEST_EVENT",
                    entity_type="test",
                    entity_id="invalid-workspace",
                    workspace_id="7x",
                    provenance_scope="WORKSPACE",
                ))
        except IntegrityError as exc:
            assert "ck_audit_events_provenance_scope" in str(exc.orig)
        else:
            raise AssertionError("database check must reject malformed workspace identifiers")
    finally:
        engine.dispose()



def _profile(workspace_id=7001, profile_id="profile-outbox-test"):
    now = datetime.now(timezone.utc)
    return InstitutionalProfile(
        institutional_profile_id=profile_id,
        workspace_id=workspace_id,
        legal_name="Synthetic IEC Outbox Test",
        institution_type="TEST",
        jurisdiction="TEST",
        operating_model="SMOKE_TEST",
        metadata={"synthetic": True},
        created_at=now,
        updated_at=now,
    )


def _event(*, workspace_id=7001, profile_id="profile-outbox-test", event_id="iec-event:outbox-test", metadata=None):
    return ConnectionEvent(
        event_id=event_id,
        workspace_id=workspace_id,
        institutional_profile_id=profile_id,
        event_type="SOURCE_CAPABILITY_CHANGED",
        occurred_at=datetime.now(timezone.utc),
        actor_type="TEST",
        actor_ref="synthetic-test",
        before_state={"state": "OLD"},
        after_state={"state": "NEW"},
        reason="synthetic outbox test",
        correlation_id="corr-outbox-test",
        metadata=metadata or {},
    )


def test_event_persistence_atomically_enqueues_audit_and_explicit_temporal_delivery():
    engine, Session = _session_factory()
    try:
        SQLAlchemyTopologyRepository(session_factory=Session).put_profile(_profile())
        event = _event(metadata={
            "temporal_forward": True,
            "temporal_materiality": "NON_MATERIAL",
            "temporal_dependency_key": "iec-source:outbox-test",
        })
        IECRecordRepository(session_factory=Session).add_event(event)

        with Session() as db:
            deliveries = db.query(IECEventDeliveryOutboxModel).filter_by(event_id=event.event_id).all()
            assert {row.destination for row in deliveries} == {"AUDIT", "TEMPORAL_TRUST"}
            assert all(row.status == "PENDING" for row in deliveries)
    finally:
        engine.dispose()


def test_dispatcher_forwards_audit_and_temporal_events_idempotently():
    engine, Session = _session_factory()
    temporal_sink = FakeTemporalSink()
    try:
        SQLAlchemyTopologyRepository(session_factory=Session).put_profile(_profile())
        event = _event(metadata={
            "temporal_forward": True,
            "temporal_materiality": "NON_MATERIAL",
            "temporal_dependency_key": "iec-source:outbox-test",
        })
        repo = IECRecordRepository(session_factory=Session)
        repo.add_event(event)
        dispatcher = IECEventDeliveryDispatcher(
            session_factory=Session,
            temporal_service_factory=lambda db: temporal_sink,
        )

        result = dispatcher.dispatch_pending(workspace_id=event.workspace_id, limit=10)
        assert result["delivered_count"] == 2
        assert result["retried_count"] == 0

        with Session() as db:
            audit_rows = db.query(AuditEvent).filter_by(
                entity_type="IEC_CONNECTION_EVENT", entity_id=event.event_id
            ).all()
            assert len(audit_rows) == 1
            deliveries = db.query(IECEventDeliveryOutboxModel).filter_by(event_id=event.event_id).all()
            assert all(row.status == "DELIVERED" for row in deliveries)
            temporal_delivery = next(row for row in deliveries if row.destination == "TEMPORAL_TRUST")
            temporal_delivery.status = "RETRY"
            db.commit()

        replay = dispatcher.dispatch_pending(workspace_id=event.workspace_id, limit=10)
        assert replay["delivered_count"] == 1
        assert len(temporal_sink.events) == 1
        deterministic_id = "tevt:iec:" + sha256(event.event_id.encode("utf-8")).hexdigest()[:48]
        assert deterministic_id in temporal_sink.events

        with Session() as db:
            audit_rows = db.query(AuditEvent).filter_by(
                entity_type="IEC_CONNECTION_EVENT", entity_id=event.event_id
            ).all()
            assert len(audit_rows) == 1
    finally:
        engine.dispose()


def test_event_without_explicit_temporal_materiality_only_enqueues_audit():
    engine, Session = _session_factory()
    try:
        SQLAlchemyTopologyRepository(session_factory=Session).put_profile(_profile())
        event = _event(event_id="iec-event:audit-only")
        IECRecordRepository(session_factory=Session).add_event(event)
        with Session() as db:
            rows = db.query(IECEventDeliveryOutboxModel).filter_by(event_id=event.event_id).all()
            assert [row.destination for row in rows] == ["AUDIT"]
    finally:
        engine.dispose()


def test_temporal_forward_flag_requires_explicit_materiality_and_dependency_key():
    engine, Session = _session_factory()
    try:
        SQLAlchemyTopologyRepository(session_factory=Session).put_profile(_profile())
        event = _event(event_id="iec-event:invalid-temporal", metadata={"temporal_forward": True})
        with pytest.raises(ContractValidationError):
            IECRecordRepository(session_factory=Session).add_event(event)
        with Session() as db:
            assert db.get(IECConnectionEventModel, event.event_id) is None
            assert db.query(IECEventDeliveryOutboxModel).count() == 0
    finally:
        engine.dispose()
