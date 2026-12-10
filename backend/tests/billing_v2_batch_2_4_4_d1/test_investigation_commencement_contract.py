from __future__ import annotations

import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
ACCESS_POLICY = ROOT / "app/services/investigation_center_v2/policies/access_policy.py"
PLANNING_SERVICE = ROOT / "app/services/investigation_center_v2/services/case_governance_planning.py"
IIS_ROUTE = ROOT / "app/api/routes/investigation_center_v2.py"


def _function(path: Path, name: str) -> ast.FunctionDef:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    raise AssertionError(f"function {name!r} not found in {path}")


def _names(node: ast.AST) -> set[str]:
    return {item.id for item in ast.walk(node) if isinstance(item, ast.Name)}


def _string_literals(node: ast.AST) -> set[str]:
    return {item.value for item in ast.walk(node) if isinstance(item, ast.Constant) and isinstance(item.value, str)}


def _attributes(node: ast.AST) -> set[str]:
    return {item.attr for item in ast.walk(node) if isinstance(item, ast.Attribute)}


def test_commencement_action_is_case_manager_only_and_uses_manage_case_ceiling():
    source = ACCESS_POLICY.read_text(encoding="utf-8")
    tree = ast.parse(source)
    role_actions = next(
        node.value for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "_ROLE_ACTIONS" for t in node.targets)
    )
    ceilings = next(
        node.value for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "_ACTION_CEILINGS" for t in node.targets)
    )
    role_map = {}
    for key, value in zip(role_actions.keys, role_actions.values):
        if not isinstance(key, ast.Constant) or not isinstance(key.value, str):
            continue
        role_map[key.value] = _string_literals(value)
    assert "COMMENCE_INVESTIGATION" in role_map["CASE_MANAGER"]
    assert all(
        "COMMENCE_INVESTIGATION" not in role_values
        for role, role_values in role_map.items()
        if role != "CASE_MANAGER"
    )
    ceiling_map = {
        key.value: value.value
        for key, value in zip(ceilings.keys, ceilings.values)
        if isinstance(key, ast.Constant) and isinstance(key.value, str)
        and isinstance(value, ast.Constant) and isinstance(value.value, str)
    }
    assert ceiling_map["COMMENCE_INVESTIGATION"] == "MANAGE_CASE"


def test_commencement_requires_current_approved_baseline_and_uses_metered_repository_hook():
    method = _function(PLANNING_SERVICE, "commence_investigation")
    literals = _string_literals(method)
    names = _names(method)
    assert "PLANNING" in literals
    assert "APPROVED" in literals
    assert "ACTIVE_INVESTIGATION" in literals
    assert "COMMENCE_INVESTIGATION" in literals
    assert "current_workplan_version" in literals
    assert "scope_version_id" in literals
    assert "mandate_version" in literals
    assert "_require_current_scope" in _attributes(method)
    assert "_validate_assignment_owner" in _attributes(method)
    assert "CaseRepository" in names
    assert "append_event" in names
    assert "INVESTIGATION_COMMENCED" in literals

    source = PLANNING_SERVICE.read_text(encoding="utf-8")
    assert "expected_status=\"PLANNING\"" in source
    assert "status=\"ACTIVE_INVESTIGATION\"" in source


def test_dedicated_route_does_not_reopen_generic_status_endpoint():
    route = _function(IIS_ROUTE, "commence_case_investigation")
    assert "_IIS_ASSIGNMENT_MANAGE" in _names(route)
    literals = _string_literals(route)
    assert "commence_investigation" in _attributes(route)
    source = IIS_ROUTE.read_text(encoding="utf-8")
    assert "/planning/workplans/{version_number}/commence" in source
    assert "set_status" not in _attributes(route)


def test_generic_status_service_keeps_its_narrow_iis01_transition_guard():
    path = ROOT / "app/services/investigation_center_v2/service.py"
    method = _function(path, "set_status")
    assert "validate_iis01_transition" in _names(method)


def test_case_repository_meter_hook_remains_the_capacity_commit_boundary():
    path = ROOT / "app/services/investigation_center_v2/repositories/case_repository.py"
    method = _function(path, "update_status")
    names = _names(method)
    assert "reserve_active_investigation" in names
    assert "commit_active_investigation" in names
    assert "enters_active_investigation" in names


def test_commencement_retains_institutional_governance_commercial_gate():
    path = ROOT / "app/services/investigation_center_v2/commercial_access.py"
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    actions = next(
        node.value for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "_INSTITUTIONAL_GOVERNANCE_ACTIONS" for t in node.targets)
    )
    assert "COMMENCE_INVESTIGATION" in _string_literals(actions)
