"""Regression contracts for the retired founder bootstrap and claim lifecycle governance."""
from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
APP = BACKEND / "app"
SQL = BACKEND / "sql" / "phase1ab"
FRONTEND = BACKEND.parent / "frontend"


def _tree(relative: str) -> ast.Module:
    return ast.parse((APP / relative).read_text(encoding="utf-8"))


def _function(tree: ast.Module, name: str) -> ast.FunctionDef:
    return next(
        node for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name
    )


def _catalog() -> dict[str, set[str]]:
    tree = _tree("services/administration_v2/access_catalog.py")
    node = next(
        item for item in ast.walk(tree)
        if isinstance(item, ast.AnnAssign)
        and isinstance(item.target, ast.Name)
        and item.target.id == "ELEVATED_PERMISSION_DOMAIN_ACTIONS"
    )
    return {
        ast.literal_eval(key): set(ast.literal_eval(value.args[0]))
        for key, value in zip(node.value.keys, node.value.values)
    }


def _canonical_manifest() -> tuple[str, str]:
    manifest = [
        {"domain": domain, "action": action}
        for domain, actions in sorted(_catalog().items())
        for action in sorted(actions)
    ]
    canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
    return canonical, hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def test_current_catalog_has_22_pairs_and_expected_digest():
    canonical, digest = _canonical_manifest()
    manifest = json.loads(canonical)
    assert len(manifest) == 22
    assert digest == "9581e3e2965e7fd0d8cacd4cbd810ee9cdfba262ffd743a01c93fb2bf975ba42"
    assert {"domain": "claim_operations", "action": "approve"} not in manifest
    assert {"domain": "claim_operations", "action": "verify"} in manifest
    assert {"domain": "claim_operations", "action": "publish"} in manifest
    assert {"domain": "claim_operations", "action": "lock"} in manifest


def test_fresh_install_sql_does_not_enable_founder_bootstrap_creation():
    seed = (SQL / "01_apply_founder_bootstrap_v2.sql").read_text(encoding="utf-8")
    assert "CREATE POLICY ttl_phase1ab_founder_bootstrap_insert_v2" not in seed
    assert "GRANT SELECT, INSERT ON TABLE public.workspace_founder_bootstraps_v2 TO ttl_app_runtime" not in seed
    assert "GRANT SELECT ON TABLE public.workspace_founder_bootstraps_v2 TO ttl_app_runtime" in seed
    assert "REVOKE ALL PRIVILEGES ON SEQUENCE public.workspace_founder_bootstraps_v2_id_seq FROM ttl_app_runtime" in seed
    assert "trg_ttl_phase1ab_founder_bootstrap_immutable_v2" in seed


def test_preflight_distinguishes_the_verify_catalogue_from_historical_approve_manifest():
    preflight = (SQL / "03_founder_bootstrap_catalog_v3_preflight_read_only.sql").read_text(encoding="utf-8")
    assert "9581e3e2965e7fd0d8cacd4cbd810ee9cdfba262ffd743a01c93fb2bf975ba42" in preflight
    assert "CURRENT_22_PAIR_POLICY_VERIFY" in preflight
    assert "088203f5b9941f6dfb8f424c5b0a75f9fb00b650d73b28edef1acf47b88c22ab" in preflight
    assert "HISTORICAL_22_PAIR_POLICY_LEGACY_APPROVE" in preflight


def test_forward_retirement_is_non_destructive_and_closes_bootstrap_insert():
    migration = (SQL / "06_retire_founder_bootstrap_preserve_history_v1.sql").read_text(encoding="utf-8")
    assert "DROP POLICY IF EXISTS ttl_phase1ab_founder_bootstrap_insert_v2" in migration
    assert "REVOKE INSERT, UPDATE, DELETE ON TABLE public.workspace_founder_bootstraps_v2 FROM ttl_app_runtime" in migration
    assert "GRANT SELECT ON TABLE public.workspace_founder_bootstraps_v2 TO ttl_app_runtime" in migration
    assert "DROP POLICY IF EXISTS ttl_c28_workspace_elevated_permission_grants_i" in migration
    assert "status = 'pending_approval'" in migration
    assert "founder_bootstrap_id IS NULL" in migration
    assert "requested_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer" in migration
    assert "approved_by_user_id IS NULL" in migration
    assert "UPDATE public.workspace_founder_bootstraps_v2" not in migration
    assert "DELETE FROM public.workspace_founder_bootstraps_v2" not in migration
    assert "UPDATE public.workspace_elevated_permission_grants" not in migration
    assert "DELETE FROM public.workspace_elevated_permission_grants" not in migration
    assert "ENABLE ROW LEVEL SECURITY" not in migration
    assert "DISABLE ROW LEVEL SECURITY" not in migration


