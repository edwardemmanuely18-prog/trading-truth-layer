from __future__ import annotations

import ast
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from app.models.notifications_delivery_v2 import NotificationInboxItemV2
from app.models.notifications_v2 import NotificationEventReceiptV2
from app.services.notifications_v2.inbox.service import (
    NotificationNotFound,
    decode_inbox_cursor,
    encode_inbox_cursor,
    get_recipient_inbox_item,
    get_recipient_preferences,
    get_workspace_notification_policy,
    list_recipient_notification_updates,
)


class _Query:
    def __init__(self, result):
        self.result = result
        self.filters = []
        self.orders = []
        self.limit_value = None
        self.joins = []
    def filter(self, *values): self.filters.extend(values); return self
    def order_by(self, *values): self.orders.extend(values); return self
    def limit(self, value): self.limit_value = value; return self
    def join(self, *values): self.joins.append(values); return self
    def first(self): return self.result
    def one_or_none(self): return self.result
    def all(self): return self.result
    def scalar(self): return self.result


class _DB:
    def __init__(self, results): self.results = list(results); self.queries = []
    def query(self, *entities):
        result = self.results.pop(0)
        query = _Query(result)
        self.queries.append((entities, query))
        return query

    def execute(self, *_args, **_kwargs):
        class ScalarResult:
            @staticmethod
            def scalar():
                # Unit tests default to the fail-closed platform email policy.
                return False
        return ScalarResult()


def _inbox_item(workspace_id=17, recipient_user_id=29):
    now = datetime(2026, 11, 28, 17, 0, tzinfo=timezone.utc)
    return NotificationInboxItemV2(
        notification_id=uuid4(), workspace_id=workspace_id, receipt_id=uuid4(),
        recipient_user_id=recipient_user_id, template_key="workspace_notice_v1",
        title_text="Review requested", summary_text="A review needs attention.",
        in_app_visible=True, recipient_state="UNREAD", created_at=now,
        updated_at=now, read_at=None, archived_at=None,
    )


def test_missing_cursor_bootstraps_at_latest_recipient_visible_position():
    latest = _inbox_item()
    db = _DB([2, latest])
    result = list_recipient_notification_updates(
        db, workspace_id=17, recipient_user_id=29, cursor=None,
    )
    assert result["events"] == []
    assert result["unread_count"] == 2
    assert decode_inbox_cursor(result["cursor"]) == (latest.created_at, latest.notification_id)
    assert db.queries[1][1].limit_value is None


def test_missing_cursor_with_empty_inbox_returns_server_generated_watermark():
    db = _DB([0, None, datetime(2026, 11, 28, 17, 0, tzinfo=timezone.utc)])
    result = list_recipient_notification_updates(
        db, workspace_id=17, recipient_user_id=29, cursor=None,
    )
    decoded = decode_inbox_cursor(result["cursor"])
    assert result["events"] == []
    assert decoded is not None and decoded[1] == UUID(int=0)


def test_updates_are_ascending_and_contain_only_recipient_notification_id_and_timestamp():
    row = _inbox_item()
    cursor = encode_inbox_cursor(
        created_at=datetime(2026, 11, 28, 16, 59, tzinfo=timezone.utc),
        notification_id=UUID(int=0),
    )
    db = _DB([1, [row]])
    result = list_recipient_notification_updates(
        db, workspace_id=17, recipient_user_id=29, cursor=cursor, limit=10,
    )
    assert result["events"] == [{"notification_id": str(row.notification_id), "created_at": row.created_at}]
    assert result["unread_count"] == 1
    assert result["has_more"] is False
    assert decode_inbox_cursor(result["cursor"]) == (row.created_at, row.notification_id)
    assert db.queries[1][1].limit_value == 11
    assert len(db.queries[1][1].orders) == 2


