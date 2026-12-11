from __future__ import annotations

from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app.api import deps as api_deps
from app.api.routes import external_iec_general_acquisition as route_module
from app.core import db as core_db
from app.services.api_clients_v2 import request_metering
from app.services.institutional_evidence_connectivity.general_acquisition_use_case import (
    GeneralSourceAcquisitionBody,
)

WORKSPACE_ID = 2
CLIENT_ID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
API_REQUEST_ID = "bbbbbbbb-cccc-4ddd-8eee-ffffffffffff"
PROFILE_ID = "profile-acceptance-01"
CONNECTION_ID = "connection-acceptance-01"


class _FakeDB:
    def __init__(self, events):
        self.events = events

    def commit(self):
        self.events.append("commit")

    def rollback(self):
        self.events.append("rollback")


def _request() -> Request:
    path = (
        f"/api/external/v2/workspaces/{WORKSPACE_ID}/iec/profiles/{PROFILE_ID}/"
        f"institutional-sources/{CONNECTION_ID}/general-acquisitions"
    )
    return Request(
        {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "https",
            "path": path,
            "raw_path": path.encode("utf-8"),
            "query_string": b"",
            "headers": [],
            "client": ("127.0.0.1", 12345),
            "server": ("test.local", 443),
        }
    )


def _access():
    return SimpleNamespace(
        identity=SimpleNamespace(
            workspace_id=WORKSPACE_ID,
            api_client_id=UUID(CLIENT_ID),
        )
    )


def _body():
    return GeneralSourceAcquisitionBody(
        idempotency_key="iec-key-12345678",
        correlation_id="iec-correlation-12345678",
    )


