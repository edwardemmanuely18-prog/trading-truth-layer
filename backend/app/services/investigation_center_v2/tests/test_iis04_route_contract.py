import ast
import re
from pathlib import Path

ROUTE = Path(__file__).parents[3] / "api" / "routes" / "investigation_center_v2.py"
SERVICE = Path(__file__).parents[1] / "services" / "evidence_coordination.py"


def _function_node(tree, name):
    matches = [node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name]
    assert len(matches) == 1, f"Expected exactly one function named {name}, found {len(matches)}"
    return matches[0]


def _has_dependency(node, dependency_name):
    defaults = list(node.args.defaults) + [value for value in node.args.kw_defaults if value is not None]
    for default in defaults:
        if (isinstance(default, ast.Call)
                and isinstance(default.func, ast.Name)
                and default.func.id == "Depends"
                and len(default.args) == 1
                and isinstance(default.args[0], ast.Name)
                and default.args[0].id == dependency_name):
            return True
    return False


def test_iis04_adds_evidence_endpoints_to_the_single_iis_router():
    source = ROUTE.read_text(encoding="utf-8")
    tree = ast.parse(source)
    route_count = sum(
        1 for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
        and any(isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute)
                and isinstance(dec.func.value, ast.Name) and dec.func.value.id == "router"
                for dec in node.decorator_list)
    )
    assert route_count >= 48
    for fragment in [
        "/evidence",
        "/evidence/context",
        "/evidence/iec-requests",
        "/evidence/registry-options",
        "/evidence/registry-sources",
        "/evidence/requirements",
        "/evidence/iec-requests",
        "/evidence/iec-requests/{request_id}/submitted",
        "/evidence/iec-requests/{request_id}/reconcile",
        "/evidence/iec-requests/{request_id}/correlate",
        "/evidence/preservation/{preservation_id}/verify",
        "/evidence/derived-artifacts/{request_id}/approve",
        "/evidence/derived-artifact-approval-access",
    ]:
        assert fragment in source
    assert "institutional_investigation_v2" not in source
    assert "search_registry_candidates" in source
    assert "X-IIS-Access-Purpose" in source


def test_evidence_reads_keep_the_existing_read_capability():
    tree = ast.parse(ROUTE.read_text(encoding="utf-8"))
    for name in ("get_case_evidence_matrix", "get_case_evidence_context", "search_case_registry_evidence", "list_case_registry_sources"):
        assert _has_dependency(_function_node(tree, name), "_IIS_EVIDENCE_READ"), name


def test_all_twelve_evidence_mutations_use_case_scoped_service_authorization():
    route_source = ROUTE.read_text(encoding="utf-8")
    route_tree = ast.parse(route_source)
    service_source = SERVICE.read_text(encoding="utf-8")
    service_tree = ast.parse(service_source)

    route_to_service = {
        "create_evidence_requirement": "create_requirement",
        "assess_evidence_requirement": "assess_requirement",
        "link_canonical_registry_evidence": "link_registry_evidence",
        "prepare_iec_evidence_acquisition": "create_iec_acquisition_request",
        "mark_iec_evidence_acquisition_submitted": "mark_iec_submitted",
        "reconcile_iec_evidence_result": "reconcile_iec_result",
        "correlate_iec_evidence_response": "correlate_iec_response",
        "create_evidence_preservation_record": "create_preservation",
        "update_evidence_preservation_status": "update_preservation",
        "verify_evidence_preservation": "update_preservation",
        "create_derived_artifact_registration_request": "create_derived_artifact_request",
        "approve_derived_artifact_registration_request": "approve_derived_artifact_request",
        "reconcile_derived_artifact_registration": "reconcile_derived_artifact_registration",
    }

    for route_name, service_name in route_to_service.items():
        route_node = _function_node(route_tree, route_name)
        assert _has_dependency(route_node, "_IIS_BASE_ACCESS"), route_name
        route_body = ast.get_source_segment(route_source, route_node)
        assert f".{service_name}(" in route_body, route_name

    # Every service operation keeps its explicit case-action authorization.
    expected_actions = {
        "create_requirement": {"MANAGE_EVIDENCE"},
        "assess_requirement": {"MANAGE_EVIDENCE"},
        "link_registry_evidence": {"LINK_EVIDENCE"},
        "create_iec_acquisition_request": {"COORDINATE_EVIDENCE"},
        "mark_iec_submitted": {"COORDINATE_EVIDENCE"},
        "reconcile_iec_result": {"COORDINATE_EVIDENCE"},
        "create_preservation": {"PRESERVE_EVIDENCE"},
        "create_derived_artifact_request": {"MANAGE_DERIVED_EVIDENCE"},
        "approve_derived_artifact_request": {"APPROVE_DERIVED_EVIDENCE"},
        "reconcile_derived_artifact_registration": {"COORDINATE_EVIDENCE"},
    }
    for method_name, actions in expected_actions.items():
        method = _function_node(service_tree, method_name)
        method_source = ast.get_source_segment(service_source, method)
        for action in actions:
            assert f'action="{action}"' in method_source, (method_name, action)

    correlation_source = ast.get_source_segment(service_source, _function_node(service_tree, "correlate_iec_response"))
    assert "reconcile_iec_result(" in correlation_source
    assert "auto_correlate=True" in correlation_source
    update_source = ast.get_source_segment(service_source, _function_node(service_tree, "update_preservation"))
    assert 'action = "VERIFY_PRESERVATION" if target_status == "VERIFIED" else "PRESERVE_EVIDENCE"' in update_source
    assert "require_case_access(" in service_source


