from __future__ import annotations

import ast
from pathlib import Path

ROUTER = Path(__file__).resolve().parents[3] / "api" / "routes" / "investigation_center_v2.py"

EXPECTED_IIS07_OPERATIONS = {
    ("GET", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/recommendations"),
    ("POST", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/recommendations"),
    ("GET", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/recommendations/{recommendation_id}"),
    ("POST", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/recommendations/{recommendation_id}/submit"),
    ("POST", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/recommendations/{recommendation_id}/revisions"),
    ("POST", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/recommendations/{recommendation_id}/management-response"),
    ("GET", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/actions"),
    ("GET", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/actions/{action_id}"),
    ("POST", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/actions/{action_id}/status"),
    ("POST", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/actions/{action_id}/plan-revisions"),
    ("GET", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/actions/{action_id}/completion-history"),
    ("POST", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/actions/{action_id}/completion-evidence"),
    ("POST", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/actions/{action_id}/completion-validations"),
    ("POST", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/actions/{action_id}/resolution-assessments"),
}

def _registered_operations() -> list[tuple[str, str]]:
    tree = ast.parse(ROUTER.read_text(encoding="utf-8"))
    operations: list[tuple[str, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        for decorator in node.decorator_list:
            if not (
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Attribute)
                and isinstance(decorator.func.value, ast.Name)
                and decorator.func.value.id == "router"
            ):
                continue
            if not decorator.args or not isinstance(decorator.args[0], ast.Constant):
                continue
            operations.append((decorator.func.attr.upper(), str(decorator.args[0].value)))
    return operations

def test_final_iis_router_contains_exactly_145_registered_operations() -> None:
    assert ROUTER.is_file()
    assert len(_registered_operations()) == 145

def test_all_14_iis07_recommendation_and_action_operations_are_in_the_single_router() -> None:
    source = ROUTER.read_text(encoding="utf-8")
    operations = _registered_operations()
    relevant = {item for item in operations if "/recommendations" in item[1] or "/actions" in item[1]}
    assert len(relevant) == 14
    assert relevant == EXPECTED_IIS07_OPERATIONS
    assert "institutional_investigation_v2" not in source
