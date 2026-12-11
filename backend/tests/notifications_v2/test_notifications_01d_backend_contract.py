from __future__ import annotations

import ast
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from app.models.notifications_delivery_v2 import NotificationInboxItemV2
from app.models.notifications_v2 import NotificationEventReceiptV2, WorkspaceNotificationPolicyV2
from app.schemas.notifications_v2 import (
    NotificationInboxStateUpdate,
    NotificationPreferenceUpdate,
    WorkspaceNotificationPolicyUpdate,
)
from app.services.notifications_v2.inbox.service import (
    NotificationConflict,
    decode_inbox_cursor,
    encode_inbox_cursor,
    get_recipient_preferences,
    get_workspace_notification_policy,
    list_recipient_inbox,
    update_recipient_inbox_state,
    update_recipient_preferences,
    update_workspace_notification_policy,
)


class _Query:
    def __init__(self, result=None):
        self.result = result
        self.filters = []
        self.joins = []
        self.ordering = []
        self.limit_value = None

    def join(self, *args, **kwargs):
        self.joins.append((args, kwargs))
        return self

    def filter(self, *args):
        self.filters.extend(args)
        return self

    def order_by(self, *args):
        self.ordering.extend(args)
        return self

    def limit(self, value):
        self.limit_value = value
        return self

    def with_for_update(self):
        return self

    def all(self):
        return self.result or []

    def scalar(self):
        return self.result

    def one_or_none(self):
        return self.result


class _DB:
    def __init__(self, query_results):
        self.query_results = list(query_results)
        self.queries = []
        self.added = []
        self.commits = 0
        self.rollbacks = 0
        self.flushes = 0

    def query(self, *entities):
        result = self.query_results.pop(0)
        query = _Query(result)
        self.queries.append((entities, query))
        return query

    def add(self, item):
        self.added.append(item)

    def flush(self):
        self.flushes += 1

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def refresh(self, _item):
        return None


def test_cursor_round_trip_is_stable_and_bound_to_position_only():
    created = datetime(2026, 11, 23, 12, 34, 56, 123456, tzinfo=timezone.utc)
    identifier = uuid4()
    token = encode_inbox_cursor(created_at=created, notification_id=identifier)
    decoded = decode_inbox_cursor(token)
    assert decoded == (created, identifier)
    assert len(token) <= 512


@pytest.mark.parametrize("token", ["not a cursor", "@@@", "e30", "eyJjcmVhdGVkX2F0IjoiMjAyNi0wMS0wMVQwMDowMDowMCIsIm5vdGlmaWNhdGlvbl9pZCI6Im5vdC11dWlkIn0"])
def test_cursor_rejects_invalid_values(token):
    with pytest.raises(ValueError):
        decode_inbox_cursor(token)


def test_inbox_state_payload_requires_timezone_and_rejects_mass_assignment():
    with pytest.raises(ValidationError):
        NotificationInboxStateUpdate(
            expected_updated_at="2026-11-23T10:00:00",
            recipient_state="READ",
        )
    with pytest.raises(ValidationError):
        NotificationInboxStateUpdate(
            expected_updated_at="2026-11-23T10:00:00Z",
            recipient_state="READ",
            workspace_id=999,
        )
    assert NotificationInboxStateUpdate(
        expected_updated_at="2026-11-23T10:00:00Z",
        recipient_state="ARCHIVED",
    ).recipient_state == "ARCHIVED"


def test_preference_payload_requires_only_explicit_boolean_fields():
    assert NotificationPreferenceUpdate(expected_version=0, email_enabled=True).email_enabled is True
    with pytest.raises(ValidationError):
        NotificationPreferenceUpdate(expected_version=0)
    with pytest.raises(ValidationError):
        NotificationPreferenceUpdate(expected_version=0, email_enabled=None)
    with pytest.raises(ValidationError):
        NotificationPreferenceUpdate(expected_version=0, email_enabled=True, is_admin=True)


def test_workspace_policy_update_requires_change_reason_and_explicit_field():
    valid = WorkspaceNotificationPolicyUpdate(
        expected_version=0,
        change_reason="Align channel policy with workspace requirements",
        email_enabled=True,
    )
    assert valid.email_enabled is True
    with pytest.raises(ValidationError):
        WorkspaceNotificationPolicyUpdate(
            expected_version=0,
            change_reason="short",
        )
    with pytest.raises(ValidationError):
        WorkspaceNotificationPolicyUpdate(
            expected_version=0,
            change_reason="A valid reason is present",
            email_enabled=None,
        )