def test_verify_elevated_action_migration_is_forward_only_and_preserves_existing_grants():
    migration = (SQL / "08_claim_verify_elevated_action_v1.sql").read_text(encoding="utf-8")
    postcheck = (SQL / "09_claim_verify_elevated_action_postcheck_read_only.sql").read_text(encoding="utf-8")
    assert "CHECK (action_key IN ('approve','verify','publish','lock','export','administer'))" in migration
    assert "LOCK TABLE public.workspace_elevated_permission_grants IN SHARE ROW EXCLUSIVE MODE" in migration
    assert "NOT VALID" in migration and "VALIDATE CONSTRAINT ck_elevated_permission_action" in migration
    assert "UPDATE public.workspace_elevated_permission_grants" not in migration
    assert "DELETE FROM public.workspace_elevated_permission_grants" not in migration
    assert "relrowsecurity" in migration and "relforcerowsecurity" in migration
    assert "verify_action_supported" in postcheck
    assert "invalid_elevated_action_rows" in postcheck
    assert "UPDATE" not in postcheck and "DELETE" not in postcheck


def test_legacy_claim_approve_insert_guard_is_restrictive_and_non_destructive():
    migration = (SQL / "10_claim_verify_legacy_approve_insert_guard_v1.sql").read_text(encoding="utf-8")
    postcheck = (SQL / "11_claim_verify_legacy_approve_insert_guard_postcheck_read_only.sql").read_text(encoding="utf-8")
    assert "AS RESTRICTIVE" in migration
    assert "FOR INSERT TO ttl_app_runtime" in migration
    assert "domain_key = 'claim_operations'" in migration
    assert "action_key = 'approve'" in migration
    assert "NOT (" in migration
    assert "CREATE POLICY ttl_claim_verify_legacy_approve_insert_guard_v1" in migration
    assert "DROP POLICY" not in migration
    assert "UPDATE public.workspace_elevated_permission_grants" not in migration
    assert "DELETE FROM public.workspace_elevated_permission_grants" not in migration
    assert "RLS remains enabled" in migration
    assert "RESTRICTIVE" in postcheck
    assert "historical_claim_approve_rows_preserved" in postcheck
    assert "UPDATE" not in postcheck and "DELETE" not in postcheck


def test_elevated_grant_update_state_machine_guard_is_least_privilege_and_preserves_history():
    migration = (SQL / "12_elevated_permission_update_state_machine_guard_v1.sql").read_text(encoding="utf-8")
    postcheck = (SQL / "13_elevated_permission_update_state_machine_guard_postcheck_read_only.sql").read_text(encoding="utf-8")
    assert "SECURITY DEFINER" in migration
    assert "SET search_path TO pg_catalog, public" in migration
    assert "CREATE TRIGGER trg_ttl_elevated_permission_update_guard_v1" in migration
    assert "ELEVATED_PERMISSION_APPROVAL_NOT_AUTHORIZED_OR_NOT_INDEPENDENT" in migration
    assert "ELEVATED_PERMISSION_REJECTION_NOT_AUTHORIZED_OR_NOT_INDEPENDENT" in migration
    assert "ELEVATED_PERMISSION_SUSPENSION_REQUIRES_GOVERNED_MEMBERSHIP_LIFECYCLE" in migration
    assert "ELEVATED_PERMISSION_REACTIVATION_REQUIRES_GOVERNED_MEMBERSHIP_LIFECYCLE" in migration
    assert "ELEVATED_PERMISSION_RETIREMENT_MUST_PRESERVE_DECISION_HISTORY" in migration
    assert "ELEVATED_PERMISSION_REVOCATION_NOT_AUTHORIZED" in migration
    assert "ELEVATED_PERMISSION_STATUS_TRANSITION_NOT_SUPPORTED" in migration
    assert "NEW.founder_bootstrap_id IS DISTINCT FROM OLD.founder_bootstrap_id" in migration
    assert "OLD.founder_bootstrap_id IS NOT NULL" in migration
    assert "v_admin_profile_authorized" in migration
    assert "v_administer_authorized" in migration
    assert "REVOKE UPDATE ON TABLE public.workspace_elevated_permission_grants FROM ttl_app_runtime" in migration
    assert "GRANT UPDATE (" in migration
    assert "grant_key," not in migration.split("GRANT UPDATE (", 1)[1]
    assert "runtime_can_call_trigger_function_directly" in postcheck
    assert "bootstrap_history_rows" in postcheck
    assert "historical_claim_approve_rows" in postcheck
    assert "customer_pre_subscription_v2" not in postcheck
    assert "owner_membership.role" not in postcheck
    postcheck_sql = "\n".join(line.split("--", 1)[0] for line in postcheck.splitlines())
    assert "UPDATE " not in postcheck_sql and "DELETE " not in postcheck_sql


def test_retirement_postcheck_is_read_only_and_preserves_history_visibility():
    postcheck = (SQL / "07_retire_founder_bootstrap_postcheck_read_only.sql").read_text(encoding="utf-8")
    sql_only = "\n".join(line.split("--", 1)[0] for line in postcheck.splitlines())
    assert "SELECT" in sql_only
    assert "workspace_founder_bootstraps_v2" in sql_only
    assert "permission_manifest_sha256" in sql_only
    assert "information_schema.role_table_grants" in sql_only


