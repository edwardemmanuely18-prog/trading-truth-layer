from __future__ import annotations

import ast
import json
from pathlib import Path

BACKEND = Path(__file__).parents[4]
ROUTE = BACKEND / "app" / "api" / "routes" / "investigation_center_v2.py"
AUTH_DEPS = BACKEND / "app" / "api" / "authorization_v2_deps.py"
SERVICE = BACKEND / "app" / "services" / "investigation_center_v2" / "services" / "case_governance_planning.py"
INVENTORY = BACKEND / "app" / "services" / "authorization_v2" / "route_policy_inventory.json"


def _function(tree: ast.Module, name: str) -> ast.FunctionDef:
    matches = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name]
    assert len(matches) == 1, f"Expected exactly one function named {name}; found {len(matches)}"
    return matches[0]


def _dependency_defaults(function: ast.FunctionDef) -> dict[str, str]:
    result: dict[str, str] = {}
    positional = function.args.args
    defaults = function.args.defaults
    for arg, default in zip(positional[len(positional) - len(defaults):], defaults):
        if isinstance(default, ast.Call) and isinstance(default.func, ast.Name) and default.func.id == "Depends":
            result[arg.arg] = ast.unparse(default.args[0])
    for arg, default in zip(function.args.kwonlyargs, function.args.kw_defaults):
        if isinstance(default, ast.Call) and isinstance(default.func, ast.Name) and default.func.id == "Depends":
            result[arg.arg] = ast.unparse(default.args[0])
    return result


def _method_segment(source: str, method_name: str, next_method_name: str) -> str:
    start = source.index(f"    def {method_name}(")
    end = source.index(f"    def {next_method_name}(", start)
    return source[start:end]


def test_assignment_manage_dependency_is_bound_to_exact_investigation_and_existing_commercial_classification():
    route_source = ROUTE.read_text(encoding="utf-8")
    assert "INVESTIGATION_ASSIGNMENT_MANAGE" in route_source.split("from app.services.authorization_v2.capabilities import (", 1)[1].split(")", 1)[0]
    manage_alias = route_source.split("_IIS_ASSIGNMENT_MANAGE =", 1)[1].split("_IIS_CONFLICT_DECLARE =", 1)[0]
    assert "require_v2_investigation_capability(INVESTIGATION_ASSIGNMENT_MANAGE)" in manage_alias
    assert "FEATURE_IIS_INSTITUTIONAL_GOVERNANCE" in manage_alias

    factory_source = AUTH_DEPS.read_text(encoding="utf-8")
    factory = factory_source.split("def require_v2_investigation_capability(", 1)[1].split("def require_v2_intelligence_access(", 1)[0]
    assert "ScopeKind.INVESTIGATION" in factory
    assert 'scope_resource_kind="investigation"' in factory
    assert "scope_resource_id=investigation_id" in factory
    assert "Workspace-scoped role capabilities remain compatible." in factory
    assert 'dependency.__name__ = f"require_v2_investigation_capability_{capability.replace(\'.\', \'_\')}"' in factory


def test_all_assignment_write_routes_require_workspace_iis_access_and_investigation_scoped_manage():
    source = ROUTE.read_text(encoding="utf-8")
    tree = ast.parse(source)
    expected = {
        "preflight_case_member_assignment",
        "assign_case_member",
        "revoke_case_assignment",
    }
    for name in expected:
        function = _function(tree, name)
        dependencies = _dependency_defaults(function)
        assert dependencies.get("workspace_access") == "_IIS_BASE_ACCESS", name
        assert dependencies.get("authorization") == "_IIS_ASSIGNMENT_MANAGE", name
        assert dependencies.get("db") == "get_db", name


def test_assignment_read_route_retains_read_only_capability():
    tree = ast.parse(ROUTE.read_text(encoding="utf-8"))
    function = _function(tree, "list_case_assignments")
    dependencies = _dependency_defaults(function)
    assert dependencies.get("authorization") == "_IIS_ASSIGNMENT_READ"
    assert "_IIS_ASSIGNMENT_MANAGE" not in dependencies.values()


def test_service_owned_exact_case_assign_policy_and_first_manager_bootstrap_remain_intact():
    source = SERVICE.read_text(encoding="utf-8")
    manager_gate = _method_segment(source, "_authorize_assignment_manager", "list_conflicts")
    assert 'action="ASSIGN"' in manager_gate
    assert 'requested_role != "CASE_MANAGER"' in manager_gate
    assert "is_initiator or is_authority_approver" in manager_gate
    assert "actor_conflict is not None" in manager_gate

    preflight = _method_segment(source, "preflight_assignment", "assign_member")
    create = _method_segment(source, "assign_member", "revoke_assignment")
    revoke = _method_segment(source, "revoke_assignment", "create_conflict")
    assert "self._authorize_assignment_manager(" in preflight
    assert "self._authorize_assignment_manager(" in create
    assert 'action="ASSIGN"' in revoke
    assert "assignment_id=assignment_id" in revoke


def test_route_policy_inventory_reconciles_all_assignment_write_routes_and_preserves_scope_evidence():
    inventory = json.loads(INVENTORY.read_text(encoding="utf-8"))
    alias = inventory["dependency_aliases"]["_IIS_ASSIGNMENT_MANAGE"]
    assert alias["factory"] == "require_v2_investigation_capability"
    assert alias["factory_arguments"] == ["INVESTIGATION_ASSIGNMENT_MANAGE"]
    assert alias["capability_symbol"] == "INVESTIGATION_ASSIGNMENT_MANAGE"
    assert alias["capability"] == "investigation.assignment.manage"
    assert alias["scope"] == "investigation"
    assert alias["runtime_dependency_name"] == "require_v2_investigation_capability_investigation_assignment_manage"

    expected = {
        ("POST", "/api/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/assignments/preflight", "preflight_case_member_assignment"),
        ("POST", "/api/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/assignments", "assign_case_member"),
        ("POST", "/api/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/assignments/{assignment_id}/revoke", "revoke_case_assignment"),
    }
    records = {
        (route["method"], route["path"], route["endpoint"]): route
        for route in inventory["routes"]
        if route.get("endpoint") in {item[2] for item in expected}
    }
    assert set(records) == expected
    for key in expected:
        route = records[key]
        assert set(route["dependencies"]) == {"_IIS_BASE_ACCESS", "_IIS_ASSIGNMENT_MANAGE", "get_db"}
        assert set(route["dependency_aliases"]) == {"_IIS_BASE_ACCESS", "_IIS_ASSIGNMENT_MANAGE"}
        assert set(route["resolved_dependency_names"]) == {
            "require_v2_domain_iis_read_only",
            "require_v2_investigation_capability_investigation_assignment_manage",
        }
        assert route["dependency_scope"] == "mixed"
        assert route["case_access_policy_required"] is True
        assert route["case_access_enforcement"] == "service_owned_case_gate"
        assert route["case_access_review_status"] == "service_body_static_controls_reviewed_live_postgres_concurrency_not_tested"

    service_routes = inventory["iis_case_access_evidence"]["service_owned_routes"]
    service_route_keys = {(r.get("method"), r.get("path"), r.get("endpoint")) for r in service_routes}
    assert expected.issubset(service_route_keys)
    assert inventory["route_registration_count"] == 550
    assert inventory["unique_method_path_count"] == 546
