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
    assert all_actions == {"approve", "verify", "publish", "lock", "export", "administer"}
    assert "approve" not in matrix["trust_intelligence"]
    assert "administer" not in matrix["dashboard"]
    assert matrix["claim_operations"] == {"verify", "publish", "lock", "export"}
    assert "approve" not in matrix["claim_operations"]
    catalog_source = _text(_tree("services/administration_v2/access_catalog.py"))
    assert "is_legacy_claim_verify_permission" in catalog_source
    assert "effective_elevated_action" in catalog_source
    resolver_source = _text(_tree("services/authorization_v2/member_access_resolver.py"))
    assert "effective_elevated_action(domain, action)" in resolver_source
    roles_source = _text(_tree("api/routes/roles_v2.py"))
    assert "require_supported_stored_elevated_permission" in roles_source
    profile_architecture = _text(_tree("services/administration_v2/access_profiles.py"))
    assert '"key": "verify"' in profile_architecture
    assert '"verify": "Claim Operations verification requires a separately approved Verify grant' in profile_architecture
    assert '"claim_operations": frozenset({"verify", "publish", "lock", "export"})' in catalog_source
    member_routes = _text(_tree("api/routes/members_v2.py"))
    assert "require_valid_elevated_permission(payload.domain, payload.action)" in member_routes
    guard_migration = (BACKEND / "sql" / "phase1ab" / "10_claim_verify_legacy_approve_insert_guard_v1.sql").read_text(encoding="utf-8")
    assert "AS RESTRICTIVE" in guard_migration and "action_key = 'approve'" in guard_migration
    # Administration authority must not mint an unrelated Billing V2 action.
    resolver = _text(_tree("services/authorization_v2/member_access_resolver.py"))
    assert '("administration", "administer")' not in resolver


def test_claim_operations_approve_is_legacy_verify_alias_only():
    from app.services.administration_v2.access_catalog import (
        effective_elevated_action,
        is_supported_stored_elevated_permission,
        is_valid_elevated_permission,
        require_valid_elevated_permission,
    )

    assert is_valid_elevated_permission("claim_operations", "verify") is True
    assert is_valid_elevated_permission("claim_operations", "approve") is False
    assert is_supported_stored_elevated_permission("claim_operations", "approve") is True
    assert effective_elevated_action("claim_operations", "approve") == "verify"
    assert effective_elevated_action("claim_operations", "publish") == "publish"
    assert is_valid_elevated_permission("iis", "approve") is True
    try:
        require_valid_elevated_permission("claim_operations", "approve")
    except ValueError:
        pass
    else:
        raise AssertionError("New Claim Operations Approve requests must be rejected.")


