from __future__ import annotations

from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlalchemy.dialects import postgresql

from app.services.provider_connections import notifications as adapter


class _Result:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class _FakeDB:
    def __init__(self, *results):
        self.results = list(results)
        self.statements = []

    def execute(self, statement):
        self.statements.append(statement)
        if not self.results:
            raise AssertionError("Unexpected database statement")
        return _Result(self.results.pop(0))


def _mock_scope(monkeypatch, *, workspace_id="42", user_id="17"):
    monkeypatch.setattr(
        adapter,
        "context_values",
        lambda _db: {"workspace_id": workspace_id, "user_id": user_id},
    )


def test_provider_sync_success_creates_receipt_and_enqueues_initiator(monkeypatch):
    _mock_scope(monkeypatch)
    receipt_id = UUID("3d3d7a32-54fd-4fce-9446-343a6f76dcd1")
    db = _FakeDB(receipt_id)
    calls = []

    monkeypatch.setattr(
        adapter,
        "enqueue_recipient_notification",
        lambda *args, **kwargs: (
            calls.append((args, kwargs))
            or SimpleNamespace(
                result_code="CREATED",
                notification_id=UUID("e6ad32a1-cfb8-4ec7-a614-673a4fe88c1f"),
                email_delivery_id=None,
            )
        ),
    )

    published = adapter.publish_provider_connection_sync_notification(
        db,
        workspace_id=42,
        connection_id="connection-42",
        provider="ExampleBroker",
        engine="gateway_trading_engine",
        result={
            "successful": True,
            "synchronization_id": "gateway-sync-001",
            "registered_evidence_count": 8,
            "duplicate_evidence_count": 2,
            "failed_evidence_count": 0,
            "evidence_count": 10,
        },
    )

    assert published.source_event_id == "connection-42:gateway_trading_engine:gateway-sync-001"
    assert published.source_event_type == "PROVIDER_CONNECTION_SYNC_COMPLETED"
    assert published.receipt_id == receipt_id
    assert published.enqueue_result.result_code == "CREATED"
    assert len(db.statements) == 1

    compiled = db.statements[0].compile(dialect=postgresql.dialect())
    assert compiled.params["source_domain"] == "provider_connections"
    assert compiled.params["source_event_type"] == "PROVIDER_CONNECTION_SYNC_COMPLETED"
    assert compiled.params["source_entity_type"] == "provider_connection"
    assert compiled.params["source_entity_id"] == "connection-42"
    assert compiled.params["severity"] == "INFO"
    assert compiled.params["actor_id"] == "17"
    assert compiled.params["safe_context_json"]["registered_evidence_count"] == 8

    assert len(calls) == 1
    assert calls[0][1]["workspace_id"] == 42
    assert calls[0][1]["recipient_user_id"] == 17
    assert calls[0][1]["receipt_id"] == receipt_id
    assert calls[0][1]["template_key"] == "workspace_notice_v1"


def test_provider_sync_warning_uses_medium_severity_and_warning_event(monkeypatch):
    _mock_scope(monkeypatch)
    receipt_id = UUID("8f76e98f-fb3c-4d1f-b67d-3da9cd1c2a92")
    db = _FakeDB(receipt_id)
    notification_args = {}

    def _enqueue(_db, **kwargs):
        notification_args.update(kwargs)
        return SimpleNamespace(
            result_code="CREATED",
            notification_id=UUID("e6ad32a1-cfb8-4ec7-a614-673a4fe88c1f"),
            email_delivery_id=None,
        )

    monkeypatch.setattr(adapter, "enqueue_recipient_notification", _enqueue)

    published = adapter.publish_provider_connection_sync_notification(
        db,
        workspace_id=42,
        connection_id="connection-42",
        provider="ExampleBroker",
        engine="financial_engine",
        result={
            "success": False,
            "uea_synchronization_id": "uea-sync-002",
            "registered_evidence_count": 4,
            "duplicate_evidence_count": 1,
            "failed_evidence_count": 3,
        },
    )

    compiled = db.statements[0].compile(dialect=postgresql.dialect())
    assert published.source_event_type == "PROVIDER_CONNECTION_SYNC_COMPLETED_WITH_WARNINGS"
    assert compiled.params["severity"] == "MEDIUM"
    assert "finished with warnings" in notification_args["summary_text"].lower()
    assert "3 evidence record(s) failed" in notification_args["summary_text"]


