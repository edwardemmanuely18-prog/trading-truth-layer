from __future__ import annotations

import ast
from pathlib import Path


IIS_SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[5]
SERVICE_PATH = IIS_SERVICE_ROOT / "services" / "authority_scope_planning.py"
REPOSITORY_PATH = IIS_SERVICE_ROOT / "repositories" / "authority_repository.py"
AUTHORIZATION_POLICIES_PATH = REPO_ROOT / "backend/app/services/authorization_v2/policies.py"
FRONTEND_PATH = REPO_ROOT / "frontend/src/components/institutional-investigation-v2/authority/AuthorityPlanningWorkbench.tsx"


def _method_source(path: Path, class_name: str, method_name: str) -> str:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            for member in node.body:
                if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)) and member.name == method_name:
                    return ast.get_source_segment(source, member) or ""
    raise AssertionError(f"Method {class_name}.{method_name} was not found in {path}")


def test_auditor_role_derives_authority_decision_capability_without_direct_grant_row():
    policy_source = AUTHORIZATION_POLICIES_PATH.read_text(encoding="utf-8")
    auditor_start = policy_source.index('"auditor": frozenset(')
    auditor_end = policy_source.index('\n    ),', auditor_start)
    auditor_mapping = policy_source[auditor_start:auditor_end]
    reviewer_start = policy_source.index('V2_ROLE_INDEPENDENT_REVIEWER: frozenset(')
    reviewer_end = policy_source.index('\n    ),', reviewer_start)
    reviewer_capabilities = policy_source[reviewer_start:reviewer_end]
    assert "V2_ROLE_INDEPENDENT_REVIEWER" in auditor_mapping
    assert "INVESTIGATION_AUTHORITY_DECIDE" in reviewer_capabilities


def test_approver_assignment_rechecks_active_conflict_and_recusal_states():
    source = _method_source(SERVICE_PATH, "AuthorityScopeService", "_assert_authority_approver_eligible")
    for state in ("DECLARED", "UNDER_REVIEW", "RECUSAL_REQUIRED", "RECUSAL_ACCEPTED"):
        assert state in source
    assert "ttl_iis_case_conflicts_v2" in source
    assert "Authority approver has an active conflict or recusal restriction" in source


def test_approver_assignment_checks_membership_capability_and_separation_of_duties():
    source = _method_source(SERVICE_PATH, "AuthorityScopeService", "_assert_authority_approver_eligible")
    assert "workspace_memberships" in source
    assert "require_member_capability(" in source
    assert "capability=INVESTIGATION_AUTHORITY_READ" in source
    assert "MemberCapabilityAuthorizationError" in source
    assert "CASE_LEAD" in source and "CASE_MANAGER" in source and "REVIEWER" in source
    assert "initiated_by_user_id" in source

    # Authorization V2 resolves the target member's effective assignment under
    # that member's own RLS context and restores the caller's full context.
    member_capability = (REPO_ROOT / "backend/app/services/authorization_v2/member_capability.py").read_text(encoding="utf-8")
    assert "resolve_member_access(db, membership, workspace_id)" in member_capability
    assert "AuthorizationService(" in member_capability
    assert "authorization.require(context, request)" in member_capability
    assert "finally:" in member_capability
    assert "_restore_rls_context(db, original)" in member_capability


def test_submission_revalidates_a_current_active_approver_before_state_transition():
    source = _method_source(SERVICE_PATH, "AuthorityScopeService", "submit_authority_package")
    gate_position = source.index("self._require_active_authority_approver(")
    mandate_position = source.index("self.repo.get_mandate(")
    state_update_position = source.index("UPDATE ttl_iis_mandates_v2")
    assert gate_position < mandate_position < state_update_position
    helper = _method_source(SERVICE_PATH, "AuthorityScopeService", "_require_active_authority_approver")
    assert "role='APPROVER'" in helper
    assert "revoked_at IS NULL" in helper
    assert "expires_at > NOW()" in helper
    assert "workspace_memberships" in helper
    assert "_assert_authority_approver_eligible" in helper


def test_authority_bundle_exposes_persisted_approver_assignment_and_identity():
    source = _method_source(REPOSITORY_PATH, "AuthorityRepository", "get_bundle")
    assert "ttl_iis_case_access_v2" in source
    assert "a.role='APPROVER'" in source
    assert "workspace_memberships" in source
    assert "display_name" in source
    assert "email" in source
    assert "assignment_status" in source
    assert '"authority_approvers"' in source


def test_frontend_shows_server_backed_approver_register_and_gates_submission():
    source = FRONTEND_PATH.read_text(encoding="utf-8")
    assert "Independent authority approver register" in source
    assert "bundle?.authority_approvers" in source
    assert "disabled={busy || !hasActiveAuthorityApprover || !designatedApproverAssignmentId" in source
    assert "assignAuthorityApprover(apiContext" in source
    assert "response.authority_approver_assignment" in source
    assert "The persistent register has been refreshed" in source


