from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
ROUTE = ROOT / "backend" / "app" / "api" / "routes" / "institutional_evidence_connectivity.py"
SERVICE = ROOT / "backend" / "app" / "services" / "institutional_evidence_connectivity" / "integrations" / "institutional_api.py"
API_CLIENT = ROOT / "frontend" / "src" / "lib" / "api.ts"
PROFILE_PAGE = ROOT / "frontend" / "src" / "app" / "workspace" / "[workspaceId]" / "institutional-evidence-connectivity" / "[profileId]" / "page.tsx"


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig")


def test_read_only_capability_inspection_route_is_workspace_scoped():
    route = _text(ROUTE)
    assert '"/profiles/{profile_id}/institutional-sources/{system_connection_id}/capabilities/inspection"' in route
    assert "def inspect_institutional_system_capabilities" in route
    assert "inspect_capability_snapshot(" in route
    assert '"evidence_acquired": False' in route
    assert '"authorization_granted": False' in route
    assert '"acquisition_enabled": False' in route


def test_family_selection_route_requires_operator_and_stays_separate_from_grants():
    route = _text(ROUTE)
    anchor = '"/profiles/{profile_id}/institutional-sources/{system_connection_id}/capabilities/selection"'
    route_start = route.rfind("@router.post(", 0, route.index(anchor))
    section = route[route_start:route.index("# TTL_IEC_CLAIM_ACQUISITION_SUBROUTER_MOUNT")]
    assert "dependencies=[Depends(_require_workspace_operator)]" in section
    assert "build_workspace_capability_selection(" in section
    assert "with_for_update()" in section
    assert "authorization_granted" in section
    assert "acquisition_enabled" in section
    assert "provider_source_context_service.register_capability" in section


def test_family_selection_projects_each_family_without_cross_joining():
    route = _text(ROUTE)
    section = route[route.index("def select_institutional_system_capabilities"):route.index("# TTL_IEC_CLAIM_ACQUISITION_SUBROUTER_MOUNT")]
    assert 'family_name = str(family.get("evidence_family", "")).upper()' in section
    assert "family_record_types = tuple(selected_doc.get(\"record_types\", [])) if is_selected else ()" in section
    assert '("DISCOVER_CAPABILITIES", "TEST_CONNECTION", "READ_EVIDENCE")' in section
    assert '("DISCOVER_CAPABILITIES", "TEST_CONNECTION")' in section


def test_contract_helpers_revalidate_source_identity_and_schema():
    service = _text(SERVICE)
    assert "def inspect_capability_snapshot(" in service
    assert "def build_workspace_capability_selection(" in service
    assert "expected_system_id=expected_system_id" in service
    assert "expected_schema_version=expected_schema_version" in service
    assert 'if validated.version != "1.1" or not validated.family_capabilities' in service


def test_api_client_has_inspection_and_selection_calls_without_source_payloads():
    api = _text(API_CLIENT)
    assert "InstitutionalCapabilityInspectionResponse" in api
    assert "inspectCapabilities:" in api
    assert "/capabilities/inspection" in api
    assert "selectCapabilities:" in api
    assert "/capabilities/selection" in api
    selection_method = api[api.index("selectCapabilities:"):api.index("Explicit staging-only claim acquisition.")]
    assert "selected_evidence_families" in selection_method
    assert "base_url" not in selection_method
    assert "record_types" not in selection_method
    assert "source_metric_keys" not in selection_method


def test_operator_form_allows_discovery_before_family_predeclaration():
    page = _text(PROFILE_PAGE)
    assert 'if (!families.length)' not in page
    assert "Evidence families · optional pre-declarations" in page
    assert "Leave blank to inspect the source declaration first" in page
    assert "const inspection = await institutionalSystemConnectivityApi.inspectCapabilities" in page


def test_operator_ui_displays_family_associations_and_authorization_boundary():
    page = _text(PROFILE_PAGE)
    assert "Persisted capability inspection" in page
    assert "Select workspace source families" in page
    assert "family.record_types.map(label)" in page
    assert "family.source_metrics.map((metric) => metric.metric_key)" in page
    assert "Save workspace family selection" in page
    assert "A selected capability is not authorization" in page
    assert "A separate scoped grant is still required" in page
    assert "acquisition_enabled" not in page[page.index("handleSaveCapabilitySelection"):page.index("async function handleCreateRelationship")]


def test_discovery_does_not_project_unselected_family_for_read_routing():
    route = _text(ROUTE)
    start = route.index("registered = 0", route.index("def discover_institutional_system_capabilities"))
    end = route.index("# v1.1 intentionally leaves aggregate", start)
    discovery_projection = route[start:end]
    assert "selected_workspace_families" in discovery_projection
    assert "record_types=family_capability.record_types if family_selected else ()" in discovery_projection
    assert "fields=family_capability.fields if family_selected else ()" in discovery_projection
    assert 'else ("DISCOVER_CAPABILITIES", "TEST_CONNECTION")' in discovery_projection
    assert "FAMILY_SCOPED_DECLARATIONS_RECORDED_SELECTION_REQUIRED" in route
