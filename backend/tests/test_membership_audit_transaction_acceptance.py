from __future__ import annotations

from sqlalchemy import Column, Integer, MetaData, String, Table, func, select, update, create_engine
from sqlalchemy.orm import Session

from app.models.audit_event import AuditEvent
from app.services.audit_service import log_audit_event


def _engine_and_probe(tmp_path):
    database_path = tmp_path / "membership_audit_transaction_acceptance.sqlite3"
    engine = create_engine(
        "sqlite:///" + str(database_path).replace("\\", "/"),
        future=True,
        connect_args={"timeout": 10},
    )
    # Create the real application AuditEvent table and a disposable transaction
    # sentinel table. The sentinel is test-only and never touches application data.
    AuditEvent.__table__.create(engine)
    metadata = MetaData()
    membership_probe = Table(
        "ttl_membership_audit_transaction_probe",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("membership_status", String(24), nullable=False),
    )
    metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(
            membership_probe.insert().values(id=1, membership_status="active")
        )
    return engine, membership_probe


def _write_lifecycle_audit(db: Session, *, entity_id: str = "41"):
    return log_audit_event(
        db,
        event_type="workspace_membership_lifecycle_changed",
        entity_type="workspace_membership",
        entity_id=entity_id,
        actor_id="99",
        workspace_id="7",
        provenance_scope="WORKSPACE",
        old_state={"membership_status": "active", "membership_version": 3},
        new_state={"membership_status": "suspended", "membership_version": 4},
        metadata={"transition_source": "administration_v2_membership_lifecycle"},
        commit=False,
    )


def test_commit_false_is_visible_only_after_the_outer_transaction_commits(tmp_path):
    engine, _probe = _engine_and_probe(tmp_path)
    try:
        writer = Session(engine, autoflush=False, expire_on_commit=False)
        observer = Session(engine, autoflush=False, expire_on_commit=False)
        try:
            event_row = _write_lifecycle_audit(writer)
            assert event_row.id is not None
            assert writer.scalar(
                select(func.count()).select_from(AuditEvent).where(
                    AuditEvent.entity_id == "41"
                )
            ) == 1

            # commit=False must not commit independently of the caller.
            assert observer.scalar(
                select(func.count()).select_from(AuditEvent).where(
                    AuditEvent.entity_id == "41"
                )
            ) == 0
            observer.close()

            writer.commit()
            with Session(engine) as verifier:
                assert verifier.scalar(
                    select(func.count()).select_from(AuditEvent).where(
                        AuditEvent.entity_id == "41"
                    )
                ) == 1
        finally:
            writer.close()
            observer.close()
    finally:
        engine.dispose()


def test_membership_state_and_audit_event_roll_back_as_one_transaction(tmp_path):
    engine, membership_probe = _engine_and_probe(tmp_path)
    try:
        writer = Session(engine, autoflush=False, expire_on_commit=False)
        try:
            writer.execute(
                update(membership_probe)
                .where(membership_probe.c.id == 1)
                .values(membership_status="suspended")
            )
            _write_lifecycle_audit(writer, entity_id="42")
            assert writer.scalar(
                select(membership_probe.c.membership_status).where(
                    membership_probe.c.id == 1
                )
            ) == "suspended"
            assert writer.scalar(
                select(func.count()).select_from(AuditEvent).where(
                    AuditEvent.entity_id == "42"
                )
            ) == 1
            writer.rollback()
        finally:
            writer.close()

        with Session(engine) as verifier:
            assert verifier.scalar(
                select(membership_probe.c.membership_status).where(
                    membership_probe.c.id == 1
                )
            ) == "active"
            assert verifier.scalar(
                select(func.count()).select_from(AuditEvent).where(
                    AuditEvent.entity_id == "42"
                )
            ) == 0
    finally:
        engine.dispose()


def test_audit_flush_failure_rolls_back_the_caller_owned_transaction(tmp_path, monkeypatch):
    engine, membership_probe = _engine_and_probe(tmp_path)
    try:
        writer = Session(engine, autoflush=False, expire_on_commit=False)
        original_flush = writer.flush

        def reject_audit_flush(*args, **kwargs):
            if any(isinstance(row, AuditEvent) for row in writer.new):
                raise RuntimeError("synthetic_audit_insert_rejected")
            return original_flush(*args, **kwargs)

        monkeypatch.setattr(writer, "flush", reject_audit_flush)
        try:
            writer.execute(
                update(membership_probe)
                .where(membership_probe.c.id == 1)
                .values(membership_status="suspended")
            )
            try:
                _write_lifecycle_audit(writer, entity_id="43")
                writer.commit()
            except RuntimeError as exc:
                writer.rollback()
                assert "synthetic_audit_insert_rejected" in str(exc)
            else:
                raise AssertionError("Audit flush failure was not propagated")
        finally:
            writer.close()

        with Session(engine) as verifier:
            assert verifier.scalar(
                select(membership_probe.c.membership_status).where(
                    membership_probe.c.id == 1
                )
            ) == "active"
            assert verifier.scalar(
                select(func.count()).select_from(AuditEvent).where(
                    AuditEvent.entity_id == "43"
                )
            ) == 0
    finally:
        engine.dispose()
