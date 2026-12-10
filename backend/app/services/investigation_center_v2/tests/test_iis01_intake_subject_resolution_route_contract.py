from pathlib import Path

ROUTE = Path(__file__).parents[3] / "api" / "routes" / "investigation_center_v2.py"
SERVICE = Path(__file__).parents[1] / "services" / "intake_triage.py"


def test_intake_route_accepts_only_explicit_iec_source_context_contract():
    route = ROUTE.read_text(encoding="utf-8")
    intake_request = route.split("class IntakeCreateRequest", 1)[1].split("class TriageRequest", 1)[0]
    assert "iec_source_context: dict[str, Any] = Field(default_factory=dict)" in intake_request
    assert "extra=\"forbid\"" in route


def test_pending_subject_cannot_be_promoted_to_authorized_case():
    service = SERVICE.read_text(encoding="utf-8")
    assert "resolve_intake_subject_reference(" in service
    assert 'if refreshed_status != "RESOLVED":' in service
    assert service.index('if refreshed_status != "RESOLVED":') < service.index("self.cases.create_from_intake(")
    assert 'subject_resolution_status", "RESOLVED"' not in service
    assert "resolve_iec_source_context(" in service


def test_rebased_router_preserves_existing_iis08_report_routes():
    route = ROUTE.read_text(encoding="utf-8")
    assert "INVESTIGATION_REPORT_READ" in route
    assert "ReportContractService" in route
    assert 'def list_iis_investigation_reports(' in route
    assert '@router.get("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports")' in route
    assert '@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/render", status_code=201)' in route
    assert '@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/disclosures/{disclosure_id}/distributions", status_code=201)' in route
