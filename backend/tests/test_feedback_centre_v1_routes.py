from __future__ import annotations

import importlib
import sys
from datetime import datetime, timezone
from types import ModuleType, SimpleNamespace
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


def _module(name: str, **attributes):
    module = ModuleType(name)
    for key, value in attributes.items():
        setattr(module, key, value)
    return module


@pytest.fixture
def feedback_route_client(monkeypatch):
    state = SimpleNamespace(
        workspace_id=7,
        user_id=11,
        capabilities=set(),
        created=[],
        rls_context_calls=[],
        db=object(),
    )

    class V2WorkspaceAuthorization:
        pass

    def require_v2_workspace_access():
        return SimpleNamespace(
            workspace_id=state.workspace_id,
            user_id=state.user_id,
            user=SimpleNamespace(id=state.user_id),
            effective_access=SimpleNamespace(capabilities=state.capabilities),
        )

    def get_db():
        return state.db

    def get_current_user():
        return SimpleNamespace(id=state.user_id)

    def set_rls_feedback_context(db, *, shared_read=False, **_kwargs):
        state.rls_context_calls.append((db is state.db, shared_read))

    class FeedbackAccessDenied(PermissionError):
        pass

    class FeedbackConflict(RuntimeError):
        pass

    class FeedbackNotFound(LookupError):
        pass

    def get_active_feedback_form_catalogue(_db):
        return {
            "version": "1.0",
            "common_fields": [],
            "forms": [{"feedback_type_code": "positive_feedback", "fields": []}],
            "attachments": {"enabled": False},
        }

    def list_active_categories(_db):
        return [
            {
                "category_kind": "TYPE",
                "code": "positive_feedback",
                "display_name": "Positive feedback",
                "description": "A positive experience.",
                "sort_order": 10,
            }
        ]

    def create_feedback_item(_db, *, workspace_id, submitter_user_id, idempotency_key, payload):
        state.created.append({
            "workspace_id": workspace_id,
            "submitter_user_id": submitter_user_id,
            "idempotency_key": idempotency_key,
            "payload": dict(payload),
        })
        return {
            "feedback_id": "00000000-0000-4000-8000-000000000001",
            "public_reference": "TTL-FB-2026-000001",
            "form_version": payload["form_version"],
            "workflow_status": "RECEIVED",
            "created_at": datetime(2026, 12, 24, tzinfo=timezone.utc),
            "duplicate_request": False,
        }

    service = _module(
        "app.services.feedback_centre_v1.service",
        FeedbackAccessDenied=FeedbackAccessDenied,
        FeedbackConflict=FeedbackConflict,
        FeedbackNotFound=FeedbackNotFound,
        add_customer_feedback_message=lambda *_args, **_kwargs: {},
        create_feedback_item=create_feedback_item,
        get_customer_feedback_item=lambda *_args, **_kwargs: {},
        get_active_feedback_form_catalogue=get_active_feedback_form_catalogue,
        list_active_categories=list_active_categories,
        list_customer_feedback=lambda *_args, **_kwargs: {"items": [], "limit": 25, "next_cursor": None},
        list_platform_feedback_queue=lambda *_args, **_kwargs: [],
        require_active_platform_feedback_grant=lambda *_args, **_kwargs: None,
    )

    modules = {
        "app.api.authorization_v2_deps": _module(
            "app.api.authorization_v2_deps",
            V2WorkspaceAuthorization=V2WorkspaceAuthorization,
            require_v2_workspace_access=require_v2_workspace_access,
        ),
        "app.api.deps": _module(
            "app.api.deps",
            get_current_user=get_current_user,
        ),
        "app.core.db": _module("app.core.db", get_db=get_db),
        "app.core.rls_context": _module(
            "app.core.rls_context",
            set_rls_feedback_context=set_rls_feedback_context,
        ),
        "app.models.user": _module("app.models.user", User=type("User", (), {})),
        "app.services.authorization_v2.capabilities": _module(
            "app.services.authorization_v2.capabilities",
            FEEDBACK_SHARED_READ="feedback.shared.read",
        ),
        "app.services.feedback_centre_v1.service": service,
    }

    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)

    route_module_name = "app.api.routes.feedback_centre_v1"
    monkeypatch.delitem(sys.modules, route_module_name, raising=False)
    route_module = importlib.import_module(route_module_name)
    monkeypatch.setitem(sys.modules, route_module_name, route_module)

    app = FastAPI()
    app.include_router(route_module.router, prefix="/api")
    client = TestClient(app)
    return SimpleNamespace(
        client=client,
        state=state,
        router=route_module.router,
    )


