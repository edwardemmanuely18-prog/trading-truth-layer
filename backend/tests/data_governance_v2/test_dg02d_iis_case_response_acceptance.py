from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from app.api.routes import investigation_center_v2 as route


_ACCESS_PURPOSE = "DG-02D response acceptance"
_PRINCIPAL_ID = 7301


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
        "title": f"Case {investigation_id}",
        "summary": "Synthetic response-acceptance fixture",
    }


def _configure(
    monkeypatch: pytest.MonkeyPatch,
    *,
    workspace_id: int,
    service: Any,
    events: list[tuple[str, Any]],
) -> tuple[object, object]:
    db = object()
    authorization = object()

    monkeypatch.setattr(route, "_actor_id", lambda _authorization: _PRINCIPAL_ID)

    def _require_case_access(db_arg, **kwargs):
        assert db_arg is db
        assert kwargs["workspace_id"] == workspace_id
        assert kwargs["principal_id"] == _PRINCIPAL_ID
        assert kwargs["action"] == "READ"
        assert kwargs["purpose"] == _ACCESS_PURPOSE
        events.append(("case_access", kwargs["investigation_id"]))

    def _resolve_context(db_arg, *, workspace_id: int):
        assert db_arg is db
        events.append(("context", workspace_id))
        return _context(workspace_id)

    monkeypatch.setattr(route, "require_case_access", _require_case_access)
    monkeypatch.setattr(route, "resolve_investigation_case_context", _resolve_context)
    monkeypatch.setattr(route, "InvestigationCenterService", lambda _db: service)
    return db, authorization


def _assert_case_context(case: dict[str, Any], workspace_id: int) -> None:
    assert case["data_governance"] == _context(workspace_id)
    assert case["data_governance"]["activation_enabled"] is False
    assert case["data_governance"]["catalogue_default_used"] is False
    assert (
        case["data_governance"]["context_semantics"]
        == "CASE_READ_TIME_METADATA_ONLY"
    )


def test_list_cases_returns_context_on_authorized_case_projections_only(monkeypatch):
    workspace_id = 1701
    source_cases = [_case("case-a", workspace_id), _case("case-b", workspace_id)]
    events: list[tuple[str, Any]] = []
    service = SimpleNamespace(list_accessible=lambda **_kwargs: source_cases)
    db, authorization = _configure(
        monkeypatch,
        workspace_id=workspace_id,
        service=service,
        events=events,
    )

    response = route.list_cases(
        workspace_id=workspace_id,
        status=None,
        claim_id=None,
        limit=50,
        access_purpose=_ACCESS_PURPOSE,
        authorization=authorization,
        db=db,
    )

    assert response["workspace_id"] == workspace_id
    assert len(response["investigations"]) == 2
    assert [event[0] for event in events] == ["case_access", "case_access", "context"]
    assert events[-1] == ("context", workspace_id)
    for returned_case in response["investigations"]:
        _assert_case_context(returned_case, workspace_id)
    assert all("data_governance" not in original for original in source_cases)
    assert all(
        returned is not original
        for returned, original in zip(response["investigations"], source_cases)
    )
    assert "data_governance" not in response


def test_list_investigations_resolves_context_for_the_requested_workspace(monkeypatch):
    workspace_id = 2904
    source_cases = [_case("legacy-case-a", workspace_id)]
    events: list[tuple[str, Any]] = []
    service = SimpleNamespace(list_accessible=lambda **_kwargs: source_cases)
    db, authorization = _configure(
        monkeypatch,
        workspace_id=workspace_id,
        service=service,
        events=events,
    )

    response = route.list_investigations(
        workspace_id=workspace_id,
        status=None,
        claim_id=None,
        limit=50,
        access_purpose=_ACCESS_PURPOSE,
        authorization=authorization,
        db=db,
    )

    assert response["workspace_id"] == workspace_id
    assert len(response["investigations"]) == 1
    _assert_case_context(response["investigations"][0], workspace_id)
    assert events == [
        ("case_access", "legacy-case-a"),
        ("context", workspace_id),
    ]
    assert "data_governance" not in response


@pytest.mark.parametrize("handler_name", ["list_cases", "list_investigations"])
def test_empty_case_lists_do_not_resolve_workspace_context(monkeypatch, handler_name):
    workspace_id = 4102
    events: list[tuple[str, Any]] = []
    service = SimpleNamespace(list_accessible=lambda **_kwargs: [])
    db, authorization = _configure(
        monkeypatch,
        workspace_id=workspace_id,
        service=service,
        events=events,
    )

    handler = getattr(route, handler_name)
    response = handler(
        workspace_id=workspace_id,
        status=None,
        claim_id=None,
        limit=50,
        access_purpose=_ACCESS_PURPOSE,
        authorization=authorization,
        db=db,
    )

    assert response == {"workspace_id": workspace_id, "investigations": []}
    assert events == []


