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
        rls_context_args=[],
        db=object(),
        detail_not_found=False,
        reply_not_found=False,
        reply_conflict=False,
        platform_grant_denied=False,
        platform_grant_denied_capabilities=set(),
        platform_grant_calls=[],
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
        shared_list={"items": [], "limit": 25, "total_count": 0, "next_cursor": None},
        list_calls=[],
        overview_calls=[],
        overview_result={
            "total_submissions": 4,
            "received": 1,
            "under_review": 1,
            "action_tracking": 1,
            "awaiting_customer": 1,
            "resolved": 1,
            "closed": 0,
            "status_counts": {"RECEIVED": 1, "UNDER_REVIEW": 1, "INVESTIGATION": 1, "AWAITING_SUBMITTER": 1},
        },
        staff_access_mode="MANAGER",
        staff_access_me={"capabilities": [], "grants": []},
        staff_access_queue=[],
        staff_access_calls=[],
        staff_access_denied=False,
        staff_access_conflict=False,
        staff_access_not_found=False,
        notification_list_calls=[],
        notification_update_calls=[],
        notification_page={
            "items": [{
                "notification_id": "00000000-0000-4000-8000-000000000020",
                "source_domain": "feedback_centre",
                "source_event_type": "FEEDBACK_SUBMITTED",
                "severity": "INFO",
                "occurred_at": datetime(2026, 12, 28, tzinfo=timezone.utc),
                "title_text": "New customer feedback submitted",
                "summary_text": "Feedback TTL-FB-2026-000001 is awaiting triage.",
                "recipient_state": "UNREAD",
                "created_at": datetime(2026, 12, 28, tzinfo=timezone.utc),
                "updated_at": datetime(2026, 12, 28, tzinfo=timezone.utc),
                "read_at": None,
                "archived_at": None,
            }],
            "unread_count": 1,
            "limit": 8,
        },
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
        state.rls_context_args.append(dict(kwargs))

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

    def require_active_platform_feedback_grant(*_args, **_kwargs):
        state.platform_grant_calls.append(_kwargs.get("capability_code"))
        if state.platform_grant_denied or _kwargs.get("capability_code") in state.platform_grant_denied_capabilities:
            raise FeedbackAccessDenied("FEEDBACK_PLATFORM_CAPABILITY_REQUIRED")

    class PlatformFeedbackNotificationNotFound(LookupError):
        pass

    class PlatformFeedbackNotificationConflict(RuntimeError):
        pass

    def list_platform_feedback_notifications(_db, **kwargs):
        state.notification_list_calls.append(dict(kwargs))
        return dict(state.notification_page)

    def update_platform_feedback_notification_state(_db, **kwargs):
        state.notification_update_calls.append(dict(kwargs))
        item = dict(state.notification_page["items"][0])
        item["recipient_state"] = kwargs["recipient_state"]
        item["updated_at"] = datetime(2026, 12, 28, 1, tzinfo=timezone.utc)
        item["read_at"] = item["updated_at"] if kwargs["recipient_state"] == "READ" else None
        return item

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

    def list_customer_feedback(_db, **kwargs):
        state.list_calls.append(dict(kwargs))
        return state.shared_list if kwargs.get("include_shared") else {
            "items": [], "limit": kwargs.get("limit", 25), "total_count": 0, "next_cursor": None
        }

    def get_customer_feedback_overview(_db, **kwargs):
        state.overview_calls.append(dict(kwargs))
        return dict(state.overview_result)

    def get_my_staff_access(_db, **kwargs):
        state.staff_access_calls.append(("me", dict(kwargs)))
        if state.staff_access_denied:
            raise FeedbackAccessDenied("TTL_STAFF_ACCESS_VERIFIED_ACCOUNT_REQUIRED")
        return dict(state.staff_access_me)

    def request_staff_access(_db, **kwargs):
        state.staff_access_calls.append(("request", dict(kwargs)))
        if state.staff_access_conflict:
            raise FeedbackConflict("TTL_STAFF_ACCESS_REQUEST_ALREADY_PENDING")
        if state.staff_access_denied:
            raise FeedbackAccessDenied("TTL_STAFF_ACCESS_VERIFIED_ACCOUNT_REQUIRED")
        return {"grant_id": "00000000-0000-4000-8000-000000000010", **kwargs, "grant_status": "PENDING"}

    def prepare_staff_access_review_context(_db, **kwargs):
        state.staff_access_calls.append(("prepare_review", dict(kwargs)))
        return None if state.staff_access_denied else state.staff_access_mode

    def list_staff_access_requests(_db, **kwargs):
        state.staff_access_calls.append(("list_requests", dict(kwargs)))
        return list(state.staff_access_queue)

    def decide_staff_access_request(_db, **kwargs):
        state.staff_access_calls.append(("decision", dict(kwargs)))
        if state.staff_access_not_found:
            raise FeedbackNotFound("TTL_STAFF_ACCESS_REQUEST_NOT_FOUND")
        if state.staff_access_conflict:
            raise FeedbackConflict("TTL_STAFF_ACCESS_REQUEST_NO_LONGER_PENDING")
        if state.staff_access_denied:
            raise FeedbackAccessDenied("TTL_STAFF_ACCESS_SELF_APPROVAL_FORBIDDEN")
        return {"grant_id": str(kwargs["grant_id"]), "grant_status": "ACTIVE", "decided_by_user_id": kwargs["reviewer_user_id"]}

    def revoke_staff_access(_db, **kwargs):
        state.staff_access_calls.append(("revoke", dict(kwargs)))
        if state.staff_access_not_found:
            raise FeedbackNotFound("TTL_STAFF_ACCESS_GRANT_NOT_FOUND")
        if state.staff_access_conflict:
            raise FeedbackConflict("TTL_STAFF_ACCESS_GRANT_NOT_ACTIVE")
        if state.staff_access_denied:
            raise FeedbackAccessDenied("TTL_STAFF_ACCESS_SELF_REVOCATION_FORBIDDEN")
        return {"grant_id": str(kwargs["grant_id"]), "grant_status": "REVOKED", "revoked_by_user_id": kwargs["reviewer_user_id"]}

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
        list_customer_feedback=list_customer_feedback,
        get_customer_feedback_overview=get_customer_feedback_overview,
        list_platform_feedback_queue=lambda *_args, **_kwargs: [],
        get_platform_feedback_overview=lambda _db: {"total": 0, "by_status": {}, "unassigned": 0, "priority_open": 0},
        get_platform_feedback_item=lambda _db, **_kwargs: {},
        list_platform_feedback_operations_queue=lambda *_args, **_kwargs: [],
        update_platform_feedback_triage=lambda _db, **_kwargs: {},
        assign_platform_feedback_item=lambda _db, **_kwargs: {},
        add_platform_feedback_internal_note=lambda _db, **_kwargs: {},
        add_platform_feedback_customer_response=lambda _db, **_kwargs: {},
        record_platform_feedback_decision=lambda _db, **_kwargs: {},
        transition_platform_feedback_item=lambda _db, **_kwargs: {},
        require_active_platform_feedback_grant=require_active_platform_feedback_grant,
        request_customer_feedback_withdrawal=request_customer_feedback_withdrawal,
        get_feedback_intelligence_overview=lambda _db, **_kwargs: {
            "period_days": 90, "total_feedback": None, "unresolved_feedback": None,
            "by_status": {}, "by_type": {}, "reported_sentiment": {}, "daily_trend": [],
            "minimum_bucket_size": 3, "small_buckets_suppressed": True,
            "excludes_security_privacy": True,
        },
        get_feedback_intelligence_product_areas=lambda _db, **_kwargs: {
            "period_days": 90, "minimum_bucket_size": 3, "small_areas_suppressed": True,
            "small_sentiment_buckets_suppressed": False, "areas": [],
            "excludes_security_privacy": True,
        },
        get_feedback_recurring_clusters=lambda _db, **_kwargs: {
            "period_days": 90, "minimum_cluster_size": 3, "minimum_bucket_size": 3,
            "candidate_limit": 500, "scanned_items": None, "small_sample_suppressed": True,
            "truncated": False, "clusters": [], "excludes_security_privacy": True,
            "returns_item_text_or_ids": False,
        },
        run_feedback_sentiment_assessments=lambda _db, **_kwargs: {
            "created_count": 0, "skipped_existing_count": 0,
            "model_identifier": "ttl-lexicon-sentiment-v1", "prompt_version": "lexicon-v1",
            "review_state": "PENDING_HUMAN", "reported_sentiment_overwritten": False,
            "assessments": [],
        },
        list_pending_feedback_assessments=lambda _db, **_kwargs: [],
        review_feedback_intelligence_assessment=lambda _db, **_kwargs: {
            "assessment_id": UUID("00000000-0000-4000-8000-000000000005"),
            "feedback_id": UUID("00000000-0000-4000-8000-000000000001"),
            "review_state": "CONFIRMED", "reviewed_by_user_id": 11,
            "reviewed_at": datetime(2026, 12, 24, tzinfo=timezone.utc),
            "reported_sentiment_overwritten": False,
        },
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
                TTL_FEEDBACK_ACCESS_BOOTSTRAP_REVIEWER_USER_ID=None,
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
        "app.services.feedback_centre_v1.notifications": _module(
            "app.services.feedback_centre_v1.notifications",
            PlatformFeedbackNotificationNotFound=PlatformFeedbackNotificationNotFound,
            PlatformFeedbackNotificationConflict=PlatformFeedbackNotificationConflict,
            list_platform_feedback_notifications=list_platform_feedback_notifications,
            update_platform_feedback_notification_state=update_platform_feedback_notification_state,
        ),
        "app.services.feedback_centre_v1.staff_access": _module(
            "app.services.feedback_centre_v1.staff_access",
            get_my_staff_access=get_my_staff_access,
            request_staff_access=request_staff_access,
            prepare_staff_access_review_context=prepare_staff_access_review_context,
            list_staff_access_requests=list_staff_access_requests,
            decide_staff_access_request=decide_staff_access_request,
            revoke_staff_access=revoke_staff_access,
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
    assert response.json() == {"items": [], "limit": 25, "total_count": 0, "next_cursor": None}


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


def test_feedback_intelligence_analytics_requires_analytics_grant_and_suppresses_small_sample(feedback_route_client):
    response = feedback_route_client.client.get("/api/platform/feedback/v1/intelligence/overview")

    assert response.status_code == 200
    assert response.json()["total_feedback"] is None
    assert response.json()["minimum_bucket_size"] == 3
    assert response.json()["small_buckets_suppressed"] is True
    assert response.json()["excludes_security_privacy"] is True
    assert "feedback.analytics.read" in feedback_route_client.state.platform_grant_calls
    assert feedback_route_client.state.rls_context_calls == [(True, False)]
    assert feedback_route_client.state.rls_context_args[-1]["platform_access"] is True
    assert feedback_route_client.state.rls_context_args[-1]["investigate_access"] is False


def test_feedback_intelligence_analytics_fails_before_rls_context_without_grant(feedback_route_client):
    feedback_route_client.state.platform_grant_denied = True
    response = feedback_route_client.client.get("/api/platform/feedback/v1/intelligence/overview")

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "FEEDBACK_PLATFORM_GRANT_REQUIRED"
    assert feedback_route_client.state.rls_context_calls == []


def test_feedback_intelligence_recurring_endpoint_has_three_item_minimum(feedback_route_client):
    response = feedback_route_client.client.get(
        "/api/platform/feedback/v1/intelligence/recurring?min_cluster_size=3"
    )

    assert response.status_code == 200
    assert response.json()["minimum_cluster_size"] == 3
    assert response.json()["returns_item_text_or_ids"] is False
    assert "feedback.investigate" in feedback_route_client.state.platform_grant_calls
    assert "feedback.analytics.read" not in feedback_route_client.state.platform_grant_calls
    assert feedback_route_client.state.rls_context_args[-1]["investigate_access"] is True


def test_feedback_intelligence_assessment_endpoints_require_investigate_grant(feedback_route_client):
    response = feedback_route_client.client.post(
        "/api/platform/feedback/v1/intelligence/assessments/run",
        json={"period_days": 90, "limit": 25},
    )

    assert response.status_code == 200
    assert response.json()["review_state"] == "PENDING_HUMAN"
    assert response.json()["reported_sentiment_overwritten"] is False
    assert "feedback.investigate" in feedback_route_client.state.platform_grant_calls
    assert feedback_route_client.state.rls_context_calls == [(True, False)]
    assert feedback_route_client.state.rls_context_args[-1]["platform_access"] is True
    assert feedback_route_client.state.rls_context_args[-1]["investigate_access"] is True


def test_feedback_intelligence_pending_review_is_separate_from_analytics_permission(feedback_route_client):
    feedback_route_client.state.platform_grant_denied = True
    response = feedback_route_client.client.get(
        "/api/platform/feedback/v1/intelligence/assessments/pending"
    )

    assert response.status_code == 403
    assert feedback_route_client.state.rls_context_calls == []



def test_feedback_intelligence_review_requires_investigator_and_record_manage_context(feedback_route_client):
    response = feedback_route_client.client.post(
        "/api/platform/feedback/v1/intelligence/assessments/00000000-0000-4000-8000-000000000005/review",
        json={"review_state": "CONFIRMED"},
    )

    assert response.status_code == 200
    assert response.json()["review_state"] == "CONFIRMED"
    assert response.json()["reported_sentiment_overwritten"] is False
    assert "feedback.investigate" in feedback_route_client.state.platform_grant_calls
    assert "feedback.manage" in feedback_route_client.state.platform_grant_calls
    assert feedback_route_client.state.rls_context_args[-1]["platform_access"] is True
    assert feedback_route_client.state.rls_context_args[-1]["investigate_access"] is True
    assert feedback_route_client.state.rls_context_args[-1]["record_manage"] is True


def test_feedback_intelligence_analytics_cannot_use_investigator_only_route(feedback_route_client):
    response = feedback_route_client.client.get(
        "/api/platform/feedback/v1/intelligence/recurring?min_cluster_size=2"
    )
    assert response.status_code == 422
    assert feedback_route_client.state.platform_grant_calls == []


def test_feedback_intelligence_review_fails_without_separate_manage_grant(feedback_route_client):
    feedback_route_client.state.platform_grant_denied_capabilities.add("feedback.manage")
    response = feedback_route_client.client.post(
        "/api/platform/feedback/v1/intelligence/assessments/00000000-0000-4000-8000-000000000005/review",
        json={"review_state": "CONFIRMED"},
    )

    assert response.status_code == 403
    assert "feedback.investigate" in feedback_route_client.state.platform_grant_calls
    assert "feedback.manage" in feedback_route_client.state.platform_grant_calls
    assert feedback_route_client.state.rls_context_calls == []


def test_customer_feedback_overview_is_scoped_to_authenticated_workspace_submitter(feedback_route_client):
    response = feedback_route_client.client.get("/api/workspaces/7/feedback/v1/overview")

    assert response.status_code == 200
    assert response.json() == {
        "total_submissions": 4,
        "received": 1,
        "under_review": 1,
        "action_tracking": 1,
        "awaiting_customer": 1,
        "resolved": 1,
        "closed": 0,
        "status_counts": {
            "RECEIVED": 1,
            "UNDER_REVIEW": 1,
            "INVESTIGATION": 1,
            "AWAITING_SUBMITTER": 1,
        },
    }
    assert feedback_route_client.state.overview_calls == [{"workspace_id": 7, "user_id": 11}]


def test_customer_feedback_list_route_forwards_validated_register_filters(feedback_route_client):
    response = feedback_route_client.client.get(
        "/api/workspaces/7/feedback/v1/items"
        "?limit=20&status=UNDER_REVIEW&feedback_type_code=bug_report"
        "&product_area_code=dashboard&search=nav%20bar&sort_by=updated_at"
    )

    assert response.status_code == 200
    assert feedback_route_client.state.list_calls[-1] == {
        "workspace_id": 7,
        "user_id": 11,
        "limit": 20,
        "cursor": None,
        "include_shared": False,
        "status": "UNDER_REVIEW",
        "feedback_type_code": "bug_report",
        "product_area_code": "dashboard",
        "search": "nav bar",
        "sort_by": "updated_at",
    }


def test_customer_feedback_list_route_preserves_shared_read_gate_with_filters(feedback_route_client):
    response = feedback_route_client.client.get(
        "/api/workspaces/7/feedback/v1/items?include_shared=true&status=RECEIVED&sort_by=created_at"
    )
    assert response.status_code == 403
    assert feedback_route_client.state.list_calls == []
    assert feedback_route_client.state.rls_context_calls == []



def test_ttl_staff_access_self_service_reads_only_authenticated_identity_and_creates_pending_request(feedback_route_client):
    response = feedback_route_client.client.get("/api/platform/feedback/v1/access/me")
    assert response.status_code == 200
    assert response.json() == {"capabilities": [], "grants": []}
    assert feedback_route_client.state.staff_access_calls[-1] == ("me", {"user_id": 11})

    response = feedback_route_client.client.post(
        "/api/platform/feedback/v1/access/requests",
        json={"capability_code": "feedback.triage", "reason": "I will triage new feedback submissions."},
    )
    assert response.status_code == 201
    assert response.json()["grant_status"] == "PENDING"
    assert feedback_route_client.state.staff_access_calls[-1] == (
        "request",
        {"user_id": 11, "capability_code": "feedback.triage", "reason": "I will triage new feedback submissions."},
    )


def test_ttl_staff_access_request_conflicts_and_unverified_identity_fail_closed(feedback_route_client):
    feedback_route_client.state.staff_access_conflict = True
    response = feedback_route_client.client.post(
        "/api/platform/feedback/v1/access/requests",
        json={"capability_code": "feedback.triage", "reason": "I will triage new feedback submissions."},
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "TTL_STAFF_ACCESS_REQUEST_ALREADY_PENDING"

    feedback_route_client.state.staff_access_denied = True
    response = feedback_route_client.client.get("/api/platform/feedback/v1/access/me")
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "TTL_STAFF_ACCESS_VERIFIED_ACCOUNT_REQUIRED"


def test_ttl_staff_access_review_route_exposes_server_selected_manager_or_bootstrap_mode(feedback_route_client):
    feedback_route_client.state.staff_access_mode = "BOOTSTRAP"
    feedback_route_client.state.staff_access_queue = [{"grant_id": "g1", "capability_code": "feedback.access.manage", "grant_status": "PENDING"}]
    response = feedback_route_client.client.get("/api/platform/feedback/v1/access/requests")
    assert response.status_code == 200
    assert response.json()["review_mode"] == "BOOTSTRAP"
    assert response.json()["requests"][0]["capability_code"] == "feedback.access.manage"
    assert feedback_route_client.state.staff_access_calls[-1][0] == "list_requests"
    assert feedback_route_client.state.staff_access_calls[-1][1]["review_mode"] == "BOOTSTRAP"

    feedback_route_client.state.staff_access_denied = True
    response = feedback_route_client.client.get("/api/platform/feedback/v1/access/requests")
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "TTL_STAFF_ACCESS_REVIEW_REQUIRED"


def test_ttl_staff_access_decision_and_revoke_routes_are_separately_scoped(feedback_route_client):
    grant_id = "00000000-0000-4000-8000-000000000010"
    response = feedback_route_client.client.post(
        f"/api/platform/feedback/v1/access/requests/{grant_id}/decision",
        json={"decision": "APPROVE", "decision_reason": "Approved for current triage duties.", "expires_in_days": 30},
    )
    assert response.status_code == 200
    assert response.json()["grant_status"] == "ACTIVE"
    assert feedback_route_client.state.staff_access_calls[-1][0] == "decision"

    feedback_route_client.state.staff_access_mode = "BOOTSTRAP"
    response = feedback_route_client.client.post(
        f"/api/platform/feedback/v1/access/grants/{grant_id}/revoke",
        json={"revocation_reason": "Removing access after role change."},
    )
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "TTL_STAFF_ACCESS_MANAGER_REQUIRED_FOR_REVOCATION"

    feedback_route_client.state.staff_access_mode = "MANAGER"
    response = feedback_route_client.client.post(
        f"/api/platform/feedback/v1/access/grants/{grant_id}/revoke",
        json={"revocation_reason": "Removing access after role change."},
    )
    assert response.status_code == 200
    assert response.json()["grant_status"] == "REVOKED"
    assert feedback_route_client.state.staff_access_calls[-1][0] == "revoke"


def test_ttl_staff_access_onboarding_remains_available_when_feedback_centre_is_disabled(feedback_route_client):
    feedback_route_client.settings.TTL_FEEDBACK_CENTRE_V1_ENABLED = False
    access_response = feedback_route_client.client.get("/api/platform/feedback/v1/access/me")
    assert access_response.status_code == 200
    assert access_response.json() == {"capabilities": [], "grants": []}
    operations_response = feedback_route_client.client.get("/api/platform/feedback/v1/overview")
    assert operations_response.status_code == 404
    assert operations_response.json()["detail"]["code"] == "FEEDBACK_CENTRE_UNAVAILABLE"


def test_platform_feedback_notifications_require_triage_grant_and_enable_platform_rls(feedback_route_client):
    response = feedback_route_client.client.get("/api/platform/feedback/v1/notifications")

    assert response.status_code == 200
    body = response.json()
    assert body["unread_count"] == 1
    assert body["items"][0]["source_event_type"] == "FEEDBACK_SUBMITTED"
    assert "source_entity_id" not in body["items"][0]
    assert feedback_route_client.state.platform_grant_calls[-1] == "feedback.triage"
    assert feedback_route_client.state.rls_context_calls == [(True, False)]
    assert feedback_route_client.state.rls_context_args[-1]["platform_access"] is True
    assert feedback_route_client.state.notification_list_calls == [{"recipient_user_id": 11, "limit": 8}]


def test_platform_feedback_notifications_fail_closed_without_active_triage_grant(feedback_route_client):
    feedback_route_client.state.platform_grant_denied = True

    response = feedback_route_client.client.get("/api/platform/feedback/v1/notifications")

    assert response.status_code == 403
    assert feedback_route_client.state.rls_context_calls == []
    assert feedback_route_client.state.notification_list_calls == []


def test_platform_feedback_notification_state_update_is_recipient_scoped_and_audits_utc_version(feedback_route_client):
    notification_id = "00000000-0000-4000-8000-000000000020"
    response = feedback_route_client.client.patch(
        f"/api/platform/feedback/v1/notifications/{notification_id}",
        json={
            "expected_updated_at": "2026-12-28T00:00:00Z",
            "recipient_state": "READ",
        },
    )

    assert response.status_code == 200
    assert response.json()["recipient_state"] == "READ"
    assert feedback_route_client.state.platform_grant_calls[-1] == "feedback.triage"
    assert feedback_route_client.state.rls_context_args[-1]["platform_access"] is True
    call = feedback_route_client.state.notification_update_calls[-1]
    assert call["recipient_user_id"] == 11
    assert call["notification_id"] == UUID(notification_id)
    assert call["expected_updated_at"] == datetime(2026, 12, 28, tzinfo=timezone.utc)
    assert call["recipient_state"] == "READ"


def test_platform_feedback_notification_rejects_naive_concurrency_timestamp(feedback_route_client):
    response = feedback_route_client.client.patch(
        "/api/platform/feedback/v1/notifications/00000000-0000-4000-8000-000000000020",
        json={
            "expected_updated_at": "2026-12-28T00:00:00",
            "recipient_state": "READ",
        },
    )

    assert response.status_code == 422
    assert feedback_route_client.state.notification_update_calls == []