def test_registry_search_supports_server_side_type_exclusion():
    source = ROUTE.read_text(encoding="utf-8")
    assert "exclude_evidence_type: str | None = Query" in source
    assert "exclude_evidence_type=exclude_evidence_type" in source


def test_iis04_automated_correlation_is_bound_to_iec_v11_and_registry_identity():
    source = SERVICE.read_text(encoding="utf-8")
    tree = ast.parse(source)
    correlate = ast.get_source_segment(source, _function_node(tree, "correlate_iec_response"))
    reconcile = ast.get_source_segment(source, _function_node(tree, "reconcile_iec_result"))
    assert "auto_correlate=True" in correlate
    assert "validate_general_acquisition_response_identity" in reconcile
    assert "iec_request_body_json" in reconcile
    assert "client_idempotency_key" in reconcile
    assert "self.registry.get_identity(workspace_id=workspace_id" in reconcile
    assert "require_registry_lifecycle_linkable(identity.lifecycle)" in reconcile
    assert 'event_type="IEC_EVIDENCE_REQUEST_SUBMITTED"' in reconcile
    assert 'event_type="IEC_EVIDENCE_RESULT_RECONCILED"' in reconcile
    assert '"response_contract_version": payload.get("contract_version")' in reconcile


def test_iis04_prepared_request_projection_returns_the_persisted_iec_token_envelope():
    repository = Path(__file__).parents[1] / "repositories" / "evidence_repository.py"
    source = repository.read_text(encoding="utf-8")
    matrix_start = source.index("def list_matrix(")
    request_start = source.index("SELECT acquisition_request_id", matrix_start)
    request_end = source.index("FROM ttl_iis_evidence_acquisition_requests_v2", request_start)
    request_query = source[request_start:request_end]
    assert "iec_request_body_json" in request_query
    assert "idempotency_key" not in request_query


def test_iis04_partial_without_registry_refs_requires_recorded_limitation_or_error():
    route_source = ROUTE.read_text(encoding="utf-8")
    service_source = SERVICE.read_text(encoding="utf-8")
    assert "class IECResponseErrorItem(_StrictRequest)" in route_source
    assert "errors: list[IECResponseErrorItem]" in route_source
    assert 'status == "PARTIAL" and not (refs or metric_refs) and not (limitations or normalized_errors)' in service_source
    assert '"iec_errors": normalized_errors if auto_correlate else []' in service_source


def test_iis04_register_pagination_uses_the_existing_case_authorized_evidence_read_route():
    tree = ast.parse(ROUTE.read_text(encoding="utf-8"))
    route = _function_node(tree, "get_case_evidence_matrix")
    assert _has_dependency(route, "_IIS_EVIDENCE_READ")
    source = ast.get_source_segment(ROUTE.read_text(encoding="utf-8"), route)
    assert "acquisition_page: int | None = Query" in source
    assert 'acquisition_page_size: Literal["10", "25", "50"]' in source
    assert "page_size=int(acquisition_page_size)" in source
    assert "list_iec_acquisition_requests" in source
    assert 'alias="X-IIS-Access-Purpose"' in source

def test_iis04_preservation_update_has_consistent_status_binding_and_case_scoped_lifecycle():
    service_source = SERVICE.read_text(encoding="utf-8")
    service_tree = ast.parse(service_source)

    method = ast.get_source_segment(
        service_source,
        _function_node(service_tree, "update_preservation"),
    )

    # The repeated SQL status parameter must resolve consistently.
    assert method.count("CAST(:status AS text)") == 4
    assert "record_status=CAST(:status AS text)" in method

    # Preserve the permitted lifecycle transitions.
    assert '"REQUESTED": {"RECORDED", "NOT_APPLIED"}' in method
    assert '"RECORDED": {"VERIFIED", "NOT_APPLIED"}' in method
    assert '"VERIFIED": {"RELEASED"}' in method

    # Independent verification must retain separation of duties.
    assert "require_preservation_verifier(" in method
    assert 'created_by=record["created_by_user_id"]' in method
    assert 'verified_by=str(actor_id)' in method

    # Every status update must remain workspace-, case- and record-scoped.
    assert "WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id" in method
    assert "AND preservation_record_id=:preservation_id" in method

    # Preserve transaction and audit-event behaviour.
    assert 'event_type="EVIDENCE_PRESERVATION_STATUS_CHANGED"' in method
    assert "self.db.commit()" in method
    assert "self.db.rollback()" in method

    repository = (
        Path(__file__).parents[1]
        / "repositories"
        / "evidence_repository.py"
    )
    repository_source = repository.read_text(encoding="utf-8")
    repository_tree = ast.parse(repository_source)

    get_method = ast.get_source_segment(
        repository_source,
        _function_node(repository_tree, "get_preservation"),
    )

    assert 'suffix = " FOR UPDATE" if for_update else ""' in get_method
    assert "WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id" in get_method
    assert "AND preservation_record_id=:preservation_id" in get_method