def test_list_inbox_is_workspace_and_recipient_scoped_and_uses_cursor_ordering():
    notification = NotificationInboxItemV2(
        notification_id=uuid4(),
        workspace_id=17,
        receipt_id=uuid4(),
        recipient_user_id=29,
        template_key="workspace_notice_v1",
        title_text="Review requested",
        summary_text="A workspace review needs attention.",
        in_app_visible=True,
        recipient_state="UNREAD",
        created_at=datetime(2026, 11, 23, 11, 0, tzinfo=timezone.utc),
        read_at=None,
        archived_at=None,
        updated_at=datetime(2026, 11, 23, 11, 0, tzinfo=timezone.utc),
    )
    receipt = NotificationEventReceiptV2(
        receipt_id=notification.receipt_id,
        workspace_id=17,
        source_domain="trust_intelligence",
        source_event_id="evt-1",
        schema_version=1,
        source_event_type="TRUST_SCORE.UPDATED",
        source_entity_type="trust_score",
        source_entity_id="private-source-object-identifier",
        occurred_at=datetime(2026, 11, 23, 10, 55, tzinfo=timezone.utc),
        severity="HIGH",
        visibility_class="WORKSPACE_INTERNAL",
        safe_context_json={"private": "do not return"},
        payload_sha256="a" * 64,
    )
    db = _DB([[(notification, receipt)], 3])
    result = list_recipient_inbox(
        db,
        workspace_id=17,
        recipient_user_id=29,
        state="UNREAD",
        source_domain="trust_intelligence",
        severity="HIGH",
        limit=10,
    )
    assert result["workspace_id"] == 17
    assert result["unread_count"] == 3
    assert result["items"][0]["source_domain"] == "trust_intelligence"
    assert result["items"][0]["updated_at"] == notification.updated_at
    assert "source_entity_id" not in result["items"][0]
    assert "safe_context_json" not in result["items"][0]
    assert "receipt_id" not in result["items"][0]
    assert db.queries[0][1].limit_value == 11
    assert len(db.queries[0][1].joins) == 1
    assert len(db.queries[0][1].filters) >= 4


def test_get_personal_preferences_returns_contract_defaults_without_creating_row():
    db = _DB([None])
    result = get_recipient_preferences(db, workspace_id=17, user_id=29)
    assert result == {
        "workspace_id": 17,
        "user_id": 29,
        "in_app_enabled": True,
        "email_enabled": False,
        "preference_version": 0,
        "updated_at": None,
    }
    assert db.commits == 0
    assert db.added == []


def test_get_workspace_policy_returns_disabled_email_default_without_row():
    db = _DB([None])
    result = get_workspace_notification_policy(db, workspace_id=17)
    assert result["notifications_enabled"] is True
    assert result["in_app_enabled"] is True
    assert result["email_enabled"] is False
    assert result["policy_version"] == 0
    assert db.commits == 0


def test_update_inbox_state_changes_only_recipient_copy_and_checks_version():
    now = datetime.now(timezone.utc)
    item = NotificationInboxItemV2(
        notification_id=uuid4(), workspace_id=17, receipt_id=uuid4(),
        recipient_user_id=29, template_key="workspace_notice_v1",
        title_text="Alert", summary_text="Summary", in_app_visible=True,
        recipient_state="UNREAD", created_at=now, updated_at=now,
        read_at=None, archived_at=None,
    )
    db = _DB([item])
    result = update_recipient_inbox_state(
        db, workspace_id=17, recipient_user_id=29,
        notification_id=item.notification_id,
        expected_updated_at=now, recipient_state="READ",
    )
    assert result["recipient_state"] == "READ"
    assert item.read_at is not None
    assert item.archived_at is None
    assert db.commits == 1


def test_update_workspace_policy_writes_sanitized_settings_audit_atomically():
    now = datetime.now(timezone.utc)
    policy = WorkspaceNotificationPolicyV2(
        workspace_id=17, notifications_enabled=True, in_app_enabled=True,
        email_enabled=False, policy_version=4, updated_at=now,
    )
    db = _DB([policy])
    result = update_workspace_notification_policy(
        db,
        workspace_id=17,
        actor_user_id=29,
        expected_version=4,
        updates={"email_enabled": True},
        change_reason="Enable email for approved workspace notices",
    )
    assert result["email_enabled"] is True
    assert result["policy_version"] == 5
    assert db.commits == 1
    audit_events = [x for x in db.added if getattr(x, "event_type", None) == "workspace.settings.notifications.updated"]
    assert len(audit_events) == 1
    assert audit_events[0].workspace_id == "17"
    assert audit_events[0].actor_id == "29"
    assert "email_enabled" in audit_events[0].metadata_json


