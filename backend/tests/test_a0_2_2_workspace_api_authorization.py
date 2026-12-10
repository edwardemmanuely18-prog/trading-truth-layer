"""A0.2.2 static authorization contract tests for workspace APIs.

These tests deliberately inspect route declarations and their dependency
contracts without importing the application or touching the configured DB.
"""
from __future__ import annotations

import ast
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
WORKSPACES_PATH = BACKEND_ROOT / "app" / "api" / "routes" / "workspaces.py"
MAIN_PATH = BACKEND_ROOT / "app" / "main.py"
WORKSPACES_SOURCE = WORKSPACES_PATH.read_text(encoding="utf-8")
MAIN_SOURCE = MAIN_PATH.read_text(encoding="utf-8")
WORKSPACES_TREE = ast.parse(WORKSPACES_SOURCE)


def _functions(tree: ast.Module) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


FUNCTIONS = _functions(WORKSPACES_TREE)


def _route_decorators(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    return [ast.unparse(item) for item in node.decorator_list]


def _dependencies(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    values = [ast.unparse(item) for item in node.args.defaults]
    values.extend(ast.unparse(item) for item in node.args.kw_defaults if item is not None)
    return " ".join(values).replace("\'", '"')


def _function_source(name: str) -> str:
    node = FUNCTIONS[name]
    return ast.get_source_segment(WORKSPACES_SOURCE, node) or ""


def test_workspace_read_routes_use_central_policy_registry():
    expected = {
        "get_workspace_dashboard": "workspace.dashboard.read",
        "get_workspace_snapshot": "workspace.snapshot.read",
        "get_workspace_settings": "workspace.settings.read",
        "get_workspace_usage": "workspace.usage.read",
        "get_workspace_entitlements": "workspace.entitlements.read",
        "get_workspace_governance": "workspace.governance.read",
        "get_plan_simulation": "workspace.plan_simulation.read",
        "list_broker_connections": "workspace.broker_connections.read",
        "list_discovered_accounts": "workspace.broker_accounts.read",
        "list_broker_adapters": "workspace.broker_adapters.read",
        "list_import_jobs": "workspace.import_jobs.read",
        "list_sync_jobs": "workspace.sync_jobs.read",
    }
    for name, policy_id in expected.items():
        declaration = _dependencies(FUNCTIONS[name])
        assert "require_route_policy" in declaration, name
        assert policy_id in declaration, (name, declaration)


def test_workspace_mutation_routes_use_central_policy_registry():
    expected = {
        "update_workspace_settings": "workspace.settings.update",
        "update_plan_simulation": "workspace.plan_simulation.update",
        "clear_plan_simulation": "workspace.plan_simulation.clear",
        "create_broker_connection": "workspace.broker_connections.create",
        "verify_broker_connection": "workspace.broker_connections.verify",
        "discover_broker_accounts": "workspace.broker_connections.discover_accounts",
        "create_sync_job": "workspace.sync_jobs.create",
        "execute_sync_job_route": "workspace.sync_jobs.execute",
        "create_import_job": "workspace.import_jobs.create",
    }
    for name, policy_id in expected.items():
        declaration = _dependencies(FUNCTIONS[name])
        assert "require_route_policy" in declaration, name
        assert policy_id in declaration, (name, declaration)


def test_migrated_workspace_handlers_do_not_use_legacy_authorization_guards():
    migrated = {
        "get_workspace_dashboard",
        "get_workspace_snapshot",
        "get_workspace_settings",
        "update_workspace_settings",
        "get_workspace_usage",
        "get_workspace_entitlements",
        "get_plan_simulation",
        "update_plan_simulation",
        "clear_plan_simulation",
        "get_workspace_governance",
        "list_broker_connections",
        "create_broker_connection",
        "verify_broker_connection",
        "discover_broker_accounts",
        "list_discovered_accounts",
        "list_broker_adapters",
        "list_import_jobs",
        "list_sync_jobs",
        "create_sync_job",
        "execute_sync_job_route",
        "create_import_job",
    }
    forbidden = (
        "require_workspace_context",
        "require_workspace_member",
        "require_workspace_owner",
        "AuthorizationService",
        "enforce_workspace_page_access",
    )
    for name in migrated:
        source = _function_source(name)
        for marker in forbidden:
            assert marker not in source, f"{name} retains {marker}"


def test_internal_workspace_access_uses_explicit_administration_assignment():
    source = _function_source("enforce_internal_workspace_admin_access")
    assert 'require_domain_level(' in source
    assert '"administration"' in source
    assert '"operating"' in source
    assert "membership.role" not in source


def test_workspace_listing_excludes_inactive_memberships_without_role_authorization():
    source = _function_source("list_my_workspaces")
    assert 'WorkspaceMembership.membership_status == "active"' in source
    assert "if membership.role" not in source
    assert "membership.role ==" not in source


def test_workspace_creation_uses_controlled_customer_provisioning():
    source = _function_source("create_workspace")
    assert "provision_workspace_with_owner(" in source
    assert '"plan_code": "sandbox"' in source
    assert '"storage_limit_mb": 100' in source
    assert "db.add(workspace)" not in source
    assert "db.add(membership)" not in source
    assert "owner_baseline=True" not in source


def test_broker_connection_id_lookups_are_workspace_scoped():
    for name in ("verify_broker_connection", "discover_broker_accounts", "list_discovered_accounts", "create_sync_job"):
        source = _function_source(name)
        assert "BrokerConnection.workspace_id == workspace_id" in source, name


def test_sync_execution_requires_job_workspace_match_before_execution():
    source = _function_source("execute_sync_job_route")
    assert "SyncJob.workspace_id == workspace_id" in source
    assert source.index("SyncJob.workspace_id == workspace_id") < source.index("execute_sync_job(db, job_id)")


def test_legacy_duplicate_members_and_invites_handlers_are_retired_from_workspace_router():
    legacy_names = {
        "list_workspace_members",
        "update_workspace_member_role",
        "list_workspace_invites",
        "create_workspace_invite",
        "remove_workspace_member",
    }
    assert legacy_names.isdisjoint(FUNCTIONS)


def test_main_registers_canonical_v2_member_and_invite_routers_before_workspace_router():
    order = [
        "app.include_router(members_v2_router, prefix=\"/api\")",
        "app.include_router(workspace_invites_router, prefix=\"/api\")",
        "app.include_router(workspaces_router, prefix=\"/api\")",
    ]
    positions = [MAIN_SOURCE.index(item) for item in order]
    assert positions == sorted(positions)


def test_workspace_router_has_no_legacy_context_or_owner_role_guard_helpers():
    for marker in (
        "def require_workspace_member(",
        "def require_workspace_owner(",
        "def enforce_internal_workspace_access(",
        "membership.role != \"owner\"",
    ):
        assert marker not in WORKSPACES_SOURCE


def test_debug_identity_endpoint_remains_authenticated():
    assert 'def debug_whoami(' in WORKSPACES_SOURCE
    assert 'current_user: User = Depends(get_current_user)' in _function_source("debug_whoami")


def test_no_workspace_invitation_token_is_serialized_by_legacy_workspace_router():
    assert "WorkspaceInvite" not in WORKSPACES_SOURCE
    assert "token_urlsafe" not in WORKSPACES_SOURCE



def test_every_workspace_id_route_is_guarded_by_a_v2_domain_dependency():
    missing = []
    for node in WORKSPACES_TREE.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        decorators = _route_decorators(node)
        if not decorators:
            continue
        argument_names = {arg.arg for arg in node.args.args + node.args.kwonlyargs}
        if "workspace_id" in argument_names and "require_route_policy(" not in _dependencies(node):
            missing.append(node.name)
    assert missing == []


def test_workspace_creation_inventory_classifies_authenticated_user_bootstrap_separately():
    import json
    inventory_path = BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json"
    payload = json.loads(inventory_path.read_text(encoding="utf-8"))
    row = next(
        item for item in payload["routes"]
        if item["route_id"] == "POST|/api/workspaces|app.api.routes.workspaces.create_workspace"
    )
    assert row["security_class"] == "authenticated_user_bootstrap"
    assert row["coverage_status"] == "authenticated_user_bootstrap_identity_verified"
    assert row["authorization_scope"] == "authenticated_user"
    assert row["policy_id"] is None
    assert row["required_domain"] is None
    assert row["minimum_level"] is None
    assert row["commercial_gate_status"] == "workspace_quota_and_billing_account_lifecycle_pending_acceptance"