def test_desktop_uea_result_reads_nested_metrics_and_status(monkeypatch):
    _mock_scope(monkeypatch)
    receipt_id = UUID("4bc9e892-8b3e-4d8b-8c27-6c0b42b65909")
    db = _FakeDB(receipt_id)
    notification_args = {}

    def _enqueue(_db, **kwargs):
        notification_args.update(kwargs)
        return SimpleNamespace(
            result_code="CREATED",
            notification_id=UUID("e6ad32a1-cfb8-4ec7-a614-673a4fe88c1f"),
            email_delivery_id=None,
        )

    monkeypatch.setattr(adapter, "enqueue_recipient_notification", _enqueue)
    uea_result = SimpleNamespace(
        status=SimpleNamespace(value="COMPLETED_WITH_WARNINGS"),
        synchronization_id="desktop-uea-004",
        metrics=SimpleNamespace(registered=3, duplicates=0, failed=1, raw_evidence_count=4),
        errors=[],
    )
    published = adapter.publish_provider_connection_sync_notification(
        db,
        workspace_id=42,
        connection_id="connection-42",
        provider="ExampleBroker",
        engine="desktop_trading_engine",
        result=uea_result,
    )

    compiled = db.statements[0].compile(dialect=postgresql.dialect())
    assert published.source_event_type == "PROVIDER_CONNECTION_SYNC_COMPLETED_WITH_WARNINGS"
    assert compiled.params["severity"] == "MEDIUM"
    assert compiled.params["safe_context_json"]["registered_evidence_count"] == 3
    assert compiled.params["safe_context_json"]["failed_evidence_count"] == 1
    assert "1 evidence record(s) failed" in notification_args["summary_text"]


def test_desktop_uea_failed_status_emits_high_severity_failure_event(monkeypatch):
    _mock_scope(monkeypatch)
    receipt_id = UUID("a29ca222-14a1-4586-84aa-7f9ce7e31c8d")
    db = _FakeDB(receipt_id)
    notification_args = {}

    def _enqueue(_db, **kwargs):
        notification_args.update(kwargs)
        return SimpleNamespace(
            result_code="CREATED",
            notification_id=UUID("e6ad32a1-cfb8-4ec7-a614-673a4fe88c1f"),
            email_delivery_id=None,
        )

    monkeypatch.setattr(adapter, "enqueue_recipient_notification", _enqueue)
    result = SimpleNamespace(
        status=SimpleNamespace(value="FAILED"),
        synchronization_id="desktop-uea-failed-005",
        metrics=SimpleNamespace(registered=0, duplicates=0, failed=4),
        errors=[SimpleNamespace(error="sensitive provider exception")],
    )
    published = adapter.publish_provider_connection_sync_notification(
        db,
        workspace_id=42,
        connection_id="connection-42",
        provider="ExampleBroker",
        engine="desktop_trading_engine",
        result=result,
    )

    compiled = db.statements[0].compile(dialect=postgresql.dialect())
    assert published.source_event_type == "PROVIDER_CONNECTION_SYNC_FAILED"
    assert compiled.params["severity"] == "HIGH"
    assert "sensitive provider exception" not in notification_args["summary_text"]
    assert "did not complete successfully" in notification_args["summary_text"]


def test_provider_sync_notification_fails_closed_without_verified_workspace_scope(monkeypatch):
    monkeypatch.setattr(
        adapter,
        "context_values",
        lambda _db: {"workspace_id": "", "user_id": ""},
    )
    db = _FakeDB(UUID("3d3d7a32-54fd-4fce-9446-343a6f76dcd1"))

    with pytest.raises(RuntimeError, match="VERIFIED_WORKSPACE_SCOPE_REQUIRED"):
        adapter.publish_provider_connection_sync_notification(
            db,
            workspace_id=42,
            connection_id="connection-42",
            provider="ExampleBroker",
            engine="gateway_trading_engine",
            result={"successful": True},
        )

    assert db.statements == []


