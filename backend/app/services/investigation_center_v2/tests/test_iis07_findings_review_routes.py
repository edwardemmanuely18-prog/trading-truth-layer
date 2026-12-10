from __future__ import annotations

import ast
from pathlib import Path


def _repo_root() -> Path:
    here = Path(__file__).resolve()
    return next(parent for parent in here.parents if (parent / "api" / "routes" / "investigation_center_v2.py").exists())


def _router_source() -> str:
    return (_repo_root() / "api" / "routes" / "investigation_center_v2.py").read_text(encoding="utf-8")


def _routes() -> list[tuple[str, str, ast.FunctionDef | ast.AsyncFunctionDef]]:
    tree = ast.parse(_router_source())
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
                continue
            if not isinstance(decorator.func.value, ast.Name) or decorator.func.value.id != "router":
                continue
            if decorator.func.attr.lower() not in {"get", "post", "put", "patch", "delete"}:
                continue
            path = decorator.args[0].value if decorator.args and isinstance(decorator.args[0], ast.Constant) else ""
            found.append((decorator.func.attr.upper(), path, node))
    return found


def test_single_iis_router_has_exactly_155_unique_registered_operations() -> None:
    routes = _routes()
    registered = [(method, path) for method, path, _node in routes]
    assert len(routes) == 155
    assert len(set(registered)) == 155


def test_all_18_findings_conclusion_and_review_operations_are_registered() -> None:
    routes = _routes()
    paths = {(method, path) for method, path, _node in routes}
    base = "/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}"
    expected = {
        ("GET", f"{base}/findings"),
        ("POST", f"{base}/findings"),
        ("GET", f"{base}/findings/{{finding_id}}"),
        ("POST", f"{base}/findings/{{finding_id}}/submit"),
        ("POST", f"{base}/findings/{{finding_id}}/revisions"),
        ("POST", f"{base}/findings/{{finding_id}}/supersede"),
        ("GET", f"{base}/conclusions"),
        ("POST", f"{base}/conclusions"),
        ("GET", f"{base}/conclusions/{{conclusion_id}}"),
        ("POST", f"{base}/conclusions/{{conclusion_id}}/submit"),
        ("POST", f"{base}/conclusions/{{conclusion_id}}/revisions"),
        ("POST", f"{base}/conclusions/{{conclusion_id}}/supersede"),
        ("POST", f"{base}/findings/{{finding_id}}/versions/{{finding_version}}/review"),
        ("POST", f"{base}/conclusions/{{conclusion_id}}/versions/{{conclusion_version}}/review"),
        ("POST", f"{base}/findings/{{finding_id}}/versions/{{finding_version}}/decision"),
        ("POST", f"{base}/conclusions/{{conclusion_id}}/versions/{{conclusion_version}}/decision"),
        ("GET", f"{base}/findings/{{finding_id}}/versions/{{finding_version}}/review-history"),
        ("GET", f"{base}/conclusions/{{conclusion_id}}/versions/{{conclusion_version}}/review-history"),
    }
    actual = {(method, path) for method, path, _node in routes if "/findings" in path or "/conclusions" in path}
    assert actual == expected
    assert len(actual) == 18


def test_findings_routes_use_existing_analysis_capability_dependencies_and_audit_purpose() -> None:
    source = _router_source()
    assert "_IIS_ANALYSIS_READ = _iis_route_access(" in source
    assert "_IIS_ANALYSIS_MANAGE = _iis_route_access(" in source
    assert "_IIS_ANALYSIS_REVIEW = _iis_route_access(" in source
    assert "require_v2_capability(INVESTIGATION_ANALYSIS_READ)" in source
    assert "require_v2_capability(INVESTIGATION_ANALYSIS_MANAGE)" in source
    assert "require_v2_capability(INVESTIGATION_ANALYSIS_REVIEW)" in source
    assert "FEATURE_IIS_ADVANCED_ANALYSIS" in source
    for _method, path, node in _routes():
        if "/findings" not in path and "/conclusions" not in path:
            continue
        body = ast.get_source_segment(source, node) or ""
        assert "X-IIS-Access-Purpose" in body
        if path.endswith("/decision"):
            assert "Depends(_IIS_FINDING_APPROVAL_ACCESS)" in body
        else:
            assert "Depends(_IIS_ANALYSIS_" in body
        assert "_actor_id(authorization)" in body