def test_founder_bootstrap_api_is_retired_and_owner_baseline_remains_protected():
    tree = _tree("api/routes/members_v2.py")
    names = {
        node.name for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    assert "_founder_bootstrap_status" not in names
    assert "get_founder_bootstrap_status_v2" not in names
    assert "bootstrap_workspace_founder_authority_v2" not in names

    for name in ("update_workspace_member_lifecycle_v2", "revoke_workspace_member_v2", "replace_workspace_member_access_v2"):
        source = _text(_function(tree, name))
        assert "_ADMINISTER_MEMBERS" in source
        if name == "replace_workspace_member_access_v2":
            assert "_reject_system_access_baseline_replacement" in source
        else:
            assert "_protect_owner_baseline" in source
    protection = _text(_function(tree, "_reject_system_access_baseline_replacement"))
    assert "WORKSPACE_OWNER_BASELINE_CODES" in protection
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


def test_role_mutations_require_administer_and_elevated_approvals_require_designated_workspace_admin():
    tree = _tree("api/routes/roles_v2.py")
    for name in (
        "create_workspace_access_profile", "create_workspace_access_profile_version",
        "publish_workspace_access_profile_version", "retire_workspace_access_profile_version",
        "archive_workspace_access_profile", "apply_access_profile_to_member",
        "revoke_workspace_elevated_permission",
    ):
        assert "_ADMINISTER_ROLES" in _text(_function(tree, name))
    for name in ("approve_workspace_elevated_permission", "reject_workspace_elevated_permission"):
        source = _text(_function(tree, name))
        assert "_require_workspace_administrator_decision_authority" in source
        assert "_reject_self_or_beneficiary_decision" in source
    decision_source = _text(_function(tree, "approve_workspace_elevated_permission"))
    assert "grant.requested_by_user_id" in decision_source
    assert "access.user_id" in decision_source


def test_claim_lifecycle_requires_base_resource_and_action_permissions():
    tree = _tree("api/routes/claim_operations_v2.py")
    for name, action in (
        ("verify_ucs_claim", "_CLAIM_VERIFY_ACTION"),
        ("publish_ucs_claim", "_CLAIM_PUBLISH_ACTION"),
        ("lock_ucs_claim", "_CLAIM_LOCK_ACTION"),
    ):
        source = _text(_function(tree, name))
        assert "_MANAGE_CLAIM_OPERATIONS_ACCESS" in source
        assert "_CLAIM_RESOURCE_OPERATING_ACCESS" in source
        assert action in source
    lifecycle = _text(_function(tree, "start_ucs_claim_lifecycle_async"))
    assert "elevated_action" in lifecycle
    assert '"verify": "verify"' in lifecycle and '"publish": "publish"' in lifecycle and '"lock": "lock"' in lifecycle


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

    # These operations retain their own resource/service-level approval gates.
    # Some additionally require the workspace IIS elevated action; others use
    # a narrowly scoped Authorization V2 dependency plus service-level APPROVE.
    approval_handlers = {
        "approve_derived_artifact_registration_request": "_IIS_DERIVED_EVIDENCE_APPROVE",
        "approve_iis_investigation_report_version": "_IIS_APPROVE_ACTION",
        "decide_iis_investigation_report_distribution": "_IIS_APPROVE_ACTION",
        "decide_iis_case_closure": "_IIS_APPROVE_ACTION",
        "decide_iis_case_reopening": "_IIS_APPROVE_ACTION",
        "decide_iis_finding": "_IIS_FINDING_APPROVAL_ACCESS",
        "decide_iis_conclusion": "_IIS_FINDING_APPROVAL_ACCESS",
    }
    for name, dependency in approval_handlers.items():
        source = _text(_function(tree, name))
        assert f"Depends({dependency})" in source, name

    # Finding and conclusion decisions are intentionally case/service scoped:
    # the service enforces APPROVE and separation of duties, not a duplicate
    # workspace-wide IIS approve grant.
    for name in ("decide_iis_finding", "decide_iis_conclusion"):
        source = _text(_function(tree, name))
        assert "FindingReviewService(db).decide_" in source, name

    # The other report/closure decision routes retain the elevated IIS action
    # in addition to the operation-specific authorization dependency.
    for name in (
        "approve_iis_investigation_report_version",
        "decide_iis_investigation_report_distribution",
        "decide_iis_case_closure",
        "decide_iis_case_reopening",
    ):
        source = _text(_function(tree, name))
        assert "Depends(_IIS_APPROVE_ACTION)" in source, name


def test_legacy_role_adapter_is_iean_only_and_fail_closed_for_inactive_memberships():
    adapter = (APP / "services/authorization_v2/legacy_adapter.py").read_text(encoding="utf-8")
    assert "capabilities_for_responsibilities(responsibilities).intersection(iean_capability_allowlist)" in adapter
    iean = (APP / "services/administration_v2/iean/authorization_service.py").read_text(encoding="utf-8")
    assert "membership_status" in iean
    assert "Inactive workspace memberships cannot authorize IEAN operations" in iean


def test_founder_sql_policy_is_retired_but_historical_provenance_is_preserved():
    sql = (BACKEND / "sql/phase1ab/01_apply_founder_bootstrap_v2.sql").read_text(encoding="utf-8")
    assert "workspace_founder_bootstraps_v2" in sql
    assert "CREATE POLICY ttl_phase1ab_founder_bootstrap_insert_v2" not in sql
    assert "GRANT SELECT, INSERT ON TABLE public.workspace_founder_bootstraps_v2 TO ttl_app_runtime" not in sql
    assert "GRANT SELECT ON TABLE public.workspace_founder_bootstraps_v2 TO ttl_app_runtime" in sql
    assert "trg_ttl_phase1ab_founder_bootstrap_immutable_v2" in sql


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
    assert "canApproveElevated" in roles
    assert "can_approve_elevated_permissions" in roles
    assert "_workspace_administrator_has_decision_authority" in _text(_function(_tree("api/routes/roles_v2.py"), "get_roles_permission_architecture"))

def test_local_api_reconciliation_preserves_temporal_contract_and_removes_founder_controls():
    api_source = (BACKEND.parent / "frontend/src/lib/api.ts").read_text(encoding="utf-8")
    members = (BACKEND.parent / "frontend/src/app/workspace/[workspaceId]/members/page.tsx").read_text(encoding="utf-8")
    roles = (BACKEND.parent / "frontend/src/app/workspace/[workspaceId]/roles/page.tsx").read_text(encoding="utf-8")

    for contract in (
        "TemporalEventProvenance", "ImportBatchTemporalBasis",
        "opened_at_temporal", "closed_at_temporal", "temporal_provenance_status",
        "source_timezone", "previewImportFile", "importTradesCsv",
    ):
        assert contract in api_source

    assert "getWorkspaceAuthorizationV2" in api_source
    assert "getWorkspaceAuthorizationV2" in members
    assert "getWorkspaceAuthorizationV2" in roles
    assert "getFounderBootstrapStatusV2" not in api_source
    assert "bootstrapFounderAuthorityV2" not in api_source
    assert "One-time founder authority bootstrap" not in members
    assert "Bootstrap founder authority once" not in members


def test_frontend_elevated_action_matrix_matches_backend_catalog():
    import re

    frontend = (BACKEND.parent / "frontend/src/components/administration-access-v2/shared/elevatedPermissions.ts").read_text(encoding="utf-8")
    block = frontend.split("export const ELEVATED_PERMISSION_DOMAIN_ACTIONS = {", 1)[1].split("} as const", 1)[0]
    parsed = {}
    for domain, raw_actions in re.findall(r'^\s*([a-z_]+): \[([^\]]*)\],\s*$', block, re.MULTILINE):
        parsed[domain] = set(re.findall(r'"([a-z_]+)"', raw_actions))
    assert parsed == _catalog()