def test_revocation_endpoint_uses_existing_router_and_case_manage_access():
    route_path = REPO_ROOT / "backend/app/api/routes/investigation_center_v2.py"
    source = route_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    route = next(
        node for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == "revoke_authority_approver"
    )
    route_source = ast.get_source_segment(source, route) or ""
    assert '@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/authority/approvers/{assignment_id}/revoke")' in source
    # The route establishes the IIS parent/actor context; the authoritative
    # case policy enforces MANAGE_CASE and its Institutional Governance feature.
    assert "Depends(_IIS_BASE_ACCESS)" in route_source
    assert '_case_access_or_raise(' in route_source
    assert 'action="MANAGE_CASE"' in route_source
    commercial = (REPO_ROOT / "backend/app/services/investigation_center_v2/commercial_access.py").read_text(encoding="utf-8")
    assert '"MANAGE_CASE"' in commercial.split("_INSTITUTIONAL_GOVERNANCE_ACTIONS", 1)[1]
    assert "FEATURE_IIS_INSTITUTIONAL_GOVERNANCE" in commercial
    assert "revocation_reason=payload.revocation_reason" in route_source
    assert "revoked_by_user_id=_actor_id(authorization)" in route_source
    assert "AuthorityApproverRevokeRequest" in source


def test_revocation_preserves_assignment_and_appends_reason_to_case_event_ledger():
    source = _method_source(SERVICE_PATH, "AuthorityScopeService", "revoke_authority_approver")
    assert "FOR UPDATE" in source
    assert "revocation_reason must contain between 16 and 2000 characters" in source
    assert "SET revoked_at=NOW(), revoked_by_user_id=:actor_id" in source
    assert "AUTHORITY_APPROVER_REVOKED" in source
    assert '"revocation_reason": reason' in source
    assert '"assignment_preserved": True' in source
    assert "self.db.delete" not in source


def test_submitted_package_cannot_lose_its_last_eligible_active_approver():
    source = _method_source(SERVICE_PATH, "AuthorityScopeService", "revoke_authority_approver")
    assert "latest_mandate" in source
    assert '== "SUBMITTED"' in source
    assert "created_by_user_id" in source and "submitted_by_user_id" in source
    assert "assignment_id<>:assignment_id" in source
    assert "assignment_allows(candidate_data, case, \"APPROVE\")" in source
    assert "_assert_authority_approver_eligible" in source
    assert "at least one other eligible active independent approver" in source


def test_authority_register_reads_revocation_metadata_from_existing_case_event_ledger():
    source = _method_source(REPOSITORY_PATH, "AuthorityRepository", "get_bundle")
    assert "ttl_investigation_events_v2" in source
    assert "AUTHORITY_APPROVER_REVOKED" in source
    assert "revocation_reason" in source
    assert "revocation_event_hash" in source
    assert "revocation_event_at" in source
    assert '"authority_approvers": approver_records' in source


def test_decision_actor_is_matched_to_active_case_approver_and_revalidated_on_submission():
    projection = _method_source(SERVICE_PATH, "AuthorityScopeService", "_decision_actor_projection")
    enforcement = _method_source(SERVICE_PATH, "AuthorityScopeService", "_require_authenticated_authority_approver")
    decision = _method_source(SERVICE_PATH, "AuthorityScopeService", "decide_authority_package")
    assert "authenticated_user_id" in projection
    assert "principal_id=:actor_id" in projection
    assert "role='APPROVER'" in projection
    assert "eligible_for_decision" in projection
    assert "assignment_allows(assignment_data, case, \"APPROVE\")" in projection
    assert "FOR UPDATE" in enforcement
    assert "Authorization V2" in enforcement or "_assert_authority_approver_eligible" in enforcement
    assert decision.index("_require_authenticated_authority_approver(") < decision.index("self.repo.get_mandate(")


def test_frontend_exposes_revocation_reason_and_server_matched_decision_actor_without_selector():
    source = FRONTEND_PATH.read_text(encoding="utf-8")
    api_source = (REPO_ROOT / "frontend/src/lib/institutional-investigation-v2-api.ts").read_text(encoding="utf-8")
    assert "Revoke approver" in source
    assert "Mandatory revocation reason" in source
    assert "revocation_reason" in source
    assert "decisionActor.authenticated_user_id" in source
    assert "decisionActorEligible" in source
    assert "!decisionActorEligible" in source
    assert "Select approver for this package" in source
    assert "Designated package approver" in source
    assert "designateAuthorityApprover" in api_source
    assert "revokeAuthorityApprover" in api_source