def test_final_decision_still_flows_through_existing_service_approve_policy() -> None:
    root = _repo_root()
    service = (root / "services" / "investigation_center_v2" / "services" / "finding_review.py").read_text(encoding="utf-8")
    assert 'operation="APPROVE"' in service
    assert "require_approver_assignment" in service
    assert "validate_approver_separation" in service
    assert "validate_reviewer_separation" in service


def test_domain_errors_are_mapped_to_conflict_and_validation_responses() -> None:
    source = _router_source()
    for name in ("FindingServiceConflict", "FindingReviewServiceConflict",
                 "FindingServiceValidationError", "FindingReviewServiceValidationError"):
        assert name in source

def test_finding_and_conclusion_approval_routes_use_case_scoped_approver_access():
    source = _router_source()
    tree = ast.parse(source)
    functions = {
        node.name: node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
    }

    for name in ("decide_iis_finding", "decide_iis_conclusion"):
        node = functions[name]
        body = ast.get_source_segment(source, node) or ""
        assert "Depends(_IIS_FINDING_APPROVAL_ACCESS)" in body
        assert "_IIS_ANALYSIS_REVIEW" not in body
        assert "_IIS_APPROVE_ACTION" not in body

    for name in ("review_iis_finding", "review_iis_conclusion"):
        node = functions[name]
        body = ast.get_source_segment(source, node) or ""
        assert "Depends(_IIS_ANALYSIS_REVIEW)" in body
        assert "_IIS_FINDING_APPROVAL_ACCESS" not in body

    dependency = source.split("_IIS_FINDING_APPROVAL_ACCESS = _iis_route_access(", 1)[1].split("\n)", 1)[0]
    assert 'require_v2_domain_access("iis", "read_only")' in dependency
    assert "FEATURE_IIS_ADVANCED_ANALYSIS" in dependency
    assert "FEATURE_IIS_CASE_REVIEW" in dependency


def test_finding_and_conclusion_register_reads_use_case_read_not_analysis_review():
    root = _repo_root()
    service = (root / "services" / "investigation_center_v2" / "services" / "findings_conclusions.py").read_text(encoding="utf-8")
    tree = ast.parse(service)
    methods = {
        node.name: node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
    }
    for name in ("get_finding", "list_findings", "get_conclusion", "list_conclusions"):
        body = ast.get_source_segment(service, methods[name]) or ""
        assert 'action="READ"' in body
        assert 'action="READ_ANALYSIS"' not in body

    access_policy = (root / "services" / "investigation_center_v2" / "policies" / "access_policy.py").read_text(encoding="utf-8")
    approver = access_policy.split('"APPROVER": frozenset({', 1)[1].split("}),", 1)[0]
    assert '"READ"' in approver and '"APPROVE"' in approver
    assert '"READ_ANALYSIS"' not in approver and '"REVIEW_ANALYSIS"' not in approver




def test_case_event_reference_read_uses_case_read_boundary_not_analysis_review():
    source = _router_source()
    tree = ast.parse(source)
    functions = {
        node.name: node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
    }
    route = ast.get_source_segment(source, functions["list_iis_case_events"]) or ""
    assert "Depends(_IIS_FINDING_APPROVAL_ACCESS)" in route
    assert "Depends(_IIS_ANALYSIS_READ)" not in route
    assert "Depends(_IIS_ANALYSIS_REVIEW)" not in route

    root = _repo_root()
    service = (root / "services" / "investigation_center_v2" / "services" / "findings_conclusions.py").read_text(encoding="utf-8")
    methods = {
        node.name: node for node in ast.walk(ast.parse(service))
        if isinstance(node, ast.FunctionDef)
    }
    body = ast.get_source_segment(service, methods["list_case_events"]) or ""
    assert 'action="READ"' in body
    assert 'action="READ_ANALYSIS"' not in body

    # Independent analysis review remains a separate reviewer-only route.
    assert "Depends(_IIS_ANALYSIS_REVIEW)" in (ast.get_source_segment(source, functions["review_iis_finding"]) or "")
