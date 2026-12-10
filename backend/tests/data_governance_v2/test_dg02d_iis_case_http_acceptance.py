from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api.routes import investigation_center_v2 as route


_ACCESS_PURPOSE = "DG-02D HTTP response acceptance"
_PRINCIPAL_ID = 7301
_HEADER = {"X-IIS-Access-Purpose": _ACCESS_PURPOSE}


def _context(workspace_id: int) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "workspace_id": workspace_id,
        "record_type_code": "INVESTIGATION_CASE",
        "catalogue_status": "ACTIVE_AND_EFFECTIVE",
        "classification_status": "CLASSIFIED",
        "classification_level": "CONFIDENTIAL",
        "sensitivity_level": "CONFIDENTIAL",
        "assignment_version": 7,
        "source_mapping_status": "MAPPED_METADATA_ONLY",
        "source_mapping_binding_status": "MATCH",
        "record_path_status": "READY_METADATA_ONLY",
        "activation_enabled": False,
        "catalogue_default_used": False,
        "context_semantics": "CASE_READ_TIME_METADATA_ONLY",
    }


def _case(investigation_id: str, workspace_id: int) -> dict[str, Any]:
    return {
        "investigation_id": investigation_id,
        "workspace_id": workspace_id,
        "case_type": "CONTROL_TEST",
        "status": "OPEN",
        "title": f"Synthetic case {investigation_id}",
        "summary": "Synthetic HTTP acceptance fixture",
    }


def _detail(investigation_id: str, workspace_id: int) -> dict[str, Any]:
    case = {
        **_case(investigation_id, workspace_id),
        "claim_id": 19,
        "version_number": 3,
        "composite_snapshot_id": "snapshot-synthetic",
        "calculation_run_id": "run-synthetic",
        "materiality": "HIGH",
        "trigger_source": "SYSTEM",
        "trigger_key": "synthetic-trigger",
        "detected_at": "2026-12-01T00:00:00Z",
        "actor_id": _PRINCIPAL_ID,
        "metadata_json": {"fixture": "synthetic"},
        "private_internal_column": "must-not-escape",
    }
    return {
        "case": case,
        "findings": [{"finding_id": "finding-synthetic", "statement": "fixture"}],
        "remediations": [{"remediation_id": "remediation-synthetic", "action": "fixture"}],
        "events": [{"event_id": "event-synthetic", "payload": {"fixture": True}}],
    }


def _make_client(
    monkeypatch: pytest.MonkeyPatch,
    *,
    workspace_id: int,
    service: Any,
    events: list[tuple[str, Any]],
    denied_case_ids: set[str] | None = None,
    context: dict[str, Any] | None = None,
):
    db = object()
    app = FastAPI()
    app.include_router(route.router)

    def _authenticated_iis_access():
        events.append(("authorization_dependency", workspace_id))
        return SimpleNamespace(user_id=str(_PRINCIPAL_ID), workspace_id=workspace_id)

    def _db_dependency():
        return db

    app.dependency_overrides[route._IIS_READ] = _authenticated_iis_access
    app.dependency_overrides[route.get_db] = _db_dependency

    def _require_case_access(db_arg, **kwargs):
        assert db_arg is db
        assert kwargs["workspace_id"] == workspace_id
        assert kwargs["principal_id"] == str(_PRINCIPAL_ID)
        assert kwargs["action"] == "READ"
        assert kwargs["purpose"] == _ACCESS_PURPOSE
        investigation_id = str(kwargs["investigation_id"])
        events.append(("case_access", investigation_id))
        if investigation_id in (denied_case_ids or set()):
            raise _SyntheticCaseAccessDenied(investigation_id)

    def _resolve_context(db_arg, *, workspace_id: int):
        assert db_arg is db
        events.append(("context", workspace_id))
        return context if context is not None else _context(workspace_id)

    monkeypatch.setattr(route, "require_case_access", _require_case_access)
    monkeypatch.setattr(route, "resolve_investigation_case_context", _resolve_context)
    monkeypatch.setattr(route, "InvestigationCenterService", lambda _db: service)
    monkeypatch.setattr(route, "CaseAccessDenied", _SyntheticCaseAccessDenied)

    return TestClient(app), db, app


class _SyntheticCaseAccessDenied(Exception):
    def to_api_detail(self) -> dict[str, str]:
        return {
            "code": "iis_case_access_denied",
            "message": "Synthetic case access denial",
        }


def _assert_http_context(case: dict[str, Any], workspace_id: int) -> None:
    context = case["data_governance"]
    assert context == _context(workspace_id)
    assert context["workspace_id"] == workspace_id
    assert context["activation_enabled"] is False
    assert context["catalogue_default_used"] is False
    assert context["context_semantics"] == "CASE_READ_TIME_METADATA_ONLY"


