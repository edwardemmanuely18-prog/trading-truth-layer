from pathlib import Path
import ast

SERVICE_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = SERVICE_ROOT.parents[2]
ROUTER = BACKEND_ROOT / "app" / "api" / "routes" / "investigation_center_v2.py"
MAIN = BACKEND_ROOT / "app" / "main.py"

EXPECTED_REPORT_ROUTES = {
    ("get", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports"),
    ("post", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports"),
    ("get", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}"),
    ("post", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions"),
    ("post", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/submit"),
    ("post", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/review"),
    ("post", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/approval"),
    ("put", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/document"),
    ("post", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/render"),
    ("get", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/artifacts"),
    ("get", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/artifacts/{artifact_id}"),
    ("get", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/artifacts/{artifact_id}/verification"),
    ("post", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/generate"),
    ("post", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/generate"),
    ("post", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/recover-generation"),
    ("get", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/generation-runs"),
    ("get", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{from_version}/compare/{to_version}"),
    ("post", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/disclosures"),
    ("get", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/disclosures"),
    ("get", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/disclosures/{disclosure_id}"),
    ("post", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/disclosures/{disclosure_id}/verify"),
    ("post", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/disclosures/{disclosure_id}/distributions"),
    ("get", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/report-distributions"),
    ("get", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/report-distributions/{distribution_id}"),
    ("post", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/report-distributions/{distribution_id}/approvals"),
    ("post", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/report-distributions/{distribution_id}/handoff"),
    ("post", "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/report-distributions/{distribution_id}/revoke"),
}

def registered_operations():
    tree = ast.parse(ROUTER.read_text(encoding="utf-8"))
    operations = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        for decorator in node.decorator_list:
            if isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute) and isinstance(decorator.func.value, ast.Name) and decorator.func.value.id == "router":
                if decorator.args and isinstance(decorator.args[0], ast.Constant):
                    operations.append((decorator.func.attr.lower(), str(decorator.args[0].value)))
    return operations

def test_iis08_uses_twenty_seven_report_routes_in_the_existing_single_router():
    operations = registered_operations()
    assert len(operations) == 155
    assert {route for route in operations if "/reports" in route[1] or "/report-distributions" in route[1]} == EXPECTED_REPORT_ROUTES
    assert "institutional_investigation_v2" not in ROUTER.read_text(encoding="utf-8")

def test_main_registers_the_existing_iis_router_once():
    source = MAIN.read_text(encoding="utf-8")
    assert source.count("investigation_center_v2.router") == 1
    assert "from app.api.routes import investigation_center_v2" in source

def test_all_report_routes_use_purpose_header_and_authorization_dependencies():
    source = ROUTER.read_text(encoding="utf-8")
    for dependency in ("_IIS_REPORT_READ", "_IIS_REPORT_MANAGE", "_IIS_REPORT_REVIEW", "_IIS_REPORT_APPROVE"):
        assert f"Depends({dependency})" in source
    assert source.count('alias="X-IIS-Access-Purpose"') >= 27

def test_internal_approval_explicitly_does_not_authorize_publication():
    service = (SERVICE_ROOT / "services" / "report_contracts.py").read_text(encoding="utf-8")
    assert '"publication_authorized": False' in service
    assert "NOT_AUTHORIZED_BY_IIS_REPORT_APPROVAL" in service
