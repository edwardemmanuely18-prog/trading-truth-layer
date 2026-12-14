from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.api.routes import workspace_settings_v2 as route


WORKSPACE_ID = 1
POLICY_ID = "598f04bf-a9c5-4786-bdd3-0488d2c2ff0c"
VERSION_ID = "5c5811ec-15b6-4b0a-82ac-d641d45ba440"
SUBMISSION_ID = "70000000-0000-4000-8000-000000000001"
DECISION_ID = "70000000-0000-4000-8000-000000000002"
ACTIVATION_ID = "70000000-0000-4000-8000-000000000003"
TEST_ACTOR_HEADER = "X-DG05-Test-Actor-ID"

SUBMIT_PATH = (
    f"/api/workspaces/{WORKSPACE_ID}/settings/v2/data-governance/"
    f"retention-policies/{POLICY_ID}/versions/{VERSION_ID}/submit"
)
DECISION_PATH = (
    f"/api/workspaces/{WORKSPACE_ID}/settings/v2/data-governance/"
    f"retention-submissions/{SUBMISSION_ID}/decision"
)
ACTIVATE_PATH = (
    f"/api/workspaces/{WORKSPACE_ID}/settings/v2/data-governance/"
    f"retention-policies/{POLICY_ID}/activate"
)

VALID_PAYLOADS = {
    "submit": {
        "expected_latest_version": 2,
        "submission_reason": (
            "HTTP contract test only; synthetic DG03 fixture; no record action authorized."
        ),
    },
    "decision": {
        "decision_code": "APPROVED",
        "decision_reason": "Independent HTTP contract review of synthetic fixture only.",
    },
    "activate": {
        "policy_version_id": VERSION_ID,
        "activation_reason": "HTTP contract test only; no record action authorized.",
    },
}

ROUTE_PATHS = {
    SUBMIT_PATH,
    DECISION_PATH,
    ACTIVATE_PATH,
}


def _make_client(
    *,
    db: object | None = None,
    allowed_actor_ids: set[int] | None = None,
) -> tuple[TestClient, object]:
    """Mount the real settings router with a test-only auth dependency override."""
    app = FastAPI()
    app.include_router(route.router, prefix="/api")
    fake_db = db if db is not None else object()
    permitted = allowed_actor_ids if allowed_actor_ids is not None else {4, 17, 14}

    def _db_dependency() -> object:
        return fake_db

    app.dependency_overrides[route.get_db] = _db_dependency

    # Route definitions use FastAPI path templates (for example {policy_id}),
    # while ROUTE_PATHS contains concrete fixture URLs with UUID values. Match
    # the APIRoutes by their endpoint functions, then independently verify the
    # registered templated paths exposed by the generated OpenAPI document.
    expected_endpoints = {
        route.post_workspace_data_governance_retention_submission,
        route.post_workspace_data_governance_retention_decision,
        route.post_workspace_data_governance_retention_activation,
    }
    source_routes = {
        api_route.endpoint: api_route
        for api_route in route.router.routes
        if isinstance(api_route, APIRoute)
        and api_route.endpoint in expected_endpoints
        and "POST" in (api_route.methods or set())
    }
    assert set(source_routes) == expected_endpoints

    expected_openapi_paths = {
        "/api/workspaces/{workspace_id}/settings/v2/data-governance/retention-policies/{policy_id}/versions/{policy_version_id}/submit",
        "/api/workspaces/{workspace_id}/settings/v2/data-governance/retention-submissions/{submission_id}/decision",
        "/api/workspaces/{workspace_id}/settings/v2/data-governance/retention-policies/{policy_id}/activate",
    }
    assert expected_openapi_paths.issubset(set(app.openapi().get("paths", {})))
    matched_routes = source_routes

    for api_route in matched_routes.values():
        auth_dependencies = [
            dependency.call
            for dependency in api_route.dependant.dependencies
            if dependency.call is not route.get_db
        ]
        assert len(auth_dependencies) == 1
        auth_dependency = auth_dependencies[0]

        def _test_authenticated_access(request: Request) -> SimpleNamespace:
            try:
                actor_id = int(request.headers.get(TEST_ACTOR_HEADER, "0"))
            except ValueError:
                actor_id = 0
            if actor_id not in permitted:
                raise HTTPException(status_code=403, detail="Synthetic authorization denial")
            return SimpleNamespace(user_id=actor_id, workspace_id=WORKSPACE_ID)

        app.dependency_overrides[auth_dependency] = _test_authenticated_access

    return TestClient(app), fake_db


def _post(client: TestClient, path: str, payload: dict[str, Any], actor_id: int):
    return client.post(path, json=payload, headers={TEST_ACTOR_HEADER: str(actor_id)})


