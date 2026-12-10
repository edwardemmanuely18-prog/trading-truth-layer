"""Phase 1A/1B regression contracts for founder authority and Members V2.

These tests intentionally inspect the registered V2 source contract without
requiring a live Neon database. Existing domain/service integration suites
must still run in the complete application checkout after overlay installation.
"""
from __future__ import annotations

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
APP = BACKEND / "app"


def _tree(relative: str) -> ast.Module:
    return ast.parse((APP / relative).read_text(encoding="utf-8"))


def _function(tree: ast.Module, name: str) -> ast.FunctionDef:
    return next(
        node for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name
    )


def _text(node: ast.AST) -> str:
    return ast.unparse(node)


def _catalog() -> dict[str, set[str]]:
    tree = _tree("services/administration_v2/access_catalog.py")
    node = next(
        item for item in ast.walk(tree)
        if isinstance(item, ast.AnnAssign)
        and isinstance(item.target, ast.Name)
        and item.target.id == "ELEVATED_PERMISSION_DOMAIN_ACTIONS"
    )
    result: dict[str, set[str]] = {}
    for key, value in zip(node.value.keys, node.value.values):
        domain = ast.literal_eval(key)
        actions = ast.literal_eval(value.args[0])
        result[domain] = set(actions)
    return result


def test_elevated_action_matrix_is_explicit_and_complete():
    matrix = _catalog()
    assert set(matrix) == {
        "dashboard", "evidence_acquisition", "evidence_registry",
        "claim_operations", "market_environment", "trust_intelligence",
        "iis", "public_trust_layer", "administration",
    }
    all_actions = set().union(*matrix.values())
    assert all_actions == {"approve", "publish", "lock", "export", "administer"}
    assert "approve" not in matrix["trust_intelligence"]
    assert "administer" not in matrix["dashboard"]
    assert "publish" in matrix["claim_operations"]
    # Administration authority must not mint an unrelated Billing V2 action.
    resolver = _text(_tree("services/authorization_v2/member_access_resolver.py"))
    assert '("administration", "administer")' not in resolver


def test_founder_bootstrap_is_one_time_and_never_retires_assignment_18():
    tree = _tree("api/routes/members_v2.py")
    bootstrap = _text(_function(tree, "bootstrap_workspace_founder_authority_v2"))
    assert "WORKSPACE_OWNER_BASELINE_CODE" in bootstrap
    assert "assignment_version" in bootstrap
    assert "ELEVATED_PERMISSION_DOMAIN_ACTIONS" in bootstrap
    assert "permission_manifest_sha256" in bootstrap
    assert "founder_bootstrap_id" in bootstrap
    assert "with_for_update" in bootstrap
    assert "retire_assignment(" not in bootstrap
    assert "WorkspaceFounderBootstrap" in bootstrap
    # Assignment 18 is protected on the ordinary access/lifecycle routes.
    for name in ("update_workspace_member_lifecycle_v2", "revoke_workspace_member_v2", "replace_workspace_member_access_v2"):
        source = _text(_function(tree, name))
        assert "_ADMINISTER_MEMBERS" in source
        if name == "replace_workspace_member_access_v2":
            assert "WORKSPACE_OWNER_BASELINE_CODE" in source
        else:
            assert "_protect_owner_baseline" in source
    assert "_ADMINISTER_MEMBERS" in _text(_function(tree, "update_workspace_member_identity_v2"))


def test_normal_elevated_approval_keeps_independent_approver_rule():
    resolver = _text(_tree("services/authorization_v2/member_access_resolver.py"))
    assert "int(approved_by) != int(requested_by)" in resolver
    assert "int(granted_by) == int(approved_by)" in resolver
    assert "int(decided_by) == int(approved_by)" in resolver
    assert "_bootstrap_manifest_contains" in resolver
    assert "int(getattr(bootstrap, 'workspace_id', 0) or 0) == int(workspace_id)" in resolver
    assert "int(getattr(bootstrap, 'assignment_version', 0) or 0) == int(getattr(assignment, 'assignment_version', 0) or 0)" in resolver