def test_updates_reject_invalid_cursor_and_unbounded_page_size():
    db = _DB([])
    with pytest.raises(ValueError):
        list_recipient_notification_updates(db, workspace_id=17, recipient_user_id=29, cursor="invalid")
    with pytest.raises(ValueError):
        list_recipient_notification_updates(db, workspace_id=17, recipient_user_id=29, limit=101)


def test_detail_endpoint_service_returns_only_recipient_scoped_safe_projection():
    item = _inbox_item()
    receipt = NotificationEventReceiptV2(
        receipt_id=item.receipt_id, workspace_id=item.workspace_id,
        source_domain="claim_operations", source_event_id="evt-1",
        schema_version=1, source_event_type="CLAIM_VERIFIED",
        source_entity_type="claim", source_entity_id="private-id",
        occurred_at=item.created_at, severity="HIGH",
        visibility_class="WORKSPACE_INTERNAL", safe_context_json={"private": "no"},
        payload_sha256="a" * 64,
    )
    db = _DB([(item, receipt)])
    result = get_recipient_inbox_item(
        db, workspace_id=17, recipient_user_id=29,
        notification_id=item.notification_id,
    )
    assert result["notification_id"] == str(item.notification_id)
    assert result["source_domain"] == "claim_operations"
    assert "source_entity_id" not in result
    assert "safe_context_json" not in result
    # Scope, workspace, recipient, notification ID, and in-app visibility are all enforced.
    assert len(db.queries[0][1].filters) == 5
    assert len(db.queries[0][1].joins) == 1
    assert len(db.queries[0][1].joins[0]) == 2


def test_missing_recipient_detail_is_not_found():
    db = _DB([None])
    with pytest.raises(NotificationNotFound):
        get_recipient_inbox_item(
            db, workspace_id=17, recipient_user_id=29,
            notification_id=uuid4(),
        )