def test_http_lifecycle_routes_forward_distinct_authenticated_actor_ids(monkeypatch):
    db = object()
    client, returned_db = _make_client(db=db)
    calls: list[tuple[str, object, dict[str, Any]]] = []

    def fake_submit(db_arg: object, **kwargs: Any) -> dict[str, Any]:
        calls.append(("submit", db_arg, kwargs))
        return {
            "workspace_id": kwargs["workspace_id"],
            "submission_id": SUBMISSION_ID,
            "policy_author_user_id": 1,
            "submitted_by_user_id": kwargs["actor_user_id"],
            "policy_version_id": kwargs["policy_version_id"],
            "version_number": kwargs["expected_latest_version"],
            "submission_sha256": "a" * 64,
        }

    def fake_decide(db_arg: object, **kwargs: Any) -> dict[str, Any]:
        calls.append(("decision", db_arg, kwargs))
        return {
            "workspace_id": kwargs["workspace_id"],
            "submission_id": kwargs["submission_id"],
            "decision_id": DECISION_ID,
            "policy_author_user_id": 1,
            "submitted_by_user_id": 4,
            "decided_by_user_id": kwargs["actor_user_id"],
            "decision_code": kwargs["decision_code"],
        }

    def fake_activate(db_arg: object, **kwargs: Any) -> dict[str, Any]:
        calls.append(("activation", db_arg, kwargs))
        return {
            "workspace_id": kwargs["workspace_id"],
            "policy_id": kwargs["policy_id"],
            "activation_event_id": ACTIVATION_ID,
            "policy_version_id": kwargs["policy_version_id"],
            "policy_author_user_id": 1,
            "submitted_by_user_id": 4,
            "decided_by_user_id": 17,
            "activated_by_user_id": kwargs["actor_user_id"],
            "current": {"policy_version_id": kwargs["policy_version_id"]},
        }

    monkeypatch.setattr(route, "submit_retention_policy_version", fake_submit)
    monkeypatch.setattr(route, "decide_retention_policy_submission", fake_decide)
    monkeypatch.setattr(route, "activate_retention_policy_version", fake_activate)

    submitted = _post(client, SUBMIT_PATH, VALID_PAYLOADS["submit"], actor_id=4)
    reviewed = _post(client, DECISION_PATH, VALID_PAYLOADS["decision"], actor_id=17)
    activated = _post(client, ACTIVATE_PATH, VALID_PAYLOADS["activate"], actor_id=14)

    assert submitted.status_code == 200, submitted.text
    assert reviewed.status_code == 200, reviewed.text
    assert activated.status_code == 200, activated.text
    assert submitted.json()["submitted_by_user_id"] == 4
    assert reviewed.json()["decided_by_user_id"] == 17
    assert activated.json()["activated_by_user_id"] == 14
    assert [entry[0] for entry in calls] == ["submit", "decision", "activation"]
    assert all(entry[1] is returned_db for entry in calls)
    assert [entry[2]["actor_user_id"] for entry in calls] == [4, 17, 14]
    assert all(entry[2]["workspace_id"] == WORKSPACE_ID for entry in calls)
    assert calls[0][2]["policy_id"] == POLICY_ID
    assert calls[0][2]["policy_version_id"] == VERSION_ID
    assert calls[1][2]["submission_id"] == SUBMISSION_ID
    assert calls[2][2]["policy_version_id"] == VERSION_ID


@pytest.mark.parametrize(
    ("path", "payload_key", "actor_id", "service_attribute"),
    [
        (SUBMIT_PATH, "submit", 4, "submit_retention_policy_version"),
        (DECISION_PATH, "decision", 17, "decide_retention_policy_submission"),
        (ACTIVATE_PATH, "activate", 14, "activate_retention_policy_version"),
    ],
)
def test_http_routes_map_service_conflicts_to_409(
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    payload_key: str,
    actor_id: int,
    service_attribute: str,
):
    client, _db = _make_client()

    def _conflict(*_args: Any, **_kwargs: Any):
        raise route.DataGovernanceConflict("Synthetic DG05 lifecycle conflict")

    monkeypatch.setattr(route, service_attribute, _conflict)
    response = _post(client, path, VALID_PAYLOADS[payload_key], actor_id)
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"].startswith("data_governance_retention_")


@pytest.mark.parametrize(
    ("path", "payload_key", "actor_id", "service_attribute"),
    [
        (SUBMIT_PATH, "submit", 4, "submit_retention_policy_version"),
        (DECISION_PATH, "decision", 17, "decide_retention_policy_submission"),
        (ACTIVATE_PATH, "activate", 14, "activate_retention_policy_version"),
    ],
)
def test_http_routes_return_404_for_missing_workspace_scoped_objects(
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    payload_key: str,
    actor_id: int,
    service_attribute: str,
):
    client, _db = _make_client()

    def _missing(*_args: Any, **_kwargs: Any):
        raise route.DataGovernanceNotFound("Synthetic workspace-scoped object not found")

    monkeypatch.setattr(route, service_attribute, _missing)
    response = _post(client, path, VALID_PAYLOADS[payload_key], actor_id)
    assert response.status_code == 404, response.text
    assert response.json()["detail"] == "Synthetic workspace-scoped object not found"


@pytest.mark.parametrize(
    ("path", "payload_key", "service_attribute"),
    [
        (SUBMIT_PATH, "submit", "submit_retention_policy_version"),
        (DECISION_PATH, "decision", "decide_retention_policy_submission"),
        (ACTIVATE_PATH, "activate", "activate_retention_policy_version"),
    ],
)
def test_http_authorization_denial_prevents_lifecycle_service_call(
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    payload_key: str,
    service_attribute: str,
):
    client, _db = _make_client(allowed_actor_ids={4, 17, 14})
    monkeypatch.setattr(
        route,
        service_attribute,
        lambda *_args, **_kwargs: pytest.fail(
            "Lifecycle service must not run after authorization denial"
        ),
    )
    response = _post(client, path, VALID_PAYLOADS[payload_key], actor_id=99)
    assert response.status_code == 403, response.text
    assert response.json()["detail"] == "Synthetic authorization denial"


def test_http_submission_validation_rejects_nonpositive_expected_latest_version(monkeypatch):
    client, _db = _make_client()
    monkeypatch.setattr(
        route,
        "submit_retention_policy_version",
        lambda *_args, **_kwargs: pytest.fail(
            "Invalid payload must be rejected before service call"
        ),
    )
    payload = {
        "expected_latest_version": 0,
        "submission_reason": "Invalid version number must fail schema validation.",
    }
    response = _post(client, SUBMIT_PATH, payload, actor_id=4)
    assert response.status_code == 422, response.text
