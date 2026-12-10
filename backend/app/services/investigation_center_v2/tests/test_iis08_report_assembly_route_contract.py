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


def test_iis0803_adds_four_report_assembly_and_artifact_routes_to_the_single_router():
    operations = _operations()
    assert len(operations) == 153
    expected = {
        ("put", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/document"),
        ("post", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/render"),
        ("get", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/artifacts"),
        ("get", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/artifacts/{artifact_id}"),
        ("get", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/artifacts/{artifact_id}/verification"),
    }
    assert expected.issubset(set(operations))
    assert "institutional_investigation_v2" not in ROUTER.read_text(encoding="utf-8")


def test_iis0803_routes_reuse_report_authorization_and_purpose_header():
    source = ROUTER.read_text(encoding="utf-8")
    assert "Depends(_IIS_REPORT_MANAGE)" in source
    assert "Depends(_IIS_REPORT_READ)" in source
    assert "verify_iis_investigation_report_artifact" in source
    assert "_assert_report_verification_same_origin" in source
    assert 'alias="X-IIS-Access-Purpose"' in source
    assert "ReportAssemblyService" in source
    assert "Response(" in source


def test_iis0803_service_uses_shared_reporting_v2_renderer_and_internal_only_audience():
    service = (SERVICE_ROOT / "services" / "report_assembly.py").read_text(encoding="utf-8")
    assert "PDFRenderer" in service
    assert "LocalArtifactStorage" in service
    assert '"INTERNAL_REVIEWER", "MANAGEMENT"' in service
    assert "NOT_AUTHORIZED" in service or "INTERNAL_REVIEW_COPY" in service
    assert "Public Trust Layer" in service
