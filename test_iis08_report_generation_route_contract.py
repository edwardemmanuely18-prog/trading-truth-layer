from __future__ import annotations

import ast
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = SERVICE_ROOT.parents[2]
ROUTER = BACKEND_ROOT / "app" / "api" / "routes" / "investigation_center_v2.py"


def _operations():
    tree = ast.parse(ROUTER.read_text(encoding="utf-8"))
    result = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        for dec in node.decorator_list:
            if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute):
                if isinstance(dec.func.value, ast.Name) and dec.func.value.id == "router" and dec.args and isinstance(dec.args[0], ast.Constant):
                    result.append((dec.func.attr.lower(), str(dec.args[0].value)))
    return result


def test_iis0804_adds_four_generation_and_version_history_routes_to_single_router():
    operations = _operations()
        expected = {
        ("post", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/generate"),
        ("post", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/generate"),
        ("get", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/generation-runs"),
        ("get", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{from_version}/compare/{to_version}"),
    }
    assert expected.issubset(set(operations))
    assert all(operations.count(route) == 1 for route in expected)		
    assert "institutional_investigation_v2" not in ROUTER.read_text(encoding="utf-8")


def test_iis0804_routes_use_existing_report_capabilities_and_access_purpose():
    source = ROUTER.read_text(encoding="utf-8")
    assert "ReportGenerationRequest" in source
    assert "ReportGenerationService" in source
    assert 'alias="X-IIS-Access-Purpose"' in source
    assert "Depends(_IIS_REPORT_MANAGE)" in source
    assert "Depends(_IIS_REPORT_READ)" in source