def test_transport_routes_use_existing_workspace_authorization_and_are_registered():
    backend_root = Path(__file__).resolve().parents[2]
    route_path = backend_root / "app/api/routes/notifications_v2.py"
    tree = ast.parse(route_path.read_text(encoding="utf-8"))
    functions = {
        node.name: node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    expected = {
        "read_notification_inbox_item": "require_v2_workspace_access",
        "read_notification_updates": "require_v2_workspace_access",
        "stream_notifications": "require_v2_workspace_access",
    }
    for name, dependency in expected.items():
        node = functions[name]
        defaults = [*node.args.defaults, *[value for value in node.args.kw_defaults if value is not None]]
        assert any(dependency in ast.unparse(value) for value in defaults), name
    stream_source = ast.unparse(functions["stream_notifications"])
    # The ContextVar scope must NOT live in the async route/generator because
    # its token may be reset in a different execution context after a yield.
    # The route delegates each poll to the synchronous verified-scope helper.
    assert "_fetch_notifications_updates_in_verified_scope" in stream_source
    assert "fetch_updates" in stream_source
    assert "notification_id" in stream_source and "created_at" in stream_source

    helper = functions["_fetch_notifications_updates_in_verified_scope"]
    assert isinstance(helper, ast.FunctionDef)
    helper_source = ast.unparse(helper)
    assert "verified_workspace_rls_scope" in helper_source
    assert "SessionLocal" in helper_source
    assert not any(
        isinstance(node, (ast.Await, ast.Yield, ast.YieldFrom))
        for node in ast.walk(helper)
    )

    inventory_path = backend_root / "app/services/authorization_v2/route_policy_inventory.json"
    inventory = __import__("json").loads(inventory_path.read_text(encoding="utf-8"))
    ids = {row["route_id"] for row in inventory["routes"]}
    assert "GET|/api/workspaces/{workspace_id}/notifications/v2/inbox/{notification_id}|app.api.routes.notifications_v2.read_notification_inbox_item" in ids
    assert "GET|/api/workspaces/{workspace_id}/notifications/v2/updates|app.api.routes.notifications_v2.read_notification_updates" in ids
    assert "GET|/api/workspaces/{workspace_id}/notifications/v2/stream|app.api.routes.notifications_v2.stream_notifications" in ids



def _assert_utc_datetime(value):
    assert isinstance(value, datetime)
    assert value.tzinfo is not None
    assert value.utcoffset() == timedelta(0)
    assert value.tzname() in {"UTC", "+00:00"}


@pytest.mark.parametrize(
    ("source_domain", "source_event_type"),
    [
        ("feedback_centre", "FEEDBACK_CUSTOMER_RESPONSE_SENT"),
        ("provider_connections", "PROVIDER_CONNECTION_SYNC_COMPLETED"),
        ("provider_connections", "PROVIDER_CONNECTION_SYNC_FAILED"),
        ("provider_connections", "PROVIDER_CONNECTION_SYNC_COMPLETED_WITH_WARNINGS"),
    ],
)
def test_all_notification_detail_timestamps_are_normalized_to_utc(source_domain, source_event_type):
    item = _inbox_item()
    item.created_at = datetime(2026, 12, 28, 17, 0)
    item.updated_at = datetime(2026, 12, 28, 19, 0, tzinfo=timezone(timedelta(hours=2)))
    item.read_at = datetime(2026, 12, 28, 21, 0, tzinfo=timezone(timedelta(hours=2)))
    item.archived_at = None
    receipt = NotificationEventReceiptV2(
        receipt_id=item.receipt_id,
        workspace_id=item.workspace_id,
        source_domain=source_domain,
        source_event_id="utc-regression-event",
        schema_version=1,
        source_event_type=source_event_type,
        source_entity_type="provider_connection" if source_domain == "provider_connections" else "feedback_item",
        source_entity_id="not-returned",
        occurred_at=datetime(2026, 12, 28, 20, 0, tzinfo=timezone(timedelta(hours=2))),
        severity="INFO",
        visibility_class="WORKSPACE_INTERNAL",
        safe_context_json={},
        payload_sha256="b" * 64,
    )
    result = get_recipient_inbox_item(
        _DB([(item, receipt)]),
        workspace_id=17,
        recipient_user_id=29,
        notification_id=item.notification_id,
    )
    for field in ("occurred_at", "created_at", "updated_at", "read_at"):
        _assert_utc_datetime(result[field])
    assert result["occurred_at"].hour == 18
    assert result["updated_at"].hour == 17


def test_realtime_update_timestamps_are_timezone_aware_utc_for_sync_notifications():
    item = _inbox_item()
    item.created_at = datetime(2026, 12, 28, 17, 0)
    cursor = encode_inbox_cursor(
        created_at=datetime(2026, 12, 28, 16, 59, tzinfo=timezone.utc),
        notification_id=UUID(int=0),
    )
    result = list_recipient_notification_updates(
        _DB([1, [item]]),
        workspace_id=17,
        recipient_user_id=29,
        cursor=cursor,
        limit=10,
    )
    assert len(result["events"]) == 1
    _assert_utc_datetime(result["events"][0]["created_at"])


def test_notification_preference_and_workspace_policy_timestamps_are_normalized_to_utc():
    legacy_naive_utc = datetime(2026, 12, 28, 17, 30)
    preference = type(
        "Preference",
        (),
        {
            "in_app_enabled": True,
            "email_enabled": False,
            "preference_version": 2,
            "updated_at": legacy_naive_utc,
        },
    )()
    policy = type(
        "Policy",
        (),
        {
            "notifications_enabled": True,
            "in_app_enabled": True,
            "email_enabled": False,
            "policy_version": 3,
            "updated_at": legacy_naive_utc,
        },
    )()
    preference_result = get_recipient_preferences(
        _DB([preference]), workspace_id=17, user_id=29
    )
    policy_result = get_workspace_notification_policy(_DB([policy]), workspace_id=17)
    _assert_utc_datetime(preference_result["updated_at"])
    _assert_utc_datetime(policy_result["updated_at"])