def test_list_cases_filters_case_access_before_resolving_context(monkeypatch):
    workspace_id = 5110
    source_cases = [
        _case("authorized-case", workspace_id),
        _case("denied-case", workspace_id),
    ]
    events: list[tuple[str, Any]] = []
    service = SimpleNamespace(list_accessible=lambda **_kwargs: source_cases)
    db, authorization = _configure(
        monkeypatch,
        workspace_id=workspace_id,
        service=service,
        events=events,
    )

    class _SyntheticCaseAccessDenied(Exception):
        pass

    def _filtering_access(db_arg, **kwargs):
        events.append(("case_access", kwargs["investigation_id"]))
        if kwargs["investigation_id"] == "denied-case":
            raise _SyntheticCaseAccessDenied()
        assert db_arg is db
        assert kwargs["workspace_id"] == workspace_id
        assert kwargs["principal_id"] == _PRINCIPAL_ID
        assert kwargs["action"] == "READ"
        assert kwargs["purpose"] == _ACCESS_PURPOSE

    monkeypatch.setattr(route, "CaseAccessDenied", _SyntheticCaseAccessDenied)
    monkeypatch.setattr(route, "require_case_access", _filtering_access)

    response = route.list_cases(
        workspace_id=workspace_id,
        status=None,
        claim_id=None,
        limit=50,
        access_purpose=_ACCESS_PURPOSE,
        authorization=authorization,
        db=db,
    )

    assert [case["investigation_id"] for case in response["investigations"]] == [
        "authorized-case"
    ]
    assert events == [
        ("case_access", "authorized-case"),
        ("case_access", "denied-case"),
        ("context", workspace_id),
    ]
    _assert_case_context(response["investigations"][0], workspace_id)
    assert "data_governance" not in source_cases[0]
    assert "data_governance" not in source_cases[1]


def test_get_case_attaches_context_only_to_nested_case_projection(monkeypatch):
    workspace_id = 6205
    detail = {
        "case": _case("detail-case", workspace_id),
        "findings": [{"finding_id": "finding-1", "statement": "synthetic"}],
        "remediations": [{"remediation_id": "remediation-1", "action": "synthetic"}],
        "events": [{"event_id": "event-1", "payload": {"synthetic": True}}],
    }
    events: list[tuple[str, Any]] = []
    service = SimpleNamespace(get_case_detail=lambda **_kwargs: detail)
    db, authorization = _configure(
        monkeypatch,
        workspace_id=workspace_id,
        service=service,
        events=events,
    )

    response = route.get_case(
        workspace_id=workspace_id,
        investigation_id="detail-case",
        access_purpose=_ACCESS_PURPOSE,
        authorization=authorization,
        db=db,
    )

    _assert_case_context(response["case"], workspace_id)
    assert events == [
        ("case_access", "detail-case"),
        ("context", workspace_id),
    ]
    assert "data_governance" not in response
    for child_name in ("findings", "remediations", "events"):
        assert all("data_governance" not in child for child in response[child_name])
    assert "data_governance" not in detail["case"]


@pytest.mark.parametrize("workspace_id", [7301, 9907])
def test_get_investigation_uses_dynamic_workspace_and_case_allowlist(monkeypatch, workspace_id):
    detail = {
        "case": {
            **_case("compat-detail-case", workspace_id),
            "claim_id": 19,
            "version_number": 3,
            "composite_snapshot_id": "snapshot-x",
            "calculation_run_id": "run-y",
            "materiality": "HIGH",
            "trigger_source": "SYSTEM",
            "trigger_key": "trigger-x",
            "detected_at": "2026-12-01T00:00:00Z",
            "actor_id": 101,
            "metadata_json": {"source": "synthetic"},
            "private_internal_column": "must-not-escape",
        },
        "findings": [{"finding_id": "finding-2"}],
        "remediations": [{"remediation_id": "remediation-2"}],
        "events": [{"event_id": "event-2"}],
    }
    events: list[tuple[str, Any]] = []
    service = SimpleNamespace(get_case_detail=lambda **_kwargs: detail)
    db, authorization = _configure(
        monkeypatch,
        workspace_id=workspace_id,
        service=service,
        events=events,
    )

    response = route.get_investigation(
        workspace_id=workspace_id,
        investigation_id="compat-detail-case",
        access_purpose=_ACCESS_PURPOSE,
        authorization=authorization,
        db=db,
    )

    _assert_case_context(response["case"], workspace_id)
    assert response["case"]["workspace_id"] == workspace_id
    assert response["case"]["metadata"] == {"source": "synthetic"}
    assert "private_internal_column" not in response["case"]
    assert events == [
        ("case_access", "compat-detail-case"),
        ("context", workspace_id),
    ]
    for child_name in ("findings", "remediations", "events"):
        assert all("data_governance" not in child for child in response[child_name])
    assert "data_governance" not in response