def test_initial_submission_requires_a_designated_assignment_and_reason():
    source = _method_source(SERVICE_PATH, "AuthorityScopeService", "submit_authority_package")
    assert "designated_approver_assignment_id" in source
    assert "designation_reason" in source
    assert "_resolve_eligible_designated_assignment(" in source
    assert "AUTHORITY_APPROVER_DESIGNATED" in source
    assert source.index("_resolve_eligible_designated_assignment(") < source.index("UPDATE ttl_iis_mandates_v2")


def test_designation_is_package_version_bound_and_reassignment_is_append_only():
    service = SERVICE_PATH.read_text(encoding="utf-8")
    method = _method_source(SERVICE_PATH, "AuthorityScopeService", "designate_authority_approver")
    assert 'case.get("authority_status") != "SUBMITTED"' in method
    assert 'scope.get("mandate_id") != mandate.get("mandate_id")' in method
    assert "AUTHORITY_APPROVER_REASSIGNED" in method
    assert "previous_assignment_id" in method
    assert "append_event(" in method
    assert "UPDATE ttl_iis_case_access_v2" not in method
    assert "DELETE FROM ttl_investigation_events_v2" not in service


def test_designation_endpoint_uses_existing_authority_router_and_manage_case_access():
    source = (REPO_ROOT / "backend/app/api/routes/investigation_center_v2.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    route = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "designate_authority_approver")
    route_source = ast.get_source_segment(source, route) or ""
    assert '@router.post("/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/authority/approvers/designation")' in source
    assert "Depends(_IIS_BASE_ACCESS)" in route_source
    assert "_case_access_or_raise(" in route_source
    assert 'action="MANAGE_CASE"' in route_source
    assert "designated_by_user_id=_actor_id(authorization)" in route_source


def test_only_exact_designated_assignment_user_can_decide_package():
    enforcement = _method_source(SERVICE_PATH, "AuthorityScopeService", "_require_authenticated_authority_approver")
    decision = _method_source(SERVICE_PATH, "AuthorityScopeService", "decide_authority_package")
    assert "AUTHORITY_APPROVER_DESIGNATED" in SERVICE_PATH.read_text(encoding="utf-8")
    assert 'payload.get("scope_version")' in enforcement
    assert 'designated_user_id != str(actor_user_id)' in enforcement
    assert 'assignment_id=:assignment_id' in enforcement
    assert "FOR UPDATE" in enforcement
    assert decision.index("_require_authenticated_authority_approver(") < decision.index("self.repo.get_mandate(")


def test_designation_options_exclude_initiator_package_author_submitter_and_designator():
    source = _method_source(SERVICE_PATH, "AuthorityScopeService", "_eligible_authority_approver_options")
    assert 'case.get("initiated_by_user_id")' in source
    assert 'mandate.get("created_by_user_id")' in source
    assert 'mandate.get("submitted_by_user_id")' in source
    assert 'actor_id or ""' in source
    assert 'assignment_status' in source and '"ACTIVE"' in source


def test_frontend_allows_initial_selection_and_submitted_package_reassignment():
    source = FRONTEND_PATH.read_text(encoding="utf-8")
    api_source = (REPO_ROOT / "frontend/src/lib/institutional-investigation-v2-api.ts").read_text(encoding="utf-8")
    assert "Select an eligible approver" in source
    assert "Submit mandate and designate approver" in source
    assert "Confirm approver reassignment" in source
    assert "designation_reason" in source
    assert "authority/approvers/designation" in api_source
    assert "AUTHORITY_APPROVER_REASSIGNED" in _method_source(SERVICE_PATH, "AuthorityScopeService", "designate_authority_approver")


def test_authority_bundle_returns_current_designation_and_event_provenance():
    source = _method_source(REPOSITORY_PATH, "AuthorityRepository", "get_bundle")
    for token in (
        "ttl_investigation_events_v2",
        "AUTHORITY_APPROVER_DESIGNATED",
        "AUTHORITY_APPROVER_REASSIGNED",
        "designation_event_hash",
        "designation_event_at",
        "previous_assignment_id",
        '"designated_approver": designated_approver',
    ):
        assert token in source


def test_submission_contract_requires_selected_assignment_and_designation_reason():
    route_source = (REPO_ROOT / "backend/app/api/routes/investigation_center_v2.py").read_text(encoding="utf-8")
    tree = ast.parse(route_source)
    request = next(node for node in ast.walk(tree) if isinstance(node, ast.ClassDef) and node.name == "AuthorityPackageSubmitRequest")
    request_source = ast.get_source_segment(route_source, request) or ""
    assert "designated_approver_assignment_id" in request_source
    assert "designation_reason" in request_source
    api_source = (REPO_ROOT / "frontend/src/lib/institutional-investigation-v2-api.ts").read_text(encoding="utf-8")
    submit = api_source[api_source.index("async submitAuthorityPackage("):api_source.index("async designateAuthorityApprover(")]
    assert "designated_approver_assignment_id" in submit
    assert "validateOpaqueId" in submit
    assert "validateRecordVersion" in submit
