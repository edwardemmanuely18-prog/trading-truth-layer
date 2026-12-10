from __future__ import annotations

import ast
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_ROOT.parent


def _function(source: str, name: str) -> ast.FunctionDef:
    tree = ast.parse(source)
    matches = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name]
    assert len(matches) == 1, f"Expected exactly one function named {name}"
    return matches[0]


def test_rollout_status_is_authenticated_workspace_scoped_and_non_cacheable():
    path = BACKEND_ROOT / "app/api/routes/entitlements_v2.py"
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)

    route_declared = any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "get"
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and node.args[0].value == "/workspaces/{workspace_id}/rollout-status"
        for statement in tree.body
        for node in ast.walk(statement)
    )
    assert route_declared

    function = _function(source, "get_entitlements_v2_rollout_status")
    text = ast.get_source_segment(source, function) or ""
    assert "response: Response" in text
    assert "Depends(get_v2_workspace_authorization)" in text
    assert "_authorized_workspace(workspace_id, access)" in text
    assert 'response.headers["Cache-Control"] = "no-store, private"' in text
    assert "TTL_ENTITLEMENTS_V2_ENABLED" in text
    assert "get_effective_entitlement_projection" not in text
    assert "evaluate_feature_entitlement" not in text
    assert "_ensure_enabled" not in text


def test_page_gate_hook_checks_rollout_before_requesting_page_decision():
    hook = PROJECT_ROOT / "frontend/src/hooks/useWorkspaceEntitlementsV2.ts"
    source = hook.read_text(encoding="utf-8")
    status_call = source.index("await getEntitlementsV2Enabled(workspaceId)")
    disabled_branch = source.index("if (!enabled)", status_call)
    page_decision = source.index("await getPageAccessDecision(workspaceId, entitlementKey)")
    assert status_call < disabled_branch < page_decision
    disabled_path = source[disabled_branch:page_decision]
    assert "setSnapshot(" in disabled_path
    assert "decision: null" in disabled_path
    assert 'state: "disabled"' in disabled_path
    assert "error: null" in disabled_path
    assert "return;" in disabled_path
    assert "browserFetch" in source
    assert "/rollout-status" in source