def test_stale_workspace_policy_version_is_conflict_without_commit():
    policy = WorkspaceNotificationPolicyV2(
        workspace_id=17, notifications_enabled=True, in_app_enabled=True,
        email_enabled=False, policy_version=5,
    )
    db = _DB([policy])
    with pytest.raises(NotificationConflict):
        update_workspace_notification_policy(
            db, workspace_id=17, actor_user_id=29, expected_version=4,
            updates={"email_enabled": True},
            change_reason="Enable email for workspace notices",
        )
    assert db.commits == 0
    assert db.rollbacks == 1



def test_personal_preference_noop_does_not_create_row_or_bump_version():
    db = _DB([None])
    result = update_recipient_preferences(
        db, workspace_id=17, user_id=29, expected_version=0,
        updates={"in_app_enabled": True},
    )
    assert result["preference_version"] == 0
    assert result["updated_at"] is None
    assert db.added == []
    assert db.commits == 0


def test_personal_preference_update_uses_optimistic_version():
    now = datetime.now(timezone.utc)
    # The model default values are overridden here to verify only the requested field changes.
    from app.models.notifications_v2 import UserNotificationPreferenceV2
    preference = UserNotificationPreferenceV2(
        workspace_id=17, user_id=29, in_app_enabled=True,
        email_enabled=False, preference_version=2, updated_at=now,
    )
    db = _DB([preference])
    result = update_recipient_preferences(
        db, workspace_id=17, user_id=29, expected_version=2,
        updates={"email_enabled": True},
    )
    assert result["email_enabled"] is True
    assert result["in_app_enabled"] is True
    assert result["preference_version"] == 3
    assert db.commits == 1


def test_workspace_policy_noop_does_not_create_row_or_audit_event():
    db = _DB([None])
    result = update_workspace_notification_policy(
        db, workspace_id=17, actor_user_id=29, expected_version=0,
        updates={"notifications_enabled": True},
        change_reason="Confirm current workspace notification policy",
    )
    assert result["policy_version"] == 0
    assert result["updated_at"] is None
    assert db.added == []
    assert db.commits == 0


