from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ROUTER = ROOT / "api" / "routes" / "investigation_center_v2.py"

EXPECTED = {
    ("get", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/closure/readiness"),
    ("post", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/closure-requests"),
    ("post", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/closure-requests/{lifecycle_id}/decision"),
    ("get", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/closure-history"),
    ("get", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/closure-history/{lifecycle_id}"),
    ("post", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reopening-requests"),
    ("post", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reopening-requests/{lifecycle_id}/decision"),
    ("get", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/final-snapshots"),
}


def _operations():
    tree = ast.parse(ROUTER.read_text(encoding="utf-8"))
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        for dec in node.decorator_list:
            if (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute)
                    and isinstance(dec.func.value, ast.Name) and dec.func.value.id == "router"
                    and dec.args and isinstance(dec.args[0], ast.Constant)):
                out.append((dec.func.attr.lower(), str(dec.args[0].value), node.name))
    return out


def test_eight_closure_reopening_and_snapshot_operations_preserve_the_single_router_at_145():
    operations = _operations()
    assert len(operations) == 145
    assert EXPECTED <= {(method, path) for method, path, _ in operations}
    source = ROUTER.read_text(encoding="utf-8")
    assert "institutional_investigation_v2" not in source
    assert source.count("CaseClosureService") >= 2


def test_closure_and_reopening_routes_require_access_purpose_and_existing_report_capabilities():
    source = ROUTER.read_text(encoding="utf-8")
    tree = ast.parse(source)
    expected_names = {
        "get_iis_case_closure_readiness", "request_iis_case_closure", "decide_iis_case_closure",
        "list_iis_case_closure_history", "get_iis_case_lifecycle_detail", "request_iis_case_reopening",
        "decide_iis_case_reopening", "list_iis_case_final_snapshots",
    }
    functions = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert expected_names <= set(functions)
    for name in expected_names:
        segment = ast.get_source_segment(source, functions[name]) or ""
        assert 'alias="X-IIS-Access-Purpose"' in segment
        assert "Depends(_IIS_REPORT_" in segment