def test_resource_scope_is_exact_and_can_override_workspace_access():
    deps = _text(_tree("api/authorization_v2_deps.py"))
    assert "exact_key = (" in deps
    assert "exact_level = access.effective_access.resource_domain_access.get(exact_key)" in deps
    assert "exact_level if exact_level is not None else" in deps
    resolver = _text(_tree("services/authorization_v2/member_access_resolver.py"))
    assert "distinct = set(levels)" in resolver
    assert "resource_domain_access[resource_key] =" in resolver
    assert "no_access" in resolver
    assert "resource_scoped_actions.add" in resolver


def test_role_mutations_require_administer_and_approvals_require_approve():
    tree = _tree("api/routes/roles_v2.py")
    for name in (
        "create_workspace_access_profile", "create_workspace_access_profile_version",
        "publish_workspace_access_profile_version", "retire_workspace_access_profile_version",
        "archive_workspace_access_profile", "apply_access_profile_to_member",
        "approve_workspace_elevated_permission", "reject_workspace_elevated_permission",
        "revoke_workspace_elevated_permission",
    ):
        assert "_ADMINISTER_ROLES" in _text(_function(tree, name))
    for name in ("approve_workspace_elevated_permission", "reject_workspace_elevated_permission"):
        assert "_APPROVE_ADMIN_ELEVATED" in _text(_function(tree, name))
    decision_source = _text(_function(tree, "approve_workspace_elevated_permission"))
    assert "grant.requested_by_user_id" in decision_source
    assert "access.user_id" in decision_source


def test_claim_lifecycle_requires_base_resource_and_action_permissions():
    tree = _tree("api/routes/claim_operations_v2.py")
    for name, action in (
        ("verify_ucs_claim", "_CLAIM_APPROVE_ACTION"),
        ("publish_ucs_claim", "_CLAIM_PUBLISH_ACTION"),
        ("lock_ucs_claim", "_CLAIM_LOCK_ACTION"),
    ):
        source = _text(_function(tree, name))
        assert "_MANAGE_CLAIM_OPERATIONS_ACCESS" in source
        assert "_CLAIM_RESOURCE_OPERATING_ACCESS" in source
        assert action in source
    lifecycle = _text(_function(tree, "start_ucs_claim_lifecycle_async"))
    assert "elevated_action" in lifecycle
    assert "verify" in lifecycle and "approve" in lifecycle and "publish" in lifecycle and "lock" in lifecycle