def test_route_handlers_apply_the_contract_authorization_dependencies():
    backend_root = Path(__file__).resolve().parents[2]
    route_path = backend_root / "app/api/routes/notifications_v2.py"
    tree = ast.parse(route_path.read_text(encoding="utf-8"), filename=str(route_path))
    functions = {
        node.name: node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    expected = {
        "read_notifications_inbox": "require_v2_workspace_access",
        "patch_notifications_inbox_item": "require_v2_workspace_access",
        "read_notifications_preferences": "require_v2_workspace_access",
        "patch_notifications_preferences": "require_v2_workspace_access",
        "read_workspace_notifications_policy": "require_v2_capability_and_optional_mapped_entitlement",
        "patch_workspace_notifications_policy": "require_v2_capability_and_optional_mapped_entitlement",
    }
    for name, dependency in expected.items():
        node = functions[name]
        defaults = [*node.args.defaults, *[value for value in node.args.kw_defaults if value is not None]]
        rendered = " ".join(ast.unparse(value) for value in defaults)
        assert f"Depends({dependency}" in rendered, (name, rendered)
    read_settings = ast.unparse(functions["read_workspace_notifications_policy"])
    write_settings = ast.unparse(functions["patch_workspace_notifications_policy"])
    assert "WORKSPACE_ADMIN_READ" in read_settings
    assert "WORKSPACE_SETTINGS_MANAGE" in write_settings
    for rendered in (read_settings, write_settings):
        assert "feature.administration.page.settings.access" in rendered
        assert "subdomain" in rendered
        assert "administration:settings" in rendered
    personal_handlers = " ".join(ast.unparse(functions[name]) for name in (
        "read_notifications_inbox", "patch_notifications_inbox_item",
        "read_notifications_preferences", "patch_notifications_preferences",
    ))
    assert "recipient_user_id=access.user_id" in personal_handlers
    assert "user_id=access.user_id" in personal_handlers


def test_route_inventory_and_main_register_all_six_notifications_routes():
    backend_root = Path(__file__).resolve().parents[2]
    inventory_path = backend_root / "app/services/authorization_v2/route_policy_inventory.json"
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    expected = {
        "GET|/api/workspaces/{workspace_id}/notifications/v2/inbox|app.api.routes.notifications_v2.read_notifications_inbox",
        "PATCH|/api/workspaces/{workspace_id}/notifications/v2/inbox/{notification_id}|app.api.routes.notifications_v2.patch_notifications_inbox_item",
        "GET|/api/workspaces/{workspace_id}/notifications/v2/preferences|app.api.routes.notifications_v2.read_notifications_preferences",
        "PATCH|/api/workspaces/{workspace_id}/notifications/v2/preferences|app.api.routes.notifications_v2.patch_notifications_preferences",
        "GET|/api/workspaces/{workspace_id}/settings/v2/notifications|app.api.routes.notifications_v2.read_workspace_notifications_policy",
        "PATCH|/api/workspaces/{workspace_id}/settings/v2/notifications|app.api.routes.notifications_v2.patch_workspace_notifications_policy",
    }
    route_ids = {item["route_id"] for item in inventory["routes"]}
    assert expected.issubset(route_ids)
    rows = {item["route_id"]: item for item in inventory["routes"]}
    for route_id in (
        "GET|/api/workspaces/{workspace_id}/notifications/v2/inbox|app.api.routes.notifications_v2.read_notifications_inbox",
        "PATCH|/api/workspaces/{workspace_id}/notifications/v2/inbox/{notification_id}|app.api.routes.notifications_v2.patch_notifications_inbox_item",
        "GET|/api/workspaces/{workspace_id}/notifications/v2/preferences|app.api.routes.notifications_v2.read_notifications_preferences",
        "PATCH|/api/workspaces/{workspace_id}/notifications/v2/preferences|app.api.routes.notifications_v2.patch_notifications_preferences",
    ):
        row = rows[route_id]
        assert row["dependencies"] == ["get_db", "require_v2_workspace_access"]
        assert row["resolved_dependency_names"] == ["require_v2_workspace_access"]
        assert row["coverage_status"] == "existing_v2_dependency_review"
        assert row["commercial_gate_status"] == "not_applicable_personal_member_feature"
        assert row["dependency_scope"] == "workspace"
        assert row["policy_id"] is None
    settings_get = rows["GET|/api/workspaces/{workspace_id}/settings/v2/notifications|app.api.routes.notifications_v2.read_workspace_notifications_policy"]
    settings_patch = rows["PATCH|/api/workspaces/{workspace_id}/settings/v2/notifications|app.api.routes.notifications_v2.patch_workspace_notifications_policy"]
    for row, dependency_name, level in (
        (settings_get, "require_v2_capability_workspace_admin_read_and_optional_mapped_entitlement_feature_administration_page_settings_access", "read_only"),
        (settings_patch, "require_v2_capability_workspace_settings_manage_and_optional_mapped_entitlement_feature_administration_page_settings_access", "operating"),
    ):
        assert row["dependencies"] == ["get_db", dependency_name]
        assert row["resolved_dependency_names"] == [dependency_name]
        assert row["required_domain"] == "administration"
        assert row["minimum_level"] == level
        assert row["commercial_entitlement_key"] == "feature.administration.page.settings.access"
        assert row["commercial_resource_type"] == "subdomain"
        assert row["commercial_resource_key"] == "administration:settings"
        assert row["coverage_status"] == "administration_commercial_entitlement_integration_pending_acceptance"
        assert row["policy_id"] is None
    route_path = backend_root / "app/api/routes/notifications_v2.py"
    route_tree = ast.parse(route_path.read_text(encoding="utf-8"))
    registered = set()
    for node in ast.walk(route_tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
                continue
            if decorator.func.attr not in {"get", "patch"} or not decorator.args:
                continue
            path_arg = decorator.args[0]
            if isinstance(path_arg, ast.Constant) and isinstance(path_arg.value, str):
                registered.add((decorator.func.attr.upper(), path_arg.value))
    expected_paths = {
        ("GET", "/workspaces/{workspace_id}/notifications/v2/inbox"),
        ("PATCH", "/workspaces/{workspace_id}/notifications/v2/inbox/{notification_id}"),
        ("GET", "/workspaces/{workspace_id}/notifications/v2/preferences"),
        ("PATCH", "/workspaces/{workspace_id}/notifications/v2/preferences"),
        ("GET", "/workspaces/{workspace_id}/settings/v2/notifications"),
        ("PATCH", "/workspaces/{workspace_id}/settings/v2/notifications"),
    }
    assert expected_paths.issubset(registered)
    # Keep this focused Notifications contract independent of unrelated,
    # legitimate platform route additions. The live route-graph test owns the
    # actual FastAPI/inventory reconciliation; here we verify inventory
    # self-consistency without freezing global totals in a feature-specific test.
    route_rows = inventory["routes"]
    assert inventory["route_registration_count"] == len(route_rows)
    unique_method_paths = {(row["method"], row["path"]) for row in route_rows}
    assert inventory["unique_method_path_count"] == len(unique_method_paths)
    main_path = backend_root / "app/main.py"
    tree = ast.parse(main_path.read_text(encoding="utf-8"))
    imported = any(
        isinstance(node, ast.ImportFrom)
        and node.module == "app.api.routes.notifications_v2"
        for node in ast.walk(tree)
    )
    included = any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "include_router"
        and node.args
        and isinstance(node.args[0], ast.Name)
        and node.args[0].id == "notifications_v2_router"
        for node in ast.walk(tree)
    )
    assert imported and included
