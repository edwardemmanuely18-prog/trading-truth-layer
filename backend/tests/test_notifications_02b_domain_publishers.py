from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlalchemy.dialects import postgresql

from app.services.notifications_v2 import source_publisher
from app.services.provider_reporting_engine import notifications as reporting_adapter
from app.services.provider_source_context import notifications as psc_adapter


class _ScalarResult:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class _FakeDB:
    def __init__(self, *values):
        self.values = list(values)
        self.statements = []

    def execute(self, statement):
        self.statements.append(statement)
        if not self.values:
            raise AssertionError("Unexpected SQL statement")
        return _ScalarResult(self.values.pop(0))


def _scope(monkeypatch, *, workspace_id="42", user_id="17"):
    monkeypatch.setattr(
        source_publisher,
        "context_values",
        lambda _db: {"workspace_id": workspace_id, "user_id": user_id},
    )


def _enqueue(monkeypatch, calls):
    notification_id = UUID("a5e31c5d-3c70-4b62-9d44-34e7dd69a4a9")
    monkeypatch.setattr(
        source_publisher,
        "enqueue_recipient_notification",
        lambda *args, **kwargs: (
            calls.append(kwargs)
            or SimpleNamespace(
                result_code="CREATED",
                notification_id=notification_id,
                email_delivery_id=None,
            )
        ),
    )


def test_shared_publisher_creates_receipt_and_enqueues_verified_actor(monkeypatch):
    _scope(monkeypatch)
    calls = []
    _enqueue(monkeypatch, calls)
    receipt_id = UUID("3d3d7a32-54fd-4fce-9446-343a6f76dcd1")
    db = _FakeDB(receipt_id)

    published = source_publisher.publish_source_event_notification(
        db,
        workspace_id=42,
        source_domain="provider_reporting",
        source_event_id="reporting-connection:session-001",
        source_event_type="PROVIDER_REPORT_SYNC_COMPLETED",
        source_entity_type="provider_reporting_connection",
        source_entity_id="reporting-connection",
        severity="INFO",
        safe_context_json={"provider": "ExampleBroker", "evidence_count": 5},
        title_text="Provider report synchronization completed",
        summary_text="The provider report synchronized successfully.",
    )

    assert published.receipt_id == receipt_id
    assert published.source_event_type == "PROVIDER_REPORT_SYNC_COMPLETED"
    assert len(db.statements) == 1
    compiled = db.statements[0].compile(dialect=postgresql.dialect())
    assert compiled.params["source_domain"] == "provider_reporting"
    assert compiled.params["source_entity_type"] == "provider_reporting_connection"
    assert compiled.params["actor_id"] == "17"
    assert compiled.params["severity"] == "INFO"
    assert calls[0]["recipient_user_id"] == 17
    assert calls[0]["workspace_id"] == 42
    assert calls[0]["receipt_id"] == receipt_id


def test_shared_publisher_fails_closed_on_workspace_or_actor_mismatch(monkeypatch):
    _scope(monkeypatch, workspace_id="99", user_id="17")
    db = _FakeDB()
    kwargs = dict(
        workspace_id=42,
        source_domain="provider_reporting",
        source_event_id="event-1",
        source_event_type="PROVIDER_REPORT_SYNC_COMPLETED",
        source_entity_type="provider_reporting_connection",
        source_entity_id="connection-1",
        severity="INFO",
        safe_context_json={},
        title_text="Completed",
        summary_text="Completed successfully.",
    )
    with pytest.raises(RuntimeError, match="VERIFIED_WORKSPACE_SCOPE_REQUIRED"):
        source_publisher.publish_source_event_notification(db, **kwargs)
    assert db.statements == []

    _scope(monkeypatch, workspace_id="42", user_id="17")
    with pytest.raises(RuntimeError, match="SOURCE_ACTOR_SCOPE_MISMATCH"):
        source_publisher.publish_source_event_notification(
            db, **{**kwargs, "actor_user_id": 18}
        )
    assert db.statements == []