def _acceptance(**overrides):
    values = {
        "api_request_id": API_REQUEST_ID,
        "workspace_id": WORKSPACE_ID,
        "api_client_id": CLIENT_ID,
        "operation_key": "iec.general_acquisition.create",
        "request_status": "accepted",
        "metering_status": "committed",
        "usage_reservation_id": "cccccccc-dddd-4eee-8fff-000000000000",
        "usage_event_id": "dddddddd-eeee-4fff-8000-111111111111",
        "accepted_at": None,
        "result_reference": None,
        "response_status_code": None,
        "idempotent_replay": False,
        "conflicting_replay": False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _endpoint():
    # Invoke the undecorated handler body so these tests do not synthesize an
    # authenticated DB/RLS context. The wrapper itself remains source-checked.
    return route_module.create_iec_general_acquisition.__wrapped__


def test_route_and_authorization_dependencies_share_exact_get_db_callable():
    assert api_deps.get_db is core_db.get_db


def test_new_request_is_metered_committed_processed_executed_and_finalized(monkeypatch):
    events = []
    db = _FakeDB(events)
    captured = {}

    def accept(*args, **kwargs):
        events.append("accept")
        captured.update(kwargs)
        return _acceptance()

    def mark_processing(*args, **kwargs):
        events.append("processing")
        assert kwargs["api_request_id"] == API_REQUEST_ID
        return SimpleNamespace(idempotent_replay=False, request_status="processing")

    def execute(**kwargs):
        events.append("execute")
        assert kwargs["api_client_id"] == CLIENT_ID
        return SimpleNamespace(status="COMPLETED", request_id="iec-source-request:acceptance")

    def finalize(*args, **kwargs):
        events.append("finalize")
        captured["finalize"] = kwargs
        return SimpleNamespace(request_status="completed")

    monkeypatch.setattr(route_module, "accept_api_client_request", accept)
    monkeypatch.setattr(route_module, "mark_api_client_request_processing", mark_processing)
    monkeypatch.setattr(route_module, "execute_general_institutional_source_evidence", execute)
    monkeypatch.setattr(route_module, "finalize_api_client_request", finalize)

    result = _endpoint()(
        workspace_id=WORKSPACE_ID,
        profile_id=PROFILE_ID,
        system_connection_id=CONNECTION_ID,
        body=_body(),
        request=_request(),
        api_client_access=_access(),
        db=db,
    )

    assert result.status == "COMPLETED"
    assert events == [
        "accept", "commit", "processing", "commit", "execute", "finalize", "commit"
    ]
    assert captured["operation_key"] == "iec.general_acquisition.create"
    assert captured["http_method"] == "POST"
    assert captured["idempotency_key"] == "iec-key-12345678"
    assert captured["request_body"] == {
        "path": {
            "workspace_id": WORKSPACE_ID,
            "profile_id": PROFILE_ID,
            "system_connection_id": CONNECTION_ID,
        },
        "body": {
            "idempotency_key": "iec-key-12345678",
            "correlation_id": "iec-correlation-12345678",
        },
    }
    assert captured["finalize"]["outcome"] == "completed"
    assert captured["finalize"]["response_status_code"] == 200
    assert captured["finalize"]["result_reference"] == "iec-source-request:acceptance"


def test_same_key_replay_commits_event_and_never_executes_acquisition(monkeypatch):
    events = []
    db = _FakeDB(events)
    monkeypatch.setattr(
        route_module,
        "accept_api_client_request",
        lambda *_a, **_k: _acceptance(
            request_status="completed",
            response_status_code=200,
            result_reference="iec-source-request:prior",
            idempotent_replay=True,
        ),
    )
    monkeypatch.setattr(
        route_module,
        "execute_general_institutional_source_evidence",
        lambda **_k: pytest.fail("replay must not execute IEC acquisition"),
    )

    with pytest.raises(HTTPException) as caught:
        _endpoint()(
            workspace_id=WORKSPACE_ID,
            profile_id=PROFILE_ID,
            system_connection_id=CONNECTION_ID,
            body=_body(),
            request=_request(),
            api_client_access=_access(),
            db=db,
        )

    assert caught.value.status_code == 409
    assert caught.value.detail["code"] == "api_request_replay_response_unavailable"
    assert caught.value.detail["api_request_id"] == API_REQUEST_ID
    assert events == ["commit"]


def test_conflicting_replay_commits_event_and_returns_409_without_execution(monkeypatch):
    events = []
    db = _FakeDB(events)
    monkeypatch.setattr(
        route_module,
        "accept_api_client_request",
        lambda *_a, **_k: _acceptance(conflicting_replay=True),
    )
    monkeypatch.setattr(
        route_module,
        "execute_general_institutional_source_evidence",
        lambda **_k: pytest.fail("conflicting replay must not execute IEC acquisition"),
    )

    with pytest.raises(HTTPException) as caught:
        _endpoint()(
            workspace_id=WORKSPACE_ID,
            profile_id=PROFILE_ID,
            system_connection_id=CONNECTION_ID,
            body=_body(),
            request=_request(),
            api_client_access=_access(),
            db=db,
        )

    assert caught.value.status_code == 409
    assert caught.value.detail["code"] == "api_request_idempotency_key_conflict"
    assert events == ["commit"]


def test_missing_quota_catalogue_fails_closed_before_execution(monkeypatch):
    events = []
    db = _FakeDB(events)

    def fail_closed(*_args, **_kwargs):
        raise request_metering.APIRequestMeteringError("api_request_quota_mapping_not_ready", 503)

    monkeypatch.setattr(route_module, "accept_api_client_request", fail_closed)
    monkeypatch.setattr(
        route_module,
        "execute_general_institutional_source_evidence",
        lambda **_k: pytest.fail("metering gate must fail before IEC execution"),
    )

    with pytest.raises(HTTPException) as caught:
        _endpoint()(
            workspace_id=WORKSPACE_ID,
            profile_id=PROFILE_ID,
            system_connection_id=CONNECTION_ID,
            body=_body(),
            request=_request(),
            api_client_access=_access(),
            db=db,
        )

    assert caught.value.status_code == 503
    assert caught.value.detail["code"] == "api_request_quota_mapping_not_ready"
    assert events == ["rollback"]


def test_use_case_http_failure_is_finalized_without_releasing_usage(monkeypatch):
    events = []
    db = _FakeDB(events)
    finalized = {}
    monkeypatch.setattr(route_module, "accept_api_client_request", lambda *_a, **_k: _acceptance())
    monkeypatch.setattr(
        route_module,
        "mark_api_client_request_processing",
        lambda *_a, **_k: SimpleNamespace(idempotent_replay=False, request_status="processing"),
    )

    def execute(**_kwargs):
        events.append("execute")
        raise HTTPException(status_code=409, detail={"code": "IEC_SOURCE_ACQUISITION_REJECTED"})

    def finalize(*_args, **kwargs):
        events.append("finalize")
        finalized.update(kwargs)

    monkeypatch.setattr(route_module, "execute_general_institutional_source_evidence", execute)
    monkeypatch.setattr(route_module, "finalize_api_client_request", finalize)

    with pytest.raises(HTTPException) as caught:
        _endpoint()(
            workspace_id=WORKSPACE_ID,
            profile_id=PROFILE_ID,
            system_connection_id=CONNECTION_ID,
            body=_body(),
            request=_request(),
            api_client_access=_access(),
            db=db,
        )

    assert caught.value.status_code == 409
    assert finalized["outcome"] == "failed_after_accept"
    assert finalized["response_status_code"] == 409
    assert events == ["commit", "commit", "execute", "rollback", "finalize", "commit"]


def test_failed_iec_response_is_recorded_as_failed_after_accept(monkeypatch):
    events = []
    db = _FakeDB(events)
    finalized = {}
    monkeypatch.setattr(route_module, "accept_api_client_request", lambda *_a, **_k: _acceptance())
    monkeypatch.setattr(
        route_module,
        "mark_api_client_request_processing",
        lambda *_a, **_k: SimpleNamespace(idempotent_replay=False, request_status="processing"),
    )
    monkeypatch.setattr(
        route_module,
        "execute_general_institutional_source_evidence",
        lambda **_k: SimpleNamespace(status="FAILED", request_id="iec-source-request:failed"),
    )

    def finalize(*_args, **kwargs):
        events.append("finalize")
        finalized.update(kwargs)

    monkeypatch.setattr(route_module, "finalize_api_client_request", finalize)

    result = _endpoint()(
        workspace_id=WORKSPACE_ID,
        profile_id=PROFILE_ID,
        system_connection_id=CONNECTION_ID,
        body=_body(),
        request=_request(),
        api_client_access=_access(),
        db=db,
    )

    assert result.status == "FAILED"
    assert finalized["outcome"] == "failed_after_accept"
    assert finalized["response_status_code"] == 200
    assert events[-2:] == ["finalize", "commit"]


def test_processing_transition_failure_is_terminally_recorded(monkeypatch):
    events = []
    db = _FakeDB(events)
    finalized = {}
    monkeypatch.setattr(route_module, "accept_api_client_request", lambda *_a, **_k: _acceptance())
    monkeypatch.setattr(
        route_module,
        "mark_api_client_request_processing",
        lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("synthetic transition failure")),
    )
    monkeypatch.setattr(
        route_module,
        "execute_general_institutional_source_evidence",
        lambda **_k: pytest.fail("execution must not start after processing transition failure"),
    )

    def finalize(*_args, **kwargs):
        events.append("finalize")
        finalized.update(kwargs)

    monkeypatch.setattr(route_module, "finalize_api_client_request", finalize)

    with pytest.raises(HTTPException) as caught:
        _endpoint()(
            workspace_id=WORKSPACE_ID,
            profile_id=PROFILE_ID,
            system_connection_id=CONNECTION_ID,
            body=_body(),
            request=_request(),
            api_client_access=_access(),
            db=db,
        )

    assert caught.value.status_code == 503
    assert caught.value.detail["code"] == "api_request_processing_transition_failed"
    assert finalized["outcome"] == "failed_after_accept"
    assert finalized["response_status_code"] == 503


def test_external_router_remains_dormant_and_mount_gate_is_preserved():
    from pathlib import Path

    backend = Path(__file__).resolve().parents[1]
    main_source = (backend / "app/main.py").read_text(encoding="utf-8")
    route_source = (backend / "app/api/routes/external_iec_general_acquisition.py").read_text(encoding="utf-8")
    assert "external_iec_general_acquisition" not in main_source
    assert "NOT included by app.main" in route_source
    assert "provider-attempt outbox integration" in " ".join(route_source.split())