def test_all_case_read_handlers_preserve_metadata_only_context_semantics(monkeypatch):
    workspace_id = 8801
    context = _context(workspace_id)
    events: list[tuple[str, Any]] = []

    # Exercise each handler through its normal projection path. Each service
    # response is synthetic and contains no persisted or customer data.
    cases = [_case("list-case", workspace_id)]
    detail = {
        "case": {
            **_case("detail-case", workspace_id),
            "claim_id": 1,
            "version_number": 1,
            "composite_snapshot_id": None,
            "calculation_run_id": None,
            "materiality": "LOW",
            "trigger_source": "SYSTEM",
            "trigger_key": "trigger",
            "detected_at": "2026-12-01T00:00:00Z",
            "actor_id": 1,
            "metadata_json": {},
        },
        "findings": [],
        "remediations": [],
        "events": [],
    }
    service = SimpleNamespace(
        list_accessible=lambda **_kwargs: cases,
        get_case_detail=lambda **_kwargs: detail,
    )
    db, authorization = _configure(
        monkeypatch,
        workspace_id=workspace_id,
        service=service,
        events=events,
    )

    responses = [
        route.list_cases(
            workspace_id=workspace_id,
            status=None,
            claim_id=None,
            limit=50,
            access_purpose=_ACCESS_PURPOSE,
            authorization=authorization,
            db=db,
        ),
        route.list_investigations(
            workspace_id=workspace_id,
            status=None,
            claim_id=None,
            limit=50,
            access_purpose=_ACCESS_PURPOSE,
            authorization=authorization,
            db=db,
        ),
        route.get_case(
            workspace_id=workspace_id,
            investigation_id="detail-case",
            access_purpose=_ACCESS_PURPOSE,
            authorization=authorization,
            db=db,
        ),
        route.get_investigation(
            workspace_id=workspace_id,
            investigation_id="detail-case",
            access_purpose=_ACCESS_PURPOSE,
            authorization=authorization,
            db=db,
        ),
    ]

    extracted = [
        responses[0]["investigations"][0]["data_governance"],
        responses[1]["investigations"][0]["data_governance"],
        responses[2]["case"]["data_governance"],
        responses[3]["case"]["data_governance"],
    ]
    assert extracted == [context, context, context, context]
    assert all(item["context_semantics"] == "CASE_READ_TIME_METADATA_ONLY" for item in extracted)
    assert all(item["activation_enabled"] is False for item in extracted)
    assert all(item["catalogue_default_used"] is False for item in extracted)


@pytest.mark.parametrize(
    "handler_name",
    ["list_cases", "list_investigations", "get_case", "get_investigation"],
)
def test_absent_registry_context_is_not_replaced_with_a_synthetic_default(
    monkeypatch, handler_name
):
    workspace_id = 12031
    events: list[tuple[str, Any]] = []
    case = _case("no-context-case", workspace_id)
    detail = {
        "case": {
            **case,
            "claim_id": 1,
            "version_number": 1,
            "composite_snapshot_id": None,
            "calculation_run_id": None,
            "materiality": "LOW",
            "trigger_source": "SYSTEM",
            "trigger_key": "synthetic-trigger",
            "detected_at": "2026-12-01T00:00:00Z",
            "actor_id": 1,
            "metadata_json": {},
        },
        "findings": [],
        "remediations": [],
        "events": [],
    }
    service = SimpleNamespace(
        list_accessible=lambda **_kwargs: [case],
        get_case_detail=lambda **_kwargs: detail,
    )
    db, authorization = _configure(
        monkeypatch,
        workspace_id=workspace_id,
        service=service,
        events=events,
    )
    monkeypatch.setattr(
        route,
        "resolve_investigation_case_context",
        lambda _db, *, workspace_id: events.append(("context_unavailable", workspace_id)) or None,
    )

    handler = getattr(route, handler_name)
    common = {
        "workspace_id": workspace_id,
        "access_purpose": _ACCESS_PURPOSE,
        "authorization": authorization,
        "db": db,
    }
    if handler_name in {"list_cases", "list_investigations"}:
        response = handler(status=None, claim_id=None, limit=50, **common)
        returned_cases = response["investigations"]
    else:
        response = handler(investigation_id="no-context-case", **common)
        returned_cases = [response["case"]]

    assert returned_cases
    assert all("data_governance" not in returned_case for returned_case in returned_cases)
    assert events[-1] == ("context_unavailable", workspace_id)
