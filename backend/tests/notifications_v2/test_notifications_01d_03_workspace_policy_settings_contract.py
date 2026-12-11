from __future__ import annotations

import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _tree(relative: str):
    path = ROOT / relative
    return path, ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _functions(tree: ast.Module):
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _route_dependency(function: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    defaults = [*function.args.defaults, *[item for item in function.args.kw_defaults if item is not None]]
    rendered = " ".join(ast.unparse(item) for item in defaults)
    if "require_v2_workspace_access" in rendered:
        return "require_v2_workspace_access"
    if "require_v2_capability_and_optional_mapped_entitlement" in rendered:
        return "require_v2_capability_and_optional_mapped_entitlement"
    return ""


def test_all_existing_settings_and_notifications_routes_keep_the_required_authorization_boundary():
    settings_path, settings_tree = _tree("app/api/routes/workspace_settings_v2.py")
    settings_functions = _functions(settings_tree)
    expected_settings = {
        "read_workspace_settings_overview": "require_v2_capability_and_optional_mapped_entitlement",
        "read_workspace_settings_audit": "require_v2_capability_and_optional_mapped_entitlement",
        "patch_workspace_settings_identity": "require_v2_capability_and_optional_mapped_entitlement",
        "read_workspace_time_context": "require_v2_workspace_access",
        "patch_workspace_settings_regional": "require_v2_capability_and_optional_mapped_entitlement",
        "read_workspace_institutional_profile": "require_v2_capability_and_optional_mapped_entitlement",
        "patch_workspace_institutional_profile": "require_v2_capability_and_optional_mapped_entitlement",
    }
    assert set(expected_settings).issubset(settings_functions)
    for name, expected_dependency in expected_settings.items():
        function = settings_functions[name]
        assert _route_dependency(function) == expected_dependency, name
        rendered = ast.unparse(function)
        if name == "read_workspace_time_context":
            assert "feature.administration.page.settings.access" not in rendered
        else:
            assert "feature.administration.page.settings.access" in rendered
            assert "subdomain" in rendered
            assert "administration:settings" in rendered

    notifications_path, notifications_tree = _tree("app/api/routes/notifications_v2.py")
    notification_functions = _functions(notifications_tree)
    personal = {
        "read_notifications_inbox",
        "patch_notifications_inbox_item",
        "read_notifications_preferences",
        "patch_notifications_preferences",
    }
    for name in personal:
        function = notification_functions[name]
        assert _route_dependency(function) == "require_v2_workspace_access"
        rendered = ast.unparse(function)
        assert "access.user_id" in rendered
        assert "feature.administration.page.settings.access" not in rendered

    policy_read = ast.unparse(notification_functions["read_workspace_notifications_policy"])
    policy_write = ast.unparse(notification_functions["patch_workspace_notifications_policy"])
    assert _route_dependency(notification_functions["read_workspace_notifications_policy"]) == "require_v2_capability_and_optional_mapped_entitlement"
    assert _route_dependency(notification_functions["patch_workspace_notifications_policy"]) == "require_v2_capability_and_optional_mapped_entitlement"
    assert "WORKSPACE_ADMIN_READ" in policy_read
    assert "WORKSPACE_SETTINGS_MANAGE" in policy_write
    for rendered in (policy_read, policy_write):
        assert "feature.administration.page.settings.access" in rendered
        assert "subdomain" in rendered
        assert "administration:settings" in rendered


def test_route_policy_inventory_contains_all_seven_settings_and_six_notifications_operations():
    inventory_path = ROOT / "app/services/authorization_v2/route_policy_inventory.json"
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    by_id = {row["route_id"]: row for row in inventory["routes"]}

    settings_ids = [
        "GET|/api/workspaces/{workspace_id}/settings/v2/overview|app.api.routes.workspace_settings_v2.read_workspace_settings_overview",
        "GET|/api/workspaces/{workspace_id}/settings/v2/audit|app.api.routes.workspace_settings_v2.read_workspace_settings_audit",
        "PATCH|/api/workspaces/{workspace_id}/settings/v2/identity|app.api.routes.workspace_settings_v2.patch_workspace_settings_identity",
        "GET|/api/workspaces/{workspace_id}/settings/v2/context|app.api.routes.workspace_settings_v2.read_workspace_time_context",
        "PATCH|/api/workspaces/{workspace_id}/settings/v2/regional|app.api.routes.workspace_settings_v2.patch_workspace_settings_regional",
        "GET|/api/workspaces/{workspace_id}/settings/v2/institutional-profile|app.api.routes.workspace_settings_v2.read_workspace_institutional_profile",
        "PATCH|/api/workspaces/{workspace_id}/settings/v2/institutional-profile|app.api.routes.workspace_settings_v2.patch_workspace_institutional_profile",
    ]
    notification_ids = [
        "GET|/api/workspaces/{workspace_id}/notifications/v2/inbox|app.api.routes.notifications_v2.read_notifications_inbox",
        "PATCH|/api/workspaces/{workspace_id}/notifications/v2/inbox/{notification_id}|app.api.routes.notifications_v2.patch_notifications_inbox_item",
        "GET|/api/workspaces/{workspace_id}/notifications/v2/preferences|app.api.routes.notifications_v2.read_notifications_preferences",
        "PATCH|/api/workspaces/{workspace_id}/notifications/v2/preferences|app.api.routes.notifications_v2.patch_notifications_preferences",
        "GET|/api/workspaces/{workspace_id}/settings/v2/notifications|app.api.routes.notifications_v2.read_workspace_notifications_policy",
        "PATCH|/api/workspaces/{workspace_id}/settings/v2/notifications|app.api.routes.notifications_v2.patch_workspace_notifications_policy",
    ]
    assert all(route_id in by_id for route_id in settings_ids + notification_ids)

    context = by_id[settings_ids[3]]
    assert context["dependencies"] == ["get_db", "require_v2_workspace_access"]
    assert context.get("commercial_entitlement_key") is None

    # All six Settings operations other than the deliberate member-level
    # time-context exception must carry the exact Settings page entitlement
    # and a resolved Authorization V2 capability dependency in the inventory.
    for route_id in settings_ids[:3] + settings_ids[4:]:
        row = by_id[route_id]
        assert row["dependencies"][0] == "get_db"
        assert row["dependencies"][1].startswith("require_v2_capability_")
        assert row["commercial_entitlement_key"] == "feature.administration.page.settings.access"
        assert row["commercial_resource_type"] == "subdomain"
        assert row["commercial_resource_key"] == "administration:settings"
        assert row["dependency_scope"] == "workspace"

    for route_id in notification_ids[:4]:
        row = by_id[route_id]
        assert row["dependencies"] == ["get_db", "require_v2_workspace_access"]
        assert row["commercial_gate_status"] == "not_applicable_personal_member_feature"
        assert row["dependency_scope"] == "workspace"

    expected_policy_dependencies = {
        notification_ids[4]: "require_v2_capability_workspace_admin_read_and_optional_mapped_entitlement_feature_administration_page_settings_access",
        notification_ids[5]: "require_v2_capability_workspace_settings_manage_and_optional_mapped_entitlement_feature_administration_page_settings_access",
    }
    for route_id in notification_ids[4:]:
        row = by_id[route_id]
        assert row["dependencies"] == ["get_db", expected_policy_dependencies[route_id]]
        assert row["commercial_entitlement_key"] == "feature.administration.page.settings.access"
        assert row["commercial_resource_type"] == "subdomain"
        assert row["commercial_resource_key"] == "administration:settings"
        assert row["dependency_scope"] == "workspace"


def test_settings_page_uses_the_exact_parent_settings_page_entitlement():
    path = ROOT.parent / "frontend/src/app/workspace/[workspaceId]/settings/page.tsx"
    source = path.read_text(encoding="utf-8")
    assert "EntitlementPageGate" in source
    assert 'entitlementKey="feature.administration.page.settings.access"' in source


def test_notifications_settings_api_client_and_ui_use_the_existing_policy_endpoints():
    api_path = ROOT.parent / "frontend/src/lib/workspace-settings-v2-api.ts"
    api_source = api_path.read_text(encoding="utf-8")
    assert "getWorkspaceNotificationPolicy" in api_source
    assert "updateWorkspaceNotificationPolicy" in api_source
    assert api_source.count("/settings/v2/notifications") >= 2
    assert "expected_version" in api_source
    assert "change_reason" in api_source
    assert "manage_notifications: boolean" in api_source

    page_path = ROOT.parent / "frontend/src/components/settings-v2/WorkspaceSettingsV2Page.tsx"
    page = page_path.read_text(encoding="utf-8")
    assert 'activeSection === "notifications"' in page
    assert "getWorkspaceNotificationPolicy" in page
    assert "updateWorkspaceNotificationPolicy" in page
    assert "notificationPolicy.policy_version" in page
    assert "notificationPolicyReason" in page
    assert "permissions.manage_notifications" in page
    assert "Category-level subscriptions, role-based recipient eligibility and routing rules are not exposed" in page


def test_policy_write_is_visible_in_the_existing_workspace_settings_audit_register():
    notification_service = (ROOT / "app/services/notifications_v2/inbox/service.py").read_text(encoding="utf-8")
    settings_service = (ROOT / "app/services/workspace_settings_v2/service.py").read_text(encoding="utf-8")
    assert 'event_type="workspace.settings.notifications.updated"' in notification_service
    assert '"change_reason": reason' in notification_service
    assert '"changed_fields": changed_fields' in notification_service
    assert 'AuditEvent.event_type.like("workspace.settings.%")' in settings_service


def test_settings_overview_reports_notifications_as_partially_implemented_not_unimplemented():
    path = ROOT / "app/services/workspace_settings_v2/service.py"
    source = path.read_text(encoding="utf-8")
    assert '"notifications": "partial"' in source
    assert '"notifications": "configured" if notification_policy_configured else "defaults_active"' in source
    assert '"manage_notifications": bool(can_manage_regional_reporting)' in source
    assert "WorkspaceNotificationPolicyV2" in source
    assert "notification_policy_configured=notification_policy is not None" in source
