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
        detail_not_found=False,
        reply_not_found=False,
        reply_conflict=False,
        platform_grant_denied=False,
        platform_grants={
            "feedback.triage",
            "feedback.assign",
            "feedback.investigate",
            "feedback.decide",
            "feedback.respond",
            "feedback.manage",
        },
        grant_checks=[],
        rls_context_details=[],
        operations_calls=[],
        operations_item=None,
        withdrawal_not_found=False,
        withdrawal_conflict=False,
        withdrawal_result=None,
        attachment_runtime_enabled=False,
        attachment_downloads=[],
        attachment_intent=None,
        attachment_confirm=None,
        attachment_download=None,
        attachment_preflight_result={
            "runtime_ready": "BLOCKED",
            "upload_feature_flag": "DISABLED",
            "storage": "NOT_CONFIGURED",
            "scanner": "NOT_CONFIGURED",
            "retention_policy": "NOT_CONFIGURED",
        },
        attachment_audit_events=[],
        shared_list={"items": [], "limit": 25, "next_cursor": None},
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

    def set_rls_feedback_context(db, *, shared_read=False, **kwargs):
        state.rls_context_calls.append((db is state.db, shared_read))
        state.rls_context_details.append(dict(kwargs))

    class FeedbackAccessDenied(PermissionError):
        pass

    class FeedbackConflict(RuntimeError):
        pass

    class FeedbackNotFound(LookupError):
        pass

    class FeedbackAttachmentConflict(FeedbackConflict):
        pass

    class FeedbackAttachmentNotFound(FeedbackNotFound):
        pass

    from app.services.feedback_centre_v1.attachments import (
        FeedbackAttachmentError,
        FeedbackAttachmentUnavailable,
    )

    def build_attachment_runtime(_settings):
        if not state.attachment_runtime_enabled:
            raise FeedbackAttachmentUnavailable("FEEDBACK_ATTACHMENT_UPLOAD_DISABLED")
        return (object(), SimpleNamespace(health_check=lambda: None, scan=lambda _data: None), "TEST_RETENTION", 365)

    def build_attachment_storage(_settings):
        # Reading an already-clean file is independent of enabling new uploads.
        return SimpleNamespace(get=lambda _key, _version=None: b"clean-data")

    def create_customer_feedback_attachment_intent(_db, **kwargs):
        if state.attachment_intent is not None:
            return dict(state.attachment_intent)
        return {
            "attachment_id": UUID("00000000-0000-4000-8000-000000000004"),
            "feedback_id": kwargs["feedback_id"],
            "filename": kwargs["filename"],
            "media_type": kwargs["media_type"],
            "byte_length": kwargs["byte_length"],
            "sha256_hex": kwargs["sha256_hex"],
            "scan_status": "PENDING",
            "upload_expires_at": datetime(2026, 12, 24, tzinfo=timezone.utc),
            "upload_intent_ttl_seconds": 900,
        }

    def confirm_customer_feedback_attachment(_db, **kwargs):
        if state.attachment_confirm is not None:
            return dict(state.attachment_confirm)
        return {
            "attachment_id": kwargs["attachment_id"],
            "feedback_id": kwargs["feedback_id"],
            "filename": "evidence.txt",
            "media_type": "text/plain",
            "byte_length": len(kwargs["content"]),
            "scan_status": "CLEAN",
            "scanned_at": datetime(2026, 12, 24, tzinfo=timezone.utc),
            "retention_expires_at": None,
        }

    def get_customer_feedback_attachment(_db, **kwargs):
        if state.attachment_download is not None:
            return dict(state.attachment_download)
        return {
            "attachment_id": kwargs["attachment_id"],
            "opaque_storage_key": "feedback/clean/7/00000000-0000-4000-8000-000000000001/00000000-0000-4000-8000-000000000004",
            "storage_version_id": "v1",
            "filename": "evidence.txt",
            "media_type": "text/plain",
            "byte_length": 10,
            "sha256_hex": "e7596bdf2efe3622856be06d70e28d219453bebdc69b408e172d6d6f0c73b29e",
            "uploaded_by_user_id": 11,
        }

    def record_customer_feedback_attachment_download(*_args, **_kwargs):
        state.attachment_downloads.append(True)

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

    def get_customer_feedback_item(_db, **_kwargs):
        if state.detail_not_found:
            raise FeedbackNotFound("FEEDBACK_NOT_FOUND")
        return {
            "feedback_id": UUID("00000000-0000-4000-8000-000000000001"),
            "workspace_id": 7,
            "public_reference": "TTL-FB-2026-000001",
            "feedback_type_code": "positive_feedback",
            "sentiment_code": "positive",
            "product_area_code": "dashboard",
            "title": "Helpful dashboard",
            "description": "The dashboard summary is clear.",
            "expected_outcome": None,
            "actual_outcome": None,
            "reproduction_steps": None,
            "frequency_code": None,
            "user_impact": None,
            "form_version": "1.0",
            "form_answers": {"what_worked_well": "Clear status."},
            "visibility": "PRIVATE",
            "customer_status_label": "Received",
            "customer_status_summary": None,
            "customer_decision_code": None,
            "customer_decision_rationale": None,
            "created_at": datetime(2026, 12, 24, tzinfo=timezone.utc),
            "updated_at": datetime(2026, 12, 24, tzinfo=timezone.utc),
            "row_version": 1,
            "messages": [],
        }

    def add_customer_feedback_message(_db, **kwargs):
        if state.reply_not_found:
            raise FeedbackNotFound("FEEDBACK_NOT_FOUND")
        if state.reply_conflict:
            raise FeedbackConflict("FEEDBACK_REPLY_WINDOW_CLOSED")
        return {
            "message_id": UUID("00000000-0000-4000-8000-000000000002"),
            "author_kind": "CUSTOMER",
            "body_text": kwargs["body_text"],
            "created_at": datetime(2026, 12, 24, tzinfo=timezone.utc),
        }

    def require_active_platform_feedback_grant(_db, *, user_id, capability_code):
        state.grant_checks.append(capability_code)
        if state.platform_grant_denied or capability_code not in state.platform_grants:
            raise FeedbackAccessDenied("FEEDBACK_PLATFORM_CAPABILITY_REQUIRED")

    def has_active_platform_feedback_grant(_db, *, user_id, capability_code):
        return capability_code in state.platform_grants

    def require_any_active_platform_feedback_grant(_db, *, user_id, capability_codes):
        state.grant_checks.append(tuple(capability_codes))
        if state.platform_grant_denied:
            raise FeedbackAccessDenied("FEEDBACK_PLATFORM_CAPABILITY_REQUIRED")
        for capability in capability_codes:
            if capability in state.platform_grants:
                return capability
        raise FeedbackAccessDenied("FEEDBACK_PLATFORM_CAPABILITY_REQUIRED")

    def get_platform_feedback_item(_db, *, feedback_id):
        state.operations_calls.append(("detail", feedback_id))
        if state.operations_item is not None:
            return dict(state.operations_item)
        return {
            "item": {
                "feedback_id": feedback_id,
                "workspace_id": 7,
                "submitter_user_id": 22,
                "public_reference": "TTL-FB-2026-000001",
                "feedback_type_code": "positive_feedback",
                "sentiment_code": "positive",
                "product_area_code": "dashboard",
                "title": "Helpful dashboard",
                "description": "The dashboard summary is clear.",
                "expected_outcome": None,
                "actual_outcome": None,
                "reproduction_steps": None,
                "frequency_code": None,
                "user_impact": None,
                "form_answers": {"what_worked_well": "Clear status."},
                "visibility": "PRIVATE",
                "workflow_status": "RECEIVED",
                "user_reported_impact": "LOW",
                "internal_severity": None,
                "internal_priority": None,
                "assigned_team_code": None,
                "customer_status_label": "Received",
                "customer_status_summary": None,
                "customer_decision_code": None,
                "customer_decision_rationale": None,
                "decision_visibility": "HIDDEN",
                "route_key": "dashboard.overview",
                "release_identifier": "2.4.0",
                "row_version": 1,
                "created_at": datetime(2026, 12, 24, tzinfo=timezone.utc),
                "updated_at": datetime(2026, 12, 24, tzinfo=timezone.utc),
                "resolved_at": None,
                "closed_at": None,
            },
            "messages": [],
            "events": [],
            "assignments": [],
            "decisions": [],
            "links": [],
        }

    def assign_platform_feedback_item(_db, **kwargs):
        state.operations_calls.append(("assign", kwargs))
        return {"assignment_id": UUID("00000000-0000-4000-8000-000000000010"), "row_version": kwargs["expected_row_version"] + 1}

    def update_platform_feedback_workflow(_db, **kwargs):
        state.operations_calls.append(("workflow", kwargs))
        return {
            "feedback_id": kwargs["feedback_id"],
            "workflow_status": kwargs["workflow_status"],
            "customer_status_label": "Investigating",
            "customer_status_summary": "The TTL team is investigating your feedback.",
            "row_version": kwargs["expected_row_version"] + 1,
        }

    def add_platform_feedback_message(_db, **kwargs):
        state.operations_calls.append(("message", kwargs))
        return {
            "message_id": UUID("00000000-0000-4000-8000-000000000011"),
            "author_kind": "TTL_STAFF",
            "visibility_class": kwargs["visibility_class"],
            "body_text": kwargs["body_text"],
            "created_at": datetime(2026, 12, 24, tzinfo=timezone.utc),
        }

    def create_platform_feedback_decision(_db, **kwargs):
        state.operations_calls.append(("decision", kwargs))
        return {
            "decision_id": UUID("00000000-0000-4000-8000-000000000012"),
            "feedback_id": kwargs["feedback_id"],
            "decision_code": kwargs["decision_code"],
            "decision_version": 1,
            "customer_visible": kwargs["customer_visibility"] != "HIDDEN",
            "decision_visibility": kwargs["customer_visibility"],
            "row_version": kwargs["expected_row_version"] + 1,
        }

    def create_platform_feedback_link(_db, **kwargs):
        state.operations_calls.append(("link", kwargs))
        return {
            "link_id": UUID("00000000-0000-4000-8000-000000000013"),
            "feedback_id": kwargs["feedback_id"],
            "link_kind": kwargs["link_kind"],
            "target_system": kwargs["target_system"],
            "target_reference": kwargs["target_reference"],
            "target_uri": kwargs["target_uri"],
            "link_status": "ACTIVE",
            "created_at": datetime(2026, 12, 24, tzinfo=timezone.utc),
            "row_version": kwargs["expected_row_version"] + 1,
        }

    def request_customer_feedback_withdrawal(_db, **kwargs):
        if state.withdrawal_not_found:
            raise FeedbackNotFound("FEEDBACK_NOT_FOUND")
        if state.withdrawal_conflict:
            raise FeedbackConflict("FEEDBACK_WITHDRAWAL_NOT_AVAILABLE")
        if state.withdrawal_result is not None:
            return dict(state.withdrawal_result)
        return {
            "feedback_id": kwargs["feedback_id"],
            "event_id": UUID("00000000-0000-4000-8000-000000000003"),
            "workflow_status": "RECEIVED",
            "withdrawal_requested": True,
            "duplicate_request": False,
            "requested_at": datetime(2026, 12, 24, tzinfo=timezone.utc),
        }

    service = _module(
        "app.services.feedback_centre_v1.service",
        FeedbackAccessDenied=FeedbackAccessDenied,
        FeedbackConflict=FeedbackConflict,
        FeedbackNotFound=FeedbackNotFound,
        add_customer_feedback_message=add_customer_feedback_message,
        create_feedback_item=create_feedback_item,
        get_customer_feedback_item=get_customer_feedback_item,
        get_active_feedback_form_catalogue=get_active_feedback_form_catalogue,
        list_active_categories=list_active_categories,
        list_customer_feedback=lambda _db, **kwargs: (
            state.shared_list if kwargs.get("include_shared") else {"items": [], "limit": kwargs.get("limit", 25), "next_cursor": None}
        ),
        list_platform_feedback_queue=lambda *_args, **_kwargs: [],
        require_active_platform_feedback_grant=require_active_platform_feedback_grant,
        has_active_platform_feedback_grant=has_active_platform_feedback_grant,
        require_any_active_platform_feedback_grant=require_any_active_platform_feedback_grant,
        get_platform_feedback_item=get_platform_feedback_item,
        assign_platform_feedback_item=assign_platform_feedback_item,
        update_platform_feedback_workflow=update_platform_feedback_workflow,
        add_platform_feedback_message=add_platform_feedback_message,
        create_platform_feedback_decision=create_platform_feedback_decision,
        create_platform_feedback_link=create_platform_feedback_link,
        request_customer_feedback_withdrawal=request_customer_feedback_withdrawal,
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
        "app.core.config": _module(
            "app.core.config",
            settings=SimpleNamespace(
                TTL_FEEDBACK_ATTACHMENT_UPLOAD_ENABLED=state.attachment_runtime_enabled,
                TTL_FEEDBACK_CENTRE_V1_ENABLED=False,
            ),
        ),
        "app.core.db": _module("app.core.db", get_db=get_db),
        "app.services.audit_service": _module(
            "app.services.audit_service",
            log_audit_event=lambda _db, **kwargs: state.attachment_audit_events.append(kwargs),
        ),
        "app.core.rls_context": _module(
            "app.core.rls_context",
            set_rls_feedback_context=set_rls_feedback_context,
        ),
        "app.models.user": _module("app.models.user", User=type("User", (), {})),
        "app.services.authorization_v2.capabilities": _module(
            "app.services.authorization_v2.capabilities",
            FEEDBACK_SHARED_READ="feedback.shared.read",
        ),
        "app.services.feedback_centre_v1.service": _module(
            "app.services.feedback_centre_v1.service",
            **{
                **service.__dict__,
                "FeedbackAttachmentConflict": FeedbackAttachmentConflict,
                "FeedbackAttachmentNotFound": FeedbackAttachmentNotFound,
                "create_customer_feedback_attachment_intent": create_customer_feedback_attachment_intent,
                "confirm_customer_feedback_attachment": confirm_customer_feedback_attachment,
                "get_customer_feedback_attachment": get_customer_feedback_attachment,
                "record_customer_feedback_attachment_download": record_customer_feedback_attachment_download,
            },
        ),
        "app.services.feedback_centre_v1.attachment_storage": _module(
            "app.services.feedback_centre_v1.attachment_storage",
            build_feedback_attachment_runtime=build_attachment_runtime,
            build_feedback_attachment_storage=build_attachment_storage,
            preflight_feedback_attachment_runtime=lambda _settings: dict(state.attachment_preflight_result),
        ),
    }

    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)

    route_module_name = "app.api.routes.feedback_centre_v1"
    monkeypatch.delitem(sys.modules, route_module_name, raising=False)
    route_module = importlib.import_module(route_module_name)
    monkeypatch.setitem(sys.modules, route_module_name, route_module)
    monkeypatch.setattr(route_module.settings, "TTL_FEEDBACK_CENTRE_V1_ENABLED", True)

    app = FastAPI()
    app.include_router(route_module.router, prefix="/api")
    client = TestClient(app)
    return SimpleNamespace(
        client=client,
        state=state,
        router=route_module.router,
        settings=route_module.settings,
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



def test_customer_routes_return_not_found_while_feedback_centre_feature_is_disabled(feedback_route_client):
    feedback_route_client.settings.TTL_FEEDBACK_CENTRE_V1_ENABLED = False

    response = feedback_route_client.client.get("/api/workspaces/7/feedback/v1/forms")

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "FEEDBACK_CENTRE_UNAVAILABLE"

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


def test_feedback_router_exposes_attachment_routes_but_uploads_remain_disabled(feedback_route_client):
    paths = {route.path for route in feedback_route_client.router.routes}
    assert any(path.endswith("/attachments/intents") for path in paths)
    assert any("/attachments/{attachment_id}/content" in path for path in paths)
    assert feedback_route_client.state.attachment_runtime_enabled is False


def test_customer_feedback_list_route_returns_authenticated_empty_page(feedback_route_client):
    response = feedback_route_client.client.get("/api/workspaces/7/feedback/v1/items")

    assert response.status_code == 200
    assert response.json() == {"items": [], "limit": 25, "next_cursor": None}


def test_customer_feedback_list_shared_scope_requires_capability(feedback_route_client):
    response = feedback_route_client.client.get(
        "/api/workspaces/7/feedback/v1/items?include_shared=true"
    )

    assert response.status_code == 403
    assert feedback_route_client.state.rls_context_calls == []


def test_customer_feedback_list_shared_scope_sets_rls_context(feedback_route_client):
    feedback_route_client.state.capabilities.add("feedback.shared.read")
    response = feedback_route_client.client.get(
        "/api/workspaces/7/feedback/v1/items?include_shared=true"
    )

    assert response.status_code == 200
    assert feedback_route_client.state.rls_context_calls == [(True, True)]


def test_customer_feedback_detail_route_returns_versioned_customer_projection(feedback_route_client):
    response = feedback_route_client.client.get(
        "/api/workspaces/7/feedback/v1/items/00000000-0000-4000-8000-000000000001"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["form_version"] == "1.0"
    assert body["form_answers"] == {"what_worked_well": "Clear status."}
    assert "internal_severity" not in body


def test_customer_feedback_detail_maps_not_found_to_404(feedback_route_client):
    feedback_route_client.state.detail_not_found = True
    response = feedback_route_client.client.get(
        "/api/workspaces/7/feedback/v1/items/00000000-0000-4000-8000-000000000001"
    )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "FEEDBACK_NOT_FOUND"


def test_customer_reply_route_returns_customer_visible_message(feedback_route_client):
    response = feedback_route_client.client.post(
        "/api/workspaces/7/feedback/v1/items/00000000-0000-4000-8000-000000000001/messages",
        json={"body_text": "  Please let me know when it is reviewed.  "},
    )

    assert response.status_code == 201
    assert response.json()["body_text"] == "Please let me know when it is reviewed."
    assert response.json()["author_kind"] == "CUSTOMER"


def test_customer_reply_route_maps_terminal_state_conflict_to_409(feedback_route_client):
    feedback_route_client.state.reply_conflict = True
    response = feedback_route_client.client.post(
        "/api/workspaces/7/feedback/v1/items/00000000-0000-4000-8000-000000000001/messages",
        json={"body_text": "Can I add context?"},
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "FEEDBACK_REPLY_WINDOW_CLOSED"


def test_customer_reply_route_maps_not_found_to_404(feedback_route_client):
    feedback_route_client.state.reply_not_found = True
    response = feedback_route_client.client.post(
        "/api/workspaces/7/feedback/v1/items/00000000-0000-4000-8000-000000000001/messages",
        json={"body_text": "Can I add context?"},
    )

    assert response.status_code == 404


def test_platform_feedback_queue_requires_an_active_grant(feedback_route_client):
    feedback_route_client.state.platform_grant_denied = True
    response = feedback_route_client.client.get("/api/platform/feedback/v1/queues/new")

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "FEEDBACK_PLATFORM_GRANT_REQUIRED"


def test_platform_feedback_queue_accepts_any_active_operations_grant(feedback_route_client):
    feedback_route_client.state.platform_grants = {"feedback.investigate"}
    response = feedback_route_client.client.get("/api/platform/feedback/v1/queues/all")

    assert response.status_code == 200
    assert feedback_route_client.state.grant_checks[-1] == (
        "feedback.triage",
        "feedback.assign",
        "feedback.investigate",
        "feedback.decide",
        "feedback.respond",
    )
    assert feedback_route_client.state.rls_context_calls == [(True, False)]


def test_platform_feedback_queue_sets_platform_rls_only_after_grant(feedback_route_client):
    response = feedback_route_client.client.get("/api/platform/feedback/v1/queues/new")

    assert response.status_code == 200
    assert feedback_route_client.state.rls_context_calls == [(True, False)]


def test_customer_route_rejects_workspace_context_mismatch(feedback_route_client):
    response = feedback_route_client.client.get("/api/workspaces/8/feedback/v1/forms")

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "FEEDBACK_WORKSPACE_CONTEXT_MISMATCH"



def test_customer_withdrawal_route_records_request_without_closing_item(feedback_route_client):
    response = feedback_route_client.client.post(
        "/api/workspaces/7/feedback/v1/items/00000000-0000-4000-8000-000000000001/withdraw"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["withdrawal_requested"] is True
    assert body["duplicate_request"] is False
    assert body["workflow_status"] == "RECEIVED"


def test_customer_withdrawal_route_returns_original_event_for_idempotent_retry(feedback_route_client):
    feedback_route_client.state.withdrawal_result = {
        "feedback_id": UUID("00000000-0000-4000-8000-000000000001"),
        "event_id": UUID("00000000-0000-4000-8000-000000000003"),
        "workflow_status": "CLOSED",
        "withdrawal_requested": True,
        "duplicate_request": True,
        "requested_at": datetime(2026, 12, 24, tzinfo=timezone.utc),
    }

    response = feedback_route_client.client.post(
        "/api/workspaces/7/feedback/v1/items/00000000-0000-4000-8000-000000000001/withdraw"
    )

    assert response.status_code == 200
    assert response.json()["duplicate_request"] is True
    assert response.json()["workflow_status"] == "CLOSED"


def test_customer_withdrawal_route_maps_not_found_to_404(feedback_route_client):
    feedback_route_client.state.withdrawal_not_found = True
    response = feedback_route_client.client.post(
        "/api/workspaces/7/feedback/v1/items/00000000-0000-4000-8000-000000000001/withdraw"
    )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "FEEDBACK_NOT_FOUND"


def test_customer_withdrawal_route_maps_closed_state_conflict_to_409(feedback_route_client):
    feedback_route_client.state.withdrawal_conflict = True
    response = feedback_route_client.client.post(
        "/api/workspaces/7/feedback/v1/items/00000000-0000-4000-8000-000000000001/withdraw"
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "FEEDBACK_WITHDRAWAL_NOT_AVAILABLE"



def test_attachment_intent_is_closed_when_upload_runtime_is_disabled(feedback_route_client):
    response = feedback_route_client.client.post(
        "/api/workspaces/7/feedback/v1/items/00000000-0000-4000-8000-000000000001/attachments/intents",
        json={
            "filename": "evidence.txt",
            "media_type": "text/plain",
            "byte_length": 10,
            "sha256_hex": "e7596bdf2efe3622856be06d70e28d219453bebdc69b408e172d6d6f0c73b29e",
        },
    )

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "FEEDBACK_ATTACHMENT_UPLOAD_DISABLED"


def test_attachment_content_upload_is_closed_when_upload_runtime_is_disabled(feedback_route_client):
    response = feedback_route_client.client.put(
        "/api/workspaces/7/feedback/v1/items/00000000-0000-4000-8000-000000000001/attachments/00000000-0000-4000-8000-000000000004/content",
        content=b"clean-data",
        headers={"Content-Type": "application/octet-stream"},
    )

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "FEEDBACK_ATTACHMENT_UPLOAD_DISABLED"


def test_clean_attachment_download_remains_available_when_new_uploads_are_disabled(feedback_route_client):
    response = feedback_route_client.client.get(
        "/api/workspaces/7/feedback/v1/items/00000000-0000-4000-8000-000000000001/attachments/00000000-0000-4000-8000-000000000004/content"
    )

    assert response.status_code == 200
    assert response.content == b"clean-data"
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert feedback_route_client.state.attachment_downloads == [True]



def test_attachment_runtime_preflight_requires_active_platform_manage_grant(feedback_route_client):
    feedback_route_client.state.platform_grant_denied = True
    response = feedback_route_client.client.get(
        "/api/platform/feedback/v1/attachments/runtime-preflight"
    )

    assert response.status_code == 403
    assert response.json()["detail"]["capability"] == "feedback.manage"
    assert feedback_route_client.state.rls_context_calls == []
    assert feedback_route_client.state.attachment_audit_events == []


def test_attachment_runtime_preflight_sets_platform_rls_audits_and_never_enables_uploads(feedback_route_client):
    response = feedback_route_client.client.get(
        "/api/platform/feedback/v1/attachments/runtime-preflight"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["runtime_ready"] == "BLOCKED"
    assert body["upload_feature_flag"] == "DISABLED"
    assert body["uploads_enabled"] is False
    assert feedback_route_client.state.rls_context_calls == [(True, False)]
    assert len(feedback_route_client.state.attachment_audit_events) == 1
    audit = feedback_route_client.state.attachment_audit_events[0]
    assert audit["event_type"] == "FEEDBACK_ATTACHMENT_RUNTIME_PREFLIGHT_EXECUTED"
    assert audit["provenance_scope"] == "PLATFORM"
    assert "application_key" not in str(response.json()).lower()


def test_fc_p04_operations_detail_requires_an_operator_grant_and_sets_record_read_context(feedback_route_client):
    feedback_route_client.state.platform_grants = {"feedback.triage"}
    response = feedback_route_client.client.get(
        "/api/platform/feedback/v1/items/00000000-0000-4000-8000-000000000001"
    )
    assert response.status_code == 200
    assert feedback_route_client.state.operations_calls[0][0] == "detail"
    context = feedback_route_client.state.rls_context_details[-1]
    assert context["platform_access"] is True
    assert context["record_manage"] is True
    assert context["security_access"] is False


@pytest.mark.parametrize(
    ("path", "method", "body", "required_capability"),
    [
        ("/assign", "post", {"expected_row_version": 1, "assigned_team_code": "product", "assignment_reason": "Initial triage assignment."}, "feedback.assign"),
        ("/workflow", "post", {"expected_row_version": 1, "workflow_status": "INVESTIGATION"}, "feedback.triage"),
        ("/internal-notes", "post", {"body_text": "Reproduced against the current release."}, "feedback.investigate"),
        ("/responses", "post", {"body_text": "We are investigating this report."}, "feedback.respond"),
        ("/decisions", "post", {"expected_row_version": 1, "decision_code": "PLANNED", "internal_rationale": "The impact and evidence support planned work."}, "feedback.decide"),
        ("/links", "post", {"expected_row_version": 1, "link_kind": "PULL_REQUEST", "target_system": "github", "target_reference": "PR-42", "target_uri": "https://github.com/example/repo/pull/42"}, "feedback.investigate"),
    ],
)
def test_fc_p04_operations_routes_require_the_specific_capability_before_rls(
    feedback_route_client, path, method, body, required_capability
):
    feedback_route_client.state.platform_grants = {"feedback.triage"}
    if required_capability == "feedback.triage":
        feedback_route_client.state.platform_grants = set()
    response = getattr(feedback_route_client.client, method)(
        "/api/platform/feedback/v1/items/00000000-0000-4000-8000-000000000001" + path,
        json=body,
    )
    assert response.status_code == 403
    assert feedback_route_client.state.rls_context_calls == []
    assert feedback_route_client.state.operations_calls == []
    assert required_capability in feedback_route_client.state.grant_checks


def test_fc_p04_assignment_sets_record_manage_only_after_assign_grant(feedback_route_client):
    feedback_route_client.state.platform_grants = {"feedback.assign"}
    response = feedback_route_client.client.post(
        "/api/platform/feedback/v1/items/00000000-0000-4000-8000-000000000001/assign",
        json={"expected_row_version": 1, "assigned_team_code": "product", "assignment_reason": "Initial triage assignment."},
    )
    assert response.status_code == 200
    assert feedback_route_client.state.operations_calls[-1][0] == "assign"
    context = feedback_route_client.state.rls_context_details[-1]
    assert context["platform_access"] is True
    assert context["record_manage"] is True
    assert context["security_access"] is False


def test_fc_p04_internal_notes_are_internal_only_and_response_requires_response_scope(feedback_route_client):
    feedback_route_client.state.platform_grants = {"feedback.investigate"}
    note = feedback_route_client.client.post(
        "/api/platform/feedback/v1/items/00000000-0000-4000-8000-000000000001/internal-notes",
        json={"body_text": "Internal reproduction notes."},
    )
    assert note.status_code == 200
    assert note.json()["visibility_class"] == "INTERNAL_ONLY"
    assert feedback_route_client.state.operations_calls[-1][1]["visibility_class"] == "INTERNAL_ONLY"
    feedback_route_client.state.platform_grants = {"feedback.investigate"}
    denied = feedback_route_client.client.post(
        "/api/platform/feedback/v1/items/00000000-0000-4000-8000-000000000001/responses",
        json={"body_text": "Customer-visible response."},
    )
    assert denied.status_code == 403


def test_fc_p04_response_sets_respond_scope_and_customer_visible_class(feedback_route_client):
    feedback_route_client.state.platform_grants = {"feedback.respond"}
    response = feedback_route_client.client.post(
        "/api/platform/feedback/v1/items/00000000-0000-4000-8000-000000000001/responses",
        json={"body_text": "We are investigating this report."},
    )
    assert response.status_code == 200
    assert response.json()["visibility_class"] == "CUSTOMER_VISIBLE"
    assert feedback_route_client.state.operations_calls[-1][1]["visibility_class"] == "CUSTOMER_VISIBLE"
    context = feedback_route_client.state.rls_context_details[-1]
    assert context["respond_access"] is True
    assert context["record_manage"] is True


def test_fc_p04_visible_decisions_require_response_scope_and_fully_approved_requires_manage(feedback_route_client):
    feedback_route_client.state.platform_grants = {"feedback.decide"}
    body = {"expected_row_version": 1, "decision_code": "PLANNED", "internal_rationale": "Work is planned.", "customer_visibility": "SUMMARY_ONLY", "customer_rationale": "This work is planned."}
    denied_summary = feedback_route_client.client.post(
        "/api/platform/feedback/v1/items/00000000-0000-4000-8000-000000000001/decisions",
        json=body,
    )
    assert denied_summary.status_code == 403
    feedback_route_client.state.platform_grants = {"feedback.decide", "feedback.respond"}
    body["customer_visibility"] = "FULL_APPROVED"
    denied_full = feedback_route_client.client.post(
        "/api/platform/feedback/v1/items/00000000-0000-4000-8000-000000000001/decisions",
        json=body,
    )
    assert denied_full.status_code == 403
    feedback_route_client.state.platform_grants = {"feedback.decide", "feedback.respond", "feedback.manage"}
    accepted = feedback_route_client.client.post(
        "/api/platform/feedback/v1/items/00000000-0000-4000-8000-000000000001/decisions",
        json=body,
    )
    assert accepted.status_code == 200
    assert accepted.json()["decision_visibility"] == "FULL_APPROVED"


def test_fc_p04_sensitive_operations_set_security_scope_only_with_security_manage_grant(feedback_route_client):
    feedback_route_client.state.platform_grants = {"feedback.assign"}
    denied_sensitive = feedback_route_client.client.post(
        "/api/platform/feedback/v1/items/00000000-0000-4000-8000-000000000001/assign",
        json={"expected_row_version": 1, "assigned_team_code": "product", "assignment_reason": "Sensitive assignment."},
    )
    assert denied_sensitive.status_code == 200
    assert feedback_route_client.state.rls_context_details[-1]["security_access"] is False
    feedback_route_client.state.platform_grants.add("feedback.security.manage")
    allowed_sensitive = feedback_route_client.client.post(
        "/api/platform/feedback/v1/items/00000000-0000-4000-8000-000000000001/assign",
        json={"expected_row_version": 2, "assigned_team_code": "security", "assignment_reason": "Sensitive assignment."},
    )
    assert allowed_sensitive.status_code == 200
    assert feedback_route_client.state.rls_context_details[-1]["security_access"] is True


def test_fc_p04_router_exposes_seven_internal_operations_routes(feedback_route_client):
    paths = {route.path for route in feedback_route_client.router.routes}
    assert any(path.endswith("/items/{feedback_id}") and "/platform/" in path for path in paths)
    assert any(path.endswith("/assign") for path in paths)
    assert any(path.endswith("/workflow") for path in paths)
    assert any(path.endswith("/internal-notes") for path in paths)
    assert any(path.endswith("/responses") for path in paths)
    assert any(path.endswith("/decisions") for path in paths)
    assert any(path.endswith("/links") for path in paths)