@pytest.mark.parametrize("workspace_id", [1701, 2904])
def test_http_list_cases_returns_workspace_scoped_context(monkeypatch, workspace_id):
    events: list[tuple[str, Any]] = []
    source_case = _case("http-list-case", workspace_id)
    service = SimpleNamespace(list_accessible=lambda **_kwargs: [source_case])
    client, _db, _app = _make_client(
        monkeypatch,
        workspace_id=workspace_id,
        service=service,
        events=events,
    )

    response = client.get(
        f"/workspaces/{workspace_id}/investigations/v2/cases",
        headers=_HEADER,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["workspace_id"] == workspace_id
    assert len(body["investigations"]) == 1
    _assert_http_context(body["investigations"][0], workspace_id)
    assert "data_governance" not in body
    assert "data_governance" not in source_case
    assert [event[0] for event in events] == [
        "authorization_dependency",
        "case_access",
        "context",
    ]
    assert events[-1] == ("context", workspace_id)


def test_http_get_case_attaches_context_only_to_case_projection(monkeypatch):
    workspace_id = 6205
    detail = _detail("http-detail-case", workspace_id)
    events: list[tuple[str, Any]] = []
    service = SimpleNamespace(get_case_detail=lambda **_kwargs: detail)
    client, _db, _app = _make_client(
        monkeypatch,
        workspace_id=workspace_id,
        service=service,
        events=events,
    )

    response = client.get(
        f"/workspaces/{workspace_id}/investigations/v2/cases/http-detail-case",
        headers=_HEADER,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    _assert_http_context(body["case"], workspace_id)
    assert "data_governance" not in body
    for child_name in ("findings", "remediations", "events"):
        assert all("data_governance" not in item for item in body[child_name])
    assert events[-2:] == [
        ("case_access", "http-detail-case"),
        ("context", workspace_id),
    ]


def test_http_legacy_list_route_keeps_compatibility_envelope(monkeypatch):
    workspace_id = 8103
    events: list[tuple[str, Any]] = []
    service = SimpleNamespace(
        list_accessible=lambda **_kwargs: [_case("legacy-http-list", workspace_id)]
    )
    client, _db, _app = _make_client(
        monkeypatch,
        workspace_id=workspace_id,
        service=service,
        events=events,
    )

    response = client.get(
        f"/workspaces/{workspace_id}/investigations/v2",
        headers=_HEADER,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"workspace_id", "investigations"}
    _assert_http_context(body["investigations"][0], workspace_id)


def test_http_legacy_detail_route_preserves_allowlist_and_child_isolation(monkeypatch):
    workspace_id = 9206
    detail = _detail("legacy-http-detail", workspace_id)
    events: list[tuple[str, Any]] = []
    service = SimpleNamespace(get_case_detail=lambda **_kwargs: detail)
    client, _db, _app = _make_client(
        monkeypatch,
        workspace_id=workspace_id,
        service=service,
        events=events,
    )

    response = client.get(
        f"/workspaces/{workspace_id}/investigations/v2/legacy-http-detail",
        headers=_HEADER,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    expected_case_fields = {
        "investigation_id",
        "workspace_id",
        "claim_id",
        "version_number",
        "composite_snapshot_id",
        "calculation_run_id",
        "case_type",
        "status",
        "materiality",
        "trigger_source",
        "trigger_key",
        "title",
        "summary",
        "detected_at",
        "actor_id",
        "metadata",
        "data_governance",
    }
    assert set(body["case"]) == expected_case_fields
    _assert_http_context(body["case"], workspace_id)
    assert "private_internal_column" not in body["case"]
    assert "data_governance" not in body
    for child_name in ("findings", "remediations", "events"):
        assert all("data_governance" not in item for item in body[child_name])


def test_http_denied_detail_returns_403_before_service_or_context(monkeypatch):
    workspace_id = 10107
    events: list[tuple[str, Any]] = []
    service = SimpleNamespace(
        get_case_detail=lambda **_kwargs: pytest.fail("service must not run after denial")
    )
    client, _db, _app = _make_client(
        monkeypatch,
        workspace_id=workspace_id,
        service=service,
        events=events,
        denied_case_ids={"denied-http-case"},
    )

    response = client.get(
        f"/workspaces/{workspace_id}/investigations/v2/cases/denied-http-case",
        headers=_HEADER,
    )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "iis_case_access_denied"
    assert not any(event[0] == "context" for event in events)


def test_http_list_filters_denied_case_before_context_resolution(monkeypatch):
    workspace_id = 11108
    events: list[tuple[str, Any]] = []
    service = SimpleNamespace(
        list_accessible=lambda **_kwargs: [
            _case("allowed-http-case", workspace_id),
            _case("denied-http-case", workspace_id),
        ]
    )
    client, _db, _app = _make_client(
        monkeypatch,
        workspace_id=workspace_id,
        service=service,
        events=events,
        denied_case_ids={"denied-http-case"},
    )

    response = client.get(
        f"/workspaces/{workspace_id}/investigations/v2/cases",
        headers=_HEADER,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert [item["investigation_id"] for item in body["investigations"]] == [
        "allowed-http-case"
    ]
    _assert_http_context(body["investigations"][0], workspace_id)
    assert events[-3:] == [
        ("case_access", "allowed-http-case"),
        ("case_access", "denied-http-case"),
        ("context", workspace_id),
    ]


def test_http_empty_list_does_not_resolve_context(monkeypatch):
    workspace_id = 12109
    events: list[tuple[str, Any]] = []
    service = SimpleNamespace(list_accessible=lambda **_kwargs: [])
    client, _db, _app = _make_client(
        monkeypatch,
        workspace_id=workspace_id,
        service=service,
        events=events,
    )

    response = client.get(
        f"/workspaces/{workspace_id}/investigations/v2/cases",
        headers=_HEADER,
    )

    assert response.status_code == 200, response.text
    assert response.json() == {"workspace_id": workspace_id, "investigations": []}
    assert not any(event[0] == "context" for event in events)


def test_http_missing_access_purpose_header_is_rejected(monkeypatch):
    workspace_id = 13110
    events: list[tuple[str, Any]] = []
    service = SimpleNamespace(
        list_accessible=lambda **_kwargs: pytest.fail("service must not run without purpose")
    )
    client, _db, _app = _make_client(
        monkeypatch,
        workspace_id=workspace_id,
        service=service,
        events=events,
    )

    response = client.get(f"/workspaces/{workspace_id}/investigations/v2/cases")

    assert response.status_code == 422
    assert not any(event[0] == "case_access" for event in events)
    assert not any(event[0] == "context" for event in events)


def test_http_short_access_purpose_header_is_rejected(monkeypatch):
    workspace_id = 14111
    events: list[tuple[str, Any]] = []
    service = SimpleNamespace(
        list_accessible=lambda **_kwargs: pytest.fail("service must not run with invalid purpose")
    )
    client, _db, _app = _make_client(
        monkeypatch,
        workspace_id=workspace_id,
        service=service,
        events=events,
    )

    response = client.get(
        f"/workspaces/{workspace_id}/investigations/v2/cases",
        headers={"X-IIS-Access-Purpose": "short"},
    )

    assert response.status_code == 422
    assert not any(event[0] == "case_access" for event in events)
    assert not any(event[0] == "context" for event in events)


def test_http_unavailable_registry_context_is_not_fabricated(monkeypatch):
    workspace_id = 15112
    events: list[tuple[str, Any]] = []
    service = SimpleNamespace(
        list_accessible=lambda **_kwargs: [_case("no-dg-http-case", workspace_id)]
    )
    client, _db, app = _make_client(
        monkeypatch,
        workspace_id=workspace_id,
        service=service,
        events=events,
        context=None,
    )

    monkeypatch.setattr(
        route,
        "resolve_investigation_case_context",
        lambda _db, *, workspace_id: events.append(("context_unavailable", workspace_id)) or None,
    )

    response = client.get(
        f"/workspaces/{workspace_id}/investigations/v2/cases",
        headers=_HEADER,
    )

    assert response.status_code == 200, response.text
    returned_case = response.json()["investigations"][0]
    assert "data_governance" not in returned_case
    assert events[-1] == ("context_unavailable", workspace_id)


def test_http_outer_authorization_denial_prevents_case_access(monkeypatch):
    workspace_id = 16113
    events: list[tuple[str, Any]] = []
    service = SimpleNamespace(
        list_accessible=lambda **_kwargs: pytest.fail("service must not run after auth denial")
    )
    client, _db, app = _make_client(
        monkeypatch,
        workspace_id=workspace_id,
        service=service,
        events=events,
    )

    def _deny_authorization():
        raise HTTPException(status_code=403, detail={"code": "synthetic_iis_actor_denied"})

    app.dependency_overrides[route._IIS_READ] = _deny_authorization

    response = client.get(
        f"/workspaces/{workspace_id}/investigations/v2/cases",
        headers=_HEADER,
    )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "synthetic_iis_actor_denied"
    assert not any(event[0] == "case_access" for event in events)
    assert not any(event[0] == "context" for event in events)