def test_iis_decisions_admin_and_export_keep_existing_case_controls():
    tree = _tree("api/routes/investigation_center_v2.py")

    def _call_name(call: ast.Call) -> str | None:
        if isinstance(call.func, ast.Name):
            return call.func.id
        if isinstance(call.func, ast.Attribute):
            return call.func.attr
        return None

    def _has_call_action(function_node: ast.AST, call_name: str, expected_action: str) -> bool:
        for node in ast.walk(function_node):
            if not isinstance(node, ast.Call) or _call_name(node) != call_name:
                continue
            for keyword in node.keywords:
                if (
                    keyword.arg == "action"
                    and isinstance(keyword.value, ast.Constant)
                    and keyword.value.value == expected_action
                ):
                    return True
        return False

    def _has_recommendation_gate(function_node: ast.AST) -> bool:
        for node in ast.walk(function_node):
            if not isinstance(node, ast.Compare) or not any(isinstance(op, ast.NotEq) for op in node.ops):
                continue
            left = node.left
            if not (
                isinstance(left, ast.Subscript)
                and isinstance(left.value, ast.Name)
                and left.value.id == "review"
                and isinstance(left.slice, ast.Constant)
                and left.slice.value == "review_decision"
            ):
                continue
            if any(isinstance(item, ast.Constant) and item.value == "RECOMMEND" for item in node.comparators):
                return True
        return False

    # These decisions use investigation-scoped Authorization V2 capabilities,
    # base IIS access, and case-level APPROVE/SoD controls. They must not gain
    # the separate workspace-wide IIS approve dependency.
    case_scoped_decisions = {
        "decide_authority_package": "_IIS_AUTHORITY_DECIDE",
        "decide_scope_amendment": "_IIS_AUTHORITY_DECIDE",
        "decide_case_workplan": "_IIS_PLAN_DECIDE",
    }
    for name, capability in case_scoped_decisions.items():
        source = _text(_function(tree, name))
        assert f"Depends({capability})" in source, name
        assert "Depends(_IIS_BASE_ACCESS)" in source, name
        assert "_IIS_APPROVE_ACTION" not in source, name

    # AST inspection checks the actual keyword value and is independent of
    # ast.unparse() choosing single or double quotes for string constants.
    for name in ("decide_authority_package", "decide_scope_amendment"):
        function_node = _function(tree, name)
        source = _text(function_node)
        assert "_case_access_or_raise" in source, name
        assert _has_call_action(function_node, "_case_access_or_raise", "APPROVE"), name

    workplan = _text(_function(tree, "decide_case_workplan"))
    assert "CaseGovernancePlanningService(db).decide_workplan" in workplan
    planning_path = (
        BACKEND / "app" / "services" / "investigation_center_v2" / "services" / "case_governance_planning.py"
    )
    planning_tree = ast.parse(planning_path.read_text(encoding="utf-8"))
    workplan_gate = _function(planning_tree, "decide_workplan")
    assert _has_call_action(workplan_gate, "_require_access", "APPROVE")
    assert _has_recommendation_gate(workplan_gate)
    assert "validate_approver_independence" in _text(workplan_gate)

    # These seven operations retain their separate workspace-level IIS approve
    # control alongside operation-specific Authorization V2 dependencies.
    workspace_approve_handlers = (
        "approve_derived_artifact_registration_request",
        "approve_iis_investigation_report_version",
        "decide_iis_investigation_report_distribution",
        "decide_iis_case_closure",
        "decide_iis_case_reopening",
        "decide_iis_finding",
        "decide_iis_conclusion",
    )
    for name in workspace_approve_handlers:
        source = _text(_function(tree, name))
        assert "Depends(_IIS_APPROVE_ACTION)" in source, name

    # Authority approver administration keeps IIS administer. Assignment,
    # designation and revocation also require case MANAGE_CASE. Reconciliation
    # delegates its authoritative case guard to AuthorityScopeService.
    admin_handlers = (
        "assign_authority_approver",
        "designate_authority_approver",
        "revoke_authority_approver",
        "reconcile_authority_approver_authorization",
    )
    for name in admin_handlers:
        source = _text(_function(tree, name))
        assert "Depends(_IIS_ADMINISTER_ACTION)" in source, name
        assert "Depends(_IIS_BASE_ACCESS)" in source, name

    for name in ("assign_authority_approver", "designate_authority_approver", "revoke_authority_approver"):
        function_node = _function(tree, name)
        source = _text(function_node)
        assert "_case_access_or_raise" in source, name
        assert _has_call_action(function_node, "_case_access_or_raise", "MANAGE_CASE"), name

    reconcile = _text(_function(tree, "reconcile_authority_approver_authorization"))
    assert "reconcile_approver_case_capabilities(" in reconcile
    assert "_case_access_or_raise" not in reconcile

    # Report artifact download requires both report-read and explicit export.
    download = _text(_function(tree, "download_iis_investigation_report_artifact"))
    assert "_IIS_EXPORT_ACTION" in download
    assert "_IIS_REPORT_READ" in download
    assert "ReportAssemblyService(db).read_artifact" in download

def test_legacy_role_adapter_is_iean_only_and_fail_closed_for_inactive_memberships():
    adapter = (APP / "services/authorization_v2/legacy_adapter.py").read_text(encoding="utf-8")
    assert "capabilities_for_responsibilities(responsibilities).intersection(iean_capability_allowlist)" in adapter
    iean = (APP / "services/administration_v2/iean/authorization_service.py").read_text(encoding="utf-8")
    assert "membership_status" in iean
    assert "Inactive workspace memberships cannot authorize IEAN operations" in iean


