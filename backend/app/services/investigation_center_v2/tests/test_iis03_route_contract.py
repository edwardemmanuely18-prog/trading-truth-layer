import ast
from pathlib import Path

ROUTE = Path(__file__).parents[3] / "api" / "routes" / "investigation_center_v2.py"


def _route_function(tree, name):
    matches = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == name]
    assert len(matches) == 1, f"Expected exactly one route function named {name}"
    return matches[0]


def _dependency_names(function):
    names = set()
    for node in ast.walk(function):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name) and node.func.id == "Depends" and node.args:
            dependency = node.args[0]
            if isinstance(dependency, ast.Name):
                names.add(dependency.id)
    return names


def test_single_router_has_iis03_endpoints_and_preserves_existing_api():
    source = ROUTE.read_text(encoding="utf-8")
    tree = ast.parse(source)
    route_count = sum(
        1 for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
        and any(isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute)
                and isinstance(dec.func.value, ast.Name) and dec.func.value.id == "router"
                for dec in node.decorator_list)
    )
    # Preserves the existing IIS API surface, including governed approver reconciliation and the derived-artifact producer-context read.
    assert route_count == 145
    required = [
        "/assignments", "/assignments/preflight", "/assignments/{assignment_id}/revoke", "/conflicts",
        "/conflicts/{conflict_id}/review", "/planning", "/planning/questions", "/planning/questions/materialize",
        "/planning/hypotheses", "/planning/workplans",
        "/planning/workplans/{version_number}/submit",
        "/planning/workplans/{version_number}/review",
        "/planning/workplans/{version_number}/decision",
        "/authority/approvers/{assignment_id}/authorization/reconcile",
        "/evidence/iec-requests/{request_id}/correlate",
        "/evidence/derived-artifact-context",
    ]
    for suffix in required:
        assert suffix in source
    assert "investigation_center_v2.py" in str(ROUTE)
    assert "require_case_access" in source
    assert 'require_v2_domain_access("iis", "read_only")' in source
    assert "require_v2_investigation_capability(INVESTIGATION_AUTHORITY_DECIDE)" in source
    assert "require_v2_investigation_capability(INVESTIGATION_PLAN_DECIDE)" in source
    assert "X-IIS-Access-Purpose" in source
    materialize_route = source.split('def materialize_case_scope_questions', 1)[1].split('def create_case_question', 1)[0]
    assert "Depends(_IIS_BASE_ACCESS)" in materialize_route
    assert '@router.post("/workspaces/{workspace_id}/investigations/v2/{investigation_id}/status")' in source


def test_approver_reconciliation_uses_service_case_gate_without_duplicate_route_audit():
    source = ROUTE.read_text(encoding="utf-8")
    body = source.split("def reconcile_authority_approver_authorization", 1)[1].split(
        "# ---------------------------------------------------------------------------", 1
    )[0]
    assert "Depends(_IIS_BASE_ACCESS)" in body
    assert "reconcile_approver_case_capabilities(" in body
    assert "_case_access_or_raise(" not in body


def test_conflict_routes_defer_privilege_to_the_case_assignment_policy():
    source = ROUTE.read_text(encoding="utf-8")
    tree = ast.parse(source)
    declaration = _route_function(tree, "declare_case_conflict")
    review = _route_function(tree, "review_case_conflict")

    assert "_IIS_BASE_ACCESS" in _dependency_names(declaration)
    assert "_IIS_BASE_ACCESS" in _dependency_names(review)
    assert "_IIS_CONFLICT_DECLARE" in _dependency_names(declaration)
    assert "_IIS_CONFLICT_REVIEW" in _dependency_names(review)

    # Both route dependencies preserve Authorization V2's fine-grained actor
    # capabilities; the case assignment policy independently checks purpose,
    # clearance, conflict and separation-of-duties.
    assert "_IIS_CONFLICT_DECLARE = _iis_route_access(" in source
    assert "require_v2_investigation_capability(INVESTIGATION_CONFLICT_DECLARE)" in source
    assert "_IIS_CONFLICT_REVIEW = _iis_route_access(" in source
    assert "require_v2_investigation_capability(INVESTIGATION_CONFLICT_REVIEW)" in source
    assert "FEATURE_IIS_INSTITUTIONAL_GOVERNANCE" in source

    declaration_source = ast.get_source_segment(source, declaration)
    review_source = ast.get_source_segment(source, review)
    assert "CaseGovernancePlanningService(db).create_conflict" in declaration_source
    assert "CaseGovernancePlanningService(db).review_conflict" in review_source


def test_iec_response_correlation_route_uses_evidence_coordination_and_parent_access():
    source = ROUTE.read_text(encoding="utf-8")
    tree = ast.parse(source)
    function = _route_function(tree, "correlate_iec_evidence_response")
    dependencies = _dependency_names(function)

    assert "_IIS_BASE_ACCESS" in dependencies
    assert "_IIS_EVIDENCE_COORDINATE" in dependencies

    function_source = ast.get_source_segment(source, function)
    assert "EvidenceCoordinationService(db).correlate_iec_response(" in function_source
    assert '"/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/evidence/iec-requests/{request_id}/correlate"' in source
    assert "_IIS_EVIDENCE_COORDINATE = _iis_route_access(" in source
    assert "_IIS_BASE_ACCESS = _iis_route_access(" in source


def test_single_iis_router_has_145_unique_method_path_operations():
    source = ROUTE.read_text(encoding="utf-8")
    tree = ast.parse(source)
    operations = []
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
            method = decorator.func.attr.upper()
            path = ast.literal_eval(decorator.args[0])
            operations.append((method, path))

    assert len(operations) == 145
    assert len(set(operations)) == 145