def test_shared_publisher_reuses_matching_receipt_and_rejects_payload_conflict(monkeypatch):
    _scope(monkeypatch)
    calls = []
    _enqueue(monkeypatch, calls)
    receipt_id = UUID("3d3d7a32-54fd-4fce-9446-343a6f76dcd1")

    class _DuplicateDB:
        def __init__(self, *, mismatched=False):
            self.statements = []
            self.payload_hash = None
            self.mismatched = mismatched

        def execute(self, statement):
            self.statements.append(statement)
            if len(self.statements) == 1:
                self.payload_hash = statement.compile(dialect=postgresql.dialect()).params["payload_sha256"]
                return _ScalarResult(None)
            payload_hash = "0" * 64 if self.mismatched else self.payload_hash
            return _ScalarResult(SimpleNamespace(receipt_id=receipt_id, payload_sha256=payload_hash))

    kwargs = dict(
        workspace_id=42,
        source_domain="provider_reporting",
        source_event_id="reporting-connection:session-001",
        source_event_type="PROVIDER_REPORT_SYNC_COMPLETED",
        source_entity_type="provider_reporting_connection",
        source_entity_id="reporting-connection",
        severity="INFO",
        safe_context_json={"provider": "ExampleBroker", "evidence_count": 5},
        title_text="Provider report synchronization completed",
        summary_text="The provider report synchronized successfully.",
    )
    db = _DuplicateDB()
    published = source_publisher.publish_source_event_notification(db, **kwargs)
    assert len(db.statements) == 2
    assert published.receipt_id == receipt_id
    assert calls[-1]["receipt_id"] == receipt_id

    conflict_db = _DuplicateDB(mismatched=True)
    with pytest.raises(RuntimeError, match="EVENT_ID_PAYLOAD_CONFLICT"):
        source_publisher.publish_source_event_notification(conflict_db, **kwargs)
    assert len(conflict_db.statements) == 2


def test_provider_reporting_success_publishes_stable_session_event(monkeypatch):
    captured = {}
    monkeypatch.setattr(
        reporting_adapter,
        "publish_source_event_notification",
        lambda _db, **kwargs: (captured.update(kwargs) or SimpleNamespace(
            source_event_id=kwargs["source_event_id"],
            source_event_type=kwargs["source_event_type"],
            receipt_id=UUID("3d3d7a32-54fd-4fce-9446-343a6f76dcd1"),
            enqueue_result=SimpleNamespace(result_code="CREATED"),
        )),
    )
    result = reporting_adapter.publish_provider_reporting_sync_notification(
        object(),
        workspace_id=42,
        reporting_connection_id="reporting-connection",
        provider_id="ExampleBroker",
        report_id="monthly_activity",
        result={
            "success": True,
            "status": "SYNCHRONIZED",
            "session_id": "session-001",
            "evidence_count": 7,
        },
    )
    assert result.outcome == "COMPLETED"
    assert captured["source_domain"] == "provider_reporting"
    assert captured["source_event_type"] == "PROVIDER_REPORT_SYNC_COMPLETED"
    assert captured["source_event_id"] == "reporting-connection:session-001"
    assert captured["severity"] == "INFO"
    assert captured["safe_context_json"]["evidence_count"] == 7
    assert "7 evidence item(s)" in captured["summary_text"]


def test_provider_reporting_warning_and_failure_statuses_are_distinct(monkeypatch):
    emitted = []
    monkeypatch.setattr(
        reporting_adapter,
        "publish_source_event_notification",
        lambda _db, **kwargs: (emitted.append(kwargs) or SimpleNamespace(
            source_event_id=kwargs["source_event_id"],
            source_event_type=kwargs["source_event_type"],
            receipt_id=UUID("3d3d7a32-54fd-4fce-9446-343a6f76dcd1"),
            enqueue_result=SimpleNamespace(result_code="CREATED"),
        )),
    )
    warning = reporting_adapter.publish_provider_reporting_sync_notification(
        object(), workspace_id=42, reporting_connection_id="r1", provider_id="P", report_id="r",
        result={"success": True, "status": "SYNCHRONIZED", "session_id": "s2", "errors": ["redacted"]},
    )
    failed = reporting_adapter.publish_provider_reporting_sync_notification(
        object(), workspace_id=42, reporting_connection_id="r1", provider_id="P", report_id="r",
        result={"status": "FAILED"}, failed=True, operation_id="attempt-003",
    )
    assert warning.outcome == "COMPLETED_WITH_WARNINGS"
    assert emitted[0]["source_event_type"] == "PROVIDER_REPORT_SYNC_COMPLETED_WITH_WARNINGS"
    assert emitted[0]["severity"] == "MEDIUM"
    assert "redacted" not in emitted[0]["summary_text"]
    assert failed.outcome == "FAILED"
    assert emitted[1]["source_event_type"] == "PROVIDER_REPORT_SYNC_FAILED"
    assert emitted[1]["severity"] == "HIGH"


class _Query:
    def __init__(self, row):
        self.row = row

    def filter(self, *args, **kwargs):
        return self

    def order_by(self, *args, **kwargs):
        return self

    def first(self):
        return self.row