def test_founder_sql_policy_pins_the_same_catalog_manifest_and_assignment_scope():
    import hashlib
    import json

    matrix = _catalog()
    manifest = [
        {"domain": domain, "action": action}
        for domain in sorted(matrix)
        for action in sorted(matrix[domain])
    ]
    canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    sql = (BACKEND / "sql/phase1ab/01_apply_founder_bootstrap_v2.sql").read_text(encoding="utf-8")
    assert canonical in sql
    assert digest in sql
    assert "count(DISTINCT g.domain_key) = 9" in sql
    assert "count(DISTINCT s.domain_key) = 9" in sql
    assert "permission_manifest_json =" in sql
    assert "workspace_founder_bootstraps_v2" in sql


def test_legacy_v2_role_helpers_resolve_effective_domain_authority_not_role_labels():
    adapter = (APP / "api/v2_workspace_access.py").read_text(encoding="utf-8")
    assert '"evidence_acquisition", "operating"' in adapter
    assert "ADMIN_AUDIT_READ not in access.effective_access.capabilities" in adapter
    assert "access.membership.role" not in adapter
    assert 'role in {"owner", "operator"}' not in adapter


def test_members_and_roles_frontend_use_effective_v2_authority():
    members = (BACKEND.parent / "frontend/src/app/workspace/[workspaceId]/members/page.tsx").read_text(encoding="utf-8")
    roles = (BACKEND.parent / "frontend/src/app/workspace/[workspaceId]/roles/page.tsx").read_text(encoding="utf-8")
    for source in (members, roles):
        assert "getWorkspaceAuthorizationV2" in source
        assert 'domain === "administration" && action === "administer"' in source
    assert 'action === "approve"' in roles
    assert "canApproveElevated" in roles

def test_local_api_reconciliation_preserves_temporal_contract_and_exposes_founder_endpoints():
    api_source = (BACKEND.parent / "frontend/src/lib/api.ts").read_text(encoding="utf-8")
    members = (BACKEND.parent / "frontend/src/app/workspace/[workspaceId]/members/page.tsx").read_text(encoding="utf-8")
    roles = (BACKEND.parent / "frontend/src/app/workspace/[workspaceId]/roles/page.tsx").read_text(encoding="utf-8")

    # Existing temporal provenance and import-timezone work must survive the API merge.
    for contract in (
        "TemporalEventProvenance", "ImportBatchTemporalBasis",
        "opened_at_temporal", "closed_at_temporal", "temporal_provenance_status",
        "source_timezone", "previewImportFile", "importTradesCsv",
    ):
        assert contract in api_source

    # The frontend routes must call the exact methods exposed by the reconciled API client.
    for method in (
        "getWorkspaceAuthorizationV2", "getFounderBootstrapStatusV2",
        "bootstrapFounderAuthorityV2",
    ):
        assert method in api_source
    for method in (
        "getWorkspaceAuthorizationV2", "getFounderBootstrapStatusV2",
        "bootstrapFounderAuthorityV2",
    ):
        assert method in members
    assert "getWorkspaceAuthorizationV2" in roles


def test_frontend_elevated_action_matrix_matches_backend_catalog():
    import re

    frontend = (BACKEND.parent / "frontend/src/components/administration-access-v2/shared/elevatedPermissions.ts").read_text(encoding="utf-8")
    block = frontend.split("export const ELEVATED_PERMISSION_DOMAIN_ACTIONS = {", 1)[1].split("} as const", 1)[0]
    parsed = {}
    for domain, raw_actions in re.findall(r'^\s*([a-z_]+): \[([^\]]*)\],\s*$', block, re.MULTILINE):
        parsed[domain] = set(re.findall(r'"([a-z_]+)"', raw_actions))
    assert parsed == _catalog()