# IIS-UX-01: the active IIS route mapper must preserve structured case-denial details.
def test_iis_route_mapper_preserves_structured_case_access_denial():
    source = ROUTE.read_text(encoding="utf-8")
    tree = ast.parse(source)
    mapper = ast.get_source_segment(source, _function_node(tree, "_raise_http"))
    assert "isinstance(exc, CaseAccessDenied)" in mapper
    assert "detail=exc.to_api_detail()" in mapper


def test_derived_artifact_approval_uses_investigation_scope_and_reviewer_access_request():
    route_source = ROUTE.read_text(encoding="utf-8")
    service_source = SERVICE.read_text(encoding="utf-8")
    route_tree = ast.parse(route_source)
    service_tree = ast.parse(service_source)
    approval = _function_node(route_tree, "approve_derived_artifact_registration_request")
    approval_source = ast.get_source_segment(route_source, approval)
    assert _has_dependency(approval, "_IIS_DERIVED_EVIDENCE_APPROVE")
    assert "_IIS_APPROVE_ACTION" not in approval_source
    assert '_IIS_BASE_ACCESS' in approval_source
    assert '_IIS_DERIVED_EVIDENCE_RESOURCE_BASE' in approval_source
    alias = re.search(r"_IIS_DERIVED_EVIDENCE_APPROVE\s*=([\s\S]*?)\n_IIS_DERIVED_EVIDENCE_REQUEST", route_source)
    assert alias and "require_v2_elevated_permission" in alias.group(1)
    assert 'scope_kind="investigation"' in alias.group(1)
    assert 'resource_kind="investigation"' in alias.group(1)
    assert 'resource_id_parameter="investigation_id"' in alias.group(1)
    request_alias = re.search(r"_IIS_DERIVED_EVIDENCE_REQUEST\s*=([\s\S]*?)\n_IIS_DERIVED_EVIDENCE_RESOURCE_BASE", route_source)
    assert request_alias and "require_v2_domain_access" in request_alias.group(1)
    resource_alias = re.search(r"_IIS_DERIVED_EVIDENCE_RESOURCE_BASE\s*=([\s\S]*?)\n\n# Temporal", route_source)
    assert resource_alias and "require_v2_resource_domain_access" in resource_alias.group(1)
    assert 'resource_id_parameter="investigation_id"' in resource_alias.group(1)

    get_route = _function_node(route_tree, "get_derived_artifact_approval_access_context")
    post_route = _function_node(route_tree, "request_derived_artifact_approval_access")
    assert _has_dependency(get_route, "_IIS_DERIVED_EVIDENCE_REQUEST")
    assert _has_dependency(get_route, "_IIS_DERIVED_EVIDENCE_RESOURCE_BASE")
    assert _has_dependency(post_route, "_IIS_DERIVED_EVIDENCE_REQUEST")
    assert _has_dependency(post_route, "_IIS_DERIVED_EVIDENCE_RESOURCE_BASE")
    assert "effective_access=authorization.effective_access" in ast.get_source_segment(route_source, get_route)
    post_source = ast.get_source_segment(route_source, post_route)
    assert "membership_id=int(authorization.membership.id)" in post_source
    assert "assignment_id=int(authorization.effective_access.assignment_id)" in post_source

    context = _function_node(service_tree, "get_derived_artifact_approval_access_context")
    context_source = ast.get_source_segment(service_source, context)
    assert "case_action_is_permitted" in context_source
    assert 'action="APPROVE_DERIVED_EVIDENCE"' in context_source
    assert 'action="MANAGE_DERIVED_EVIDENCE"' in context_source
    assert "resource_scoped_actions" in context_source
    assert "require_case_access" not in context_source

    request = _function_node(service_tree, "request_derived_artifact_approval_access")
    request_source = ast.get_source_segment(service_source, request)
    assert 'action="APPROVE_DERIVED_EVIDENCE"' in request_source
    assert "WorkspaceAccessScopeAssignment" in request_source
    assert "WorkspaceDomainAccessGrant" in request_source
    assert "WorkspaceElevatedPermissionGrant" in request_source
    assert 'status="pending_approval"' in request_source
    assert 'event_type="DERIVED_ARTIFACT_APPROVAL_ACCESS_REQUESTED"' in request_source
    assert "never stronger" in request_source
    assert "A revoked, suspended or expired IIS base grant is retained" in request_source
    assert "len(workspace_base_rows) != 1" in request_source
    assert "workspace_base_grant.expires_at" in request_source
    assert "workspace_base_scope.expires_at" in request_source
    assert "approval_expires_at" in request_source

    assert "caseActionIsPermitted" not in route_source
    assert "class DerivedArtifactApprovalAccessRequest(_StrictRequest)" in route_source
    assert "reason: str = Field(min_length=16, max_length=4000)" in route_source