class _QueryDB:
    def __init__(self, row):
        self.row = row

    def query(self, _model):
        return _Query(self.row)


def test_psc_adapter_uses_persisted_source_event_id_and_material_state(monkeypatch):
    captured = {}
    actor_id = "17"
    monkeypatch.setattr(psc_adapter, "context_values", lambda _db: {"workspace_id": "42", "user_id": actor_id})
    monkeypatch.setattr(psc_adapter, "context_snapshot_hash", lambda _context: "a" * 64)
    monkeypatch.setattr(
        psc_adapter,
        "publish_source_event_notification",
        lambda _db, **kwargs: (captured.update(kwargs) or SimpleNamespace(
            source_event_id=kwargs["source_event_id"],
            source_event_type=kwargs["source_event_type"],
            receipt_id=UUID("3d3d7a32-54fd-4fce-9446-343a6f76dcd1"),
            enqueue_result=SimpleNamespace(result_code="CREATED"),
        )),
    )
    context = SimpleNamespace(
        psc_id="psc-001",
        state=SimpleNamespace(value="DEGRADED"),
        source_identity=SimpleNamespace(provider_name="ExampleBroker", provider_id="example"),
    )
    event = SimpleNamespace(
        event_id="psc-event:abc-123",
        event_type="PSC_STATE_CHANGED",
        actor_id=actor_id,
        old_state="ACTIVE",
        new_state="DEGRADED",
        occurred_at=datetime.now(timezone.utc),
    )
    published = psc_adapter.publish_provider_source_context_event_notification(
        _QueryDB(event), workspace_id=42, context=context, allowed_event_types=("PSC_STATE_CHANGED",)
    )
    assert published.source_event_id == "psc-event:abc-123"
    assert published.source_event_type == "PROVIDER_SOURCE_CONTEXT_STATE_CHANGED"
    assert captured["source_domain"] == "provider_source_context"
    assert captured["source_event_id"] == "psc-event:abc-123"
    assert captured["severity"] == "HIGH"
    assert captured["safe_context_json"]["old_state"] == "ACTIVE"
    assert "ACTIVE to DEGRADED" in captured["summary_text"]


def test_psc_adapter_refuses_to_publish_for_a_different_actor(monkeypatch):
    monkeypatch.setattr(psc_adapter, "context_values", lambda _db: {"workspace_id": "42", "user_id": "17"})
    monkeypatch.setattr(psc_adapter, "context_snapshot_hash", lambda _context: "a" * 64)
    context = SimpleNamespace(
        psc_id="psc-001",
        state=SimpleNamespace(value="ACTIVE"),
        source_identity=SimpleNamespace(provider_name="ExampleBroker", provider_id="example"),
    )
    event = SimpleNamespace(
        event_id="psc-event:abc-123", event_type="PSC_STATE_CHANGED", actor_id="18",
        old_state="DRAFT", new_state="ACTIVE", occurred_at=None,
    )
    with pytest.raises(RuntimeError, match="ACTOR_MISMATCH"):
        psc_adapter.publish_provider_source_context_event_notification(
            _QueryDB(event), workspace_id=42, context=context, allowed_event_types=("PSC_STATE_CHANGED",)
        )


def test_provider_domain_routes_keep_existing_http_surface_and_publish_after_source_action():
    root = Path(__file__).parents[1] / "app" / "api" / "routes"
    reporting = (root / "provider_reporting.py").read_text(encoding="utf-8")
    reporting_start = reporting.index("def synchronize(")
    reporting_end = reporting.index("except ProviderReportingError", reporting_start)
    reporting_body = reporting[reporting_start:reporting_end]
    assert "@router.post(" in reporting[max(0, reporting_start - 250):reporting_start]
    assert "dependencies=[Depends(_PROVIDER_REPORTING_MANAGE)]" in reporting[max(0, reporting_start - 250):reporting_start]
    assert "@with_workspace_rls_context" in reporting[max(0, reporting_start - 250):reporting_start]
    assert reporting_body.index("result = service.synchronize(") < reporting_body.index("_record_provider_reporting_notification(")
    assert "if entitlements_v2_enabled():\n            reporting_connection = service.get(" in reporting_body
    assert "result.get(\"provider\")" in reporting_body

    psc = (root / "provider_source_context.py").read_text(encoding="utf-8")
    assert psc.count("@router.post(") == 5
    assert "@with_workspace_rls_context\ndef create_psc(" in psc
    assert "_record_provider_source_context_notification(" in psc
    assert 'allowed_event_types=("PSC_CREATED",)' in psc
    assert 'allowed_event_types=("PSC_STATE_CHANGED",)' in psc