def test_provider_sync_failure_uses_high_severity_event_and_generic_summary(monkeypatch):
    _mock_scope(monkeypatch)
    receipt_id = UUID("3d3d7a32-54fd-4fce-9446-343a6f76dcd1")
    db = _FakeDB(receipt_id)
    notification_args = {}

    def _enqueue(_db, **kwargs):
        notification_args.update(kwargs)
        return SimpleNamespace(
            result_code="CREATED",
            notification_id=UUID("e6ad32a1-cfb8-4ec7-a614-673a4fe88c1f"),
            email_delivery_id=None,
        )

    monkeypatch.setattr(adapter, "enqueue_recipient_notification", _enqueue)
    published = adapter.publish_provider_connection_sync_notification(
        db,
        workspace_id=42,
        connection_id="connection-42",
        provider="ExampleBroker",
        engine="gateway_trading_engine",
        result={"synchronization_id": "operation-003"},
        failed=True,
        operation_id="operation-003",
    )

    compiled = db.statements[0].compile(dialect=postgresql.dialect())
    assert published.source_event_type == "PROVIDER_CONNECTION_SYNC_FAILED"
    assert compiled.params["severity"] == "HIGH"
    assert "did not complete successfully" in notification_args["summary_text"]
    assert "Traceback" not in notification_args["summary_text"]


def test_source_entity_identifier_is_bounded(monkeypatch):
    _mock_scope(monkeypatch)
    db = _FakeDB(UUID("3d3d7a32-54fd-4fce-9446-343a6f76dcd1"))

    with pytest.raises(ValueError, match="SOURCE_ID_INVALID"):
        adapter.publish_provider_connection_sync_notification(
            db,
            workspace_id=42,
            connection_id="x" * 129,
            provider="ExampleBroker",
            engine="gateway_trading_engine",
            result={"successful": True},
        )

    assert db.statements == []



def test_provider_sync_event_reuses_matching_immutable_receipt_on_retry(monkeypatch):
    _mock_scope(monkeypatch)
    receipt_id = UUID("3d3d7a32-54fd-4fce-9446-343a6f76dcd1")

    class _DuplicateDB:
        def __init__(self):
            self.statements = []
            self.payload_hash = None

        def execute(self, statement):
            self.statements.append(statement)
            if len(self.statements) == 1:
                compiled = statement.compile(dialect=postgresql.dialect())
                self.payload_hash = compiled.params["payload_sha256"]
                return _Result(None)
            return _Result(
                SimpleNamespace(
                    receipt_id=receipt_id,
                    payload_sha256=self.payload_hash,
                )
            )

    db = _DuplicateDB()
    calls = []
    monkeypatch.setattr(
        adapter,
        "enqueue_recipient_notification",
        lambda *args, **kwargs: (
            calls.append(kwargs)
            or SimpleNamespace(
                result_code="DUPLICATE",
                notification_id=UUID("e6ad32a1-cfb8-4ec7-a614-673a4fe88c1f"),
                email_delivery_id=None,
            )
        ),
    )

    published = adapter.publish_provider_connection_sync_notification(
        db,
        workspace_id=42,
        connection_id="connection-42",
        provider="ExampleBroker",
        engine="gateway_trading_engine",
        result={
            "successful": True,
            "synchronization_id": "gateway-sync-001",
            "registered_evidence_count": 8,
            "duplicate_evidence_count": 2,
            "failed_evidence_count": 0,
            "evidence_count": 10,
        },
    )

    assert len(db.statements) == 2
    assert published.receipt_id == receipt_id
    assert published.enqueue_result.result_code == "DUPLICATE"
    assert len(calls) == 1
    assert calls[0]["receipt_id"] == receipt_id
    assert calls[0]["recipient_user_id"] == 17


def test_provider_sync_route_publishes_only_after_sync_returns():
    from pathlib import Path

    route_source = (
        Path(__file__).parents[1]
        / "app"
        / "api"
        / "routes"
        / "provider_connections.py"
    ).read_text(encoding="utf-8")
    route_start = route_source.index("def synchronize_connection(")
    route_end = route_source.index("# Desktop Verification", route_start)
    route_body = route_source[route_start:route_end]
    sync_call = route_body.index(
        "synchronization_result = service.synchronize_connection("
    )
    notification_call = route_body.index("_record_provider_sync_notification(")
    assert sync_call < notification_call
    assert "operation_id = str(uuid4())" in route_body
    assert "failed=True" in route_body
    assert 'require_route_policy("workspace.provider_connections.synchronize.manage")' in route_source
    assert '@router.post(\n    "/{connection_id}/synchronize"' in route_source