def _valid_submission(**overrides):
    payload = {
        "feedback_type_code": "positive_feedback",
        "sentiment_code": "positive",
        "product_area_code": "dashboard",
        "title": "Helpful dashboard",
        "description": "The dashboard summary is clear.",
        "form_answers": {"what_worked_well": "Clear status and navigation."},
        "route_key": "dashboard.overview",
        "release_identifier": "2.4.0",
    }
    payload.update(overrides)
    return payload


def _headers(**overrides):
    headers = {
        "Idempotency-Key": "feedback-key-0001",
        "Feedback-Form-Version": "1.0",
    }
    headers.update(overrides)
    return headers


def test_authenticated_form_catalogue_endpoint_returns_version_and_upload_gate(feedback_route_client):
    response = feedback_route_client.client.get("/api/workspaces/7/feedback/v1/forms")

    assert response.status_code == 200
    body = response.json()
    assert body["version"] == "1.0"
    assert body["attachments"]["enabled"] is False


def test_submission_endpoint_passes_verified_workspace_and_form_version_to_service(feedback_route_client):
    response = feedback_route_client.client.post(
        "/api/workspaces/7/feedback/v1/items",
        headers=_headers(),
        json=_valid_submission(),
    )

    assert response.status_code == 201
    assert response.json()["form_version"] == "1.0"
    saved = feedback_route_client.state.created[0]
    assert saved["workspace_id"] == 7
    assert saved["submitter_user_id"] == 11
    assert saved["payload"]["form_version"] == "1.0"
    assert saved["payload"]["form_answers"] == {
        "what_worked_well": "Clear status and navigation."
    }


@pytest.mark.parametrize(
    "headers",
    [
        {"Feedback-Form-Version": "1.0"},
        {"Idempotency-Key": "feedback-key-0001"},
        {},
    ],
)
def test_submission_endpoint_requires_both_version_and_idempotency_headers(feedback_route_client, headers):
    response = feedback_route_client.client.post(
        "/api/workspaces/7/feedback/v1/items",
        headers=headers,
        json=_valid_submission(),
    )

    assert response.status_code == 422
    assert feedback_route_client.state.created == []


def test_submission_endpoint_rejects_unsupported_form_version(feedback_route_client):
    response = feedback_route_client.client.post(
        "/api/workspaces/7/feedback/v1/items",
        headers=_headers(**{"Feedback-Form-Version": "9.9"}),
        json=_valid_submission(),
    )

    assert response.status_code == 422
    assert feedback_route_client.state.created == []


def test_submission_endpoint_requires_explicit_shared_read_capability(feedback_route_client):
    response = feedback_route_client.client.post(
        "/api/workspaces/7/feedback/v1/items",
        headers=_headers(),
        json=_valid_submission(visibility="WORKSPACE_SHARED"),
    )

    assert response.status_code == 403
    assert feedback_route_client.state.created == []
    assert feedback_route_client.state.rls_context_calls == []


def test_shared_feedback_submission_sets_shared_read_rls_context(feedback_route_client):
    feedback_route_client.state.capabilities.add("feedback.shared.read")
    response = feedback_route_client.client.post(
        "/api/workspaces/7/feedback/v1/items",
        headers=_headers(),
        json=_valid_submission(visibility="WORKSPACE_SHARED"),
    )

    assert response.status_code == 201
    assert feedback_route_client.state.rls_context_calls == [(True, True)]


def test_submission_endpoint_rejects_path_or_query_data_as_context(feedback_route_client):
    response = feedback_route_client.client.post(
        "/api/workspaces/7/feedback/v1/items",
        headers=_headers(),
        json=_valid_submission(route_key="dashboard.overview?token=private"),
    )

    assert response.status_code == 422
    assert feedback_route_client.state.created == []


def test_feedback_router_does_not_expose_attachment_upload_before_storage_acceptance(feedback_route_client):
    paths = {route.path for route in feedback_route_client.router.routes}
    assert not any("attachment" in path.lower() or "upload" in path.lower() for path in paths)