def test_bootstrap_member_api_schema_client_and_ui_are_removed():
    routes = _tree("api/routes/members_v2.py")
    route_names = {
        node.name for node in ast.walk(routes)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    assert "_founder_bootstrap_status" not in route_names
    assert "get_founder_bootstrap_status_v2" not in route_names
    assert "bootstrap_workspace_founder_authority_v2" not in route_names

    schema = (APP / "schemas" / "administration_v2_members.py").read_text(encoding="utf-8")
    api = (FRONTEND / "src/lib/api.ts").read_text(encoding="utf-8")
    members = (FRONTEND / "src/app/workspace/[workspaceId]/members/page.tsx").read_text(encoding="utf-8")
    assert "FounderAuthorityBootstrapInput" not in schema
    assert "getFounderBootstrapStatusV2" not in api
    assert "bootstrapFounderAuthorityV2" not in api
    assert "founderBootstrapStatus" not in members
    assert "One-time founder authority bootstrap" not in members
    assert "Bootstrap founder authority once" not in members


def test_normal_elevated_request_and_independent_approval_remain_governed():
    routes = _tree("api/routes/members_v2.py")
    roles = _tree("api/routes/roles_v2.py")
    request = ast.unparse(_function(routes, "request_workspace_member_elevated_permission_v2"))
    approve = ast.unparse(_function(roles, "approve_workspace_elevated_permission"))
    reject = ast.unparse(_function(roles, "reject_workspace_elevated_permission"))
    assert "pending_approval" in request
    assert "approved_by_user_id=None" in request
    assert "workspace_elevated_permission_requested" in request
    assert "_require_workspace_administrator_decision_authority" in approve
    assert "_reject_self_or_beneficiary_decision" in approve
    assert "_record_elevated_permission_decision_audit" in approve
    assert "_require_workspace_administrator_decision_authority" in reject
    assert "_reject_self_or_beneficiary_decision" in reject


def test_claim_lifecycle_routes_require_base_resource_and_action_permissions():
    tree = _tree("api/routes/claim_operations_v2.py")
    for name, elevated in (
        ("verify_ucs_claim", "_CLAIM_VERIFY_ACTION"),
        ("publish_ucs_claim", "_CLAIM_PUBLISH_ACTION"),
        ("lock_ucs_claim", "_CLAIM_LOCK_ACTION"),
    ):
        source = ast.unparse(_function(tree, name))
        assert "_MANAGE_CLAIM_OPERATIONS_ACCESS" in source
        assert "_CLAIM_RESOURCE_OPERATING_ACCESS" in source
        assert elevated in source


def test_workspace_owner_administer_database_guard_is_additive_and_preserves_rls_and_approval_separation():
    preflight = (SQL / "14_workspace_owner_administer_guard_preflight_read_only.sql").read_text(encoding="utf-8")
    migration = (SQL / "15_workspace_owner_administer_guard_apply.sql").read_text(encoding="utf-8")
    postcheck = (SQL / "16_workspace_owner_administer_guard_postcheck_read_only.sql").read_text(encoding="utf-8")

    assert "PREFLIGHT=PASS" in preflight
    assert "relrowsecurity" in preflight
    assert "trg_ttl_elevated_permission_update_guard_v1" in preflight
    assert "OWNER_ADMINISTER_APPLY_WRONG_DATABASE" in migration
    assert "BEGIN;" in migration and "COMMIT;" in migration
    assert "CREATE OR REPLACE FUNCTION public.ttl_guard_workspace_elevated_permission_update_v1()" in migration
    assert "workspace_owner_v1" in migration
    assert "workspace_owner_v2" in migration
    assert "customer_pre_subscription_v2" not in migration
    assert "owner_membership.role='owner'" not in migration
    assert "owner_assignment.baseline_code IN ('workspace_owner_v1','workspace_owner_v2')" in migration
    assert "owner_assignment.assignment_source IN ('manual','profile')" in migration
    assert "resource_admin_scope.scope_kind <> 'workspace'" in migration
    assert "v_admin_profile_authorized" in migration
    assert "_reject_self_or_beneficiary_decision" not in migration
    assert "ELEVATED_PERMISSION_APPROVAL_NOT_AUTHORIZED_OR_NOT_INDEPENDENT" in migration
    assert "v_admin_profile_authorized" in migration
    assert "NOT v_admin_profile_authorized" in migration
    assert "DROP POLICY" not in migration
    assert "CREATE POLICY" not in migration
    assert "GRANT " not in migration and "REVOKE " not in migration
    assert "CREATE TRIGGER" not in migration
    assert "UPDATE public.workspace_elevated_permission_grants" not in migration
    assert "DELETE FROM public.workspace_elevated_permission_grants" not in migration
    assert "POSTCHECK=PASS" in postcheck
    assert "RLS_NOT_ENABLED" in postcheck
    assert "runtime_can_call_trigger_function_directly" in postcheck
    postcheck_sql = "\\n".join(line.split("--", 1)[0] for line in postcheck.splitlines())
    assert "UPDATE " not in postcheck_sql and "DELETE " not in postcheck_sql
