from __future__ import annotations

import ast
from pathlib import Path

from app.services.authorization_v2.route_policy_registry import (
    ROUTE_INVENTORY,
    get_route_policy,
)

BACKEND_ROOT = Path(__file__).resolve().parents[1]

ACCOUNT_SESSION_ENDPOINTS = {
    "mfa_step_up_challenge",
    "mfa_step_up_verify",
    "mfa_step_up_passkey_options",
    "mfa_step_up_passkey_verify",
    "list_browser_sessions",
    "revoke_browser_session_by_id",
    "revoke_other_browser_sessions",
    "list_account_security_events",
}


def _function_nodes(source: str) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    tree = ast.parse(source)
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _calls_named(node: ast.AST, expected: str) -> bool:
    for item in ast.walk(node):
        if not isinstance(item, ast.Call):
            continue
        func = item.func
        if isinstance(func, ast.Name) and func.id == expected:
            return True
        if isinstance(func, ast.Attribute) and func.attr == expected:
            return True
    return False


def test_all_eleven_live_routes_are_explicitly_added_to_inventory():
    expected = {
        "POST|/auth/mfa/step-up/challenge|app.api.routes.auth.mfa_step_up_challenge",
        "POST|/auth/mfa/step-up/verify|app.api.routes.auth.mfa_step_up_verify",
        "POST|/auth/mfa/step-up/passkey/options|app.api.routes.auth.mfa_step_up_passkey_options",
        "POST|/auth/mfa/step-up/passkey/verify|app.api.routes.auth.mfa_step_up_passkey_verify",
        "GET|/auth/sessions|app.api.routes.auth.list_browser_sessions",
        "DELETE|/auth/sessions/{session_id}|app.api.routes.auth.revoke_browser_session_by_id",
        "POST|/auth/sessions/revoke-others|app.api.routes.auth.revoke_other_browser_sessions",
        "GET|/auth/security-events|app.api.routes.auth.list_account_security_events",
        "POST|/api/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/assignments/preflight|app.api.routes.investigation_center_v2.preflight_case_member_assignment",
        "POST|/api/workspaces/{workspace_id}/institutional-evidence-connectivity/profiles/{profile_id}/institutional-sources/{system_connection_id}/claims/{claim_id}/versions/{claim_version_number}/acquisitions|app.api.routes.iec_claim_acquisition.acquire_staging_claim_evidence",
        "POST|/api/workspaces/{workspace_id}/institutional-evidence-connectivity/profiles/{profile_id}/institutional-sources/{system_connection_id}/general-acquisitions|app.api.routes.iec_general_acquisition.acquire_general_institutional_source_evidence",
    }
    indexed = {row["route_id"]: row for row in ROUTE_INVENTORY}
    assert expected.issubset(indexed)
    assert len(expected) == 11


def test_account_session_routes_have_handler_level_browser_session_guards():
    inventory_rows = [
        row for row in ROUTE_INVENTORY
        if row.get("coverage_status") == "account_session_guard_verified"
    ]
    assert {row["endpoint"] for row in inventory_rows} == ACCOUNT_SESSION_ENDPOINTS

    source = (BACKEND_ROOT / "app/api/routes/auth.py").read_text(encoding="utf-8-sig")
    functions = _function_nodes(source)
    assert ACCOUNT_SESSION_ENDPOINTS.issubset(functions)

    for endpoint in ACCOUNT_SESSION_ENDPOINTS:
        assert _calls_named(functions[endpoint], "require_browser_session"), endpoint

    # MFA step-up challenges are bound to the current browser session.
    assert _calls_named(functions["mfa_step_up_verify"], "_step_up_challenge_matches_session")
    assert _calls_named(functions["mfa_step_up_passkey_options"], "_step_up_challenge_matches_session")
    passkey_verify = ast.unparse(functions["mfa_step_up_passkey_verify"])
    assert "passkey_challenge.user_id != browser_session.user_id" in passkey_verify
    assert "_step_up_challenge_matches_session(parent, browser_session)" in passkey_verify

    # Sensitive session revocation requires fresh MFA and cannot revoke the
    # currently authenticated session through the session-id endpoint.
    for endpoint in ("revoke_browser_session_by_id", "revoke_other_browser_sessions"):
        assert _calls_named(functions[endpoint], "_require_recent_mfa"), endpoint
    revoke_one = ast.unparse(functions["revoke_browser_session_by_id"])
    assert "session_id == browser_session.id" in revoke_one
    assert "UserSession.user_id == browser_session.user_id" in revoke_one
    revoke_others = ast.unparse(functions["revoke_other_browser_sessions"])
    assert "UserSession.id != browser_session.id" in revoke_others
    assert "UserSession.user_id == browser_session.user_id" in revoke_others

    # Account-security events are restricted to this user and the account
    # security provenance scope, not workspace event records.
    events = ast.unparse(functions["list_account_security_events"])
    assert "AuditEvent.workspace_id.is_(None)" in events
    assert "AuditEvent.provenance_scope == 'ACCOUNT_SECURITY'" in events
    assert "AuditEvent.entity_id == str(browser_session.user_id)" in events


def test_iec_acquisition_uses_v2_domain_policy_and_manage_capability():
    claim = get_route_policy("iec.claim_acquisition")
    general = get_route_policy("iec.general_acquisition")
    for policy in (claim, general):
        assert policy.domain.value == "evidence_acquisition"
        assert policy.minimum_level.value == "operating"
        assert policy.scope_kind == "workspace"

    claim_source = (BACKEND_ROOT / "app/api/routes/iec_claim_acquisition.py").read_text(encoding="utf-8-sig")
    general_source = (BACKEND_ROOT / "app/api/routes/iec_general_acquisition.py").read_text(encoding="utf-8-sig")
    # Claim-scoped staging acquisition uses the direct capability dependency.
    assert "require_v2_capability(EVIDENCE_ACQUISITION_MANAGE)" in claim_source

    # General IEC acquisition also checks the IEC commercial feature when the
    # Entitlements V2 rollout is enabled; its composite dependency must preserve
    # the nested actor capability as an inspectable FastAPI dependency.
    assert "require_v2_capability_and_optional_entitlement(EVIDENCE_ACQUISITION_MANAGE" in general_source
    assert "feature.evidence.acquisition.engine.iec" in general_source

    for source in (claim_source, general_source):
        assert "require_workspace_operator_or_owner" not in source
        assert "_require_workspace_operator" not in source

    # Preserve claim-, connection-, profile- and source-grant boundaries while
    # moving the outer workspace authorization gate to V2.
    assert "row.workspace_id != workspace_id" in claim_source
    assert "row.institutional_profile_id != profile_id" in claim_source
    assert "row.system_connection_id != system_connection_id" in claim_source
    assert 'source_environment != "TEST"' in claim_source
    assert "_claim_identity_and_lifecycle(" in claim_source
    assert "node.workspace_id != workspace_id" in claim_source
    assert "grant_repository=grant_repository" in claim_source
    assert "runtime.acquire(request=planned.request, plan=route_plan)" in claim_source

    assert "(row.workspace_id, row.institutional_profile_id, row.system_connection_id) != (workspace_id, profile_id, system_connection_id)" in general_source
    assert "_require_runtime_scope(" in general_source
    assert "selected_grant = _select_source_grant(" in general_source
    assert "eligible_source_ids=(row.source_node_id,)" in general_source
    assert "authorization_scope_ref=selected_grant.authorization_scope_ref" in general_source
    assert "runtime.plan_acquisition(" in general_source
    assert "runtime.acquire(request=acquisition_request, plan=route_plan)" in general_source


def test_iis_preflight_v2_guard_is_tracked_separately_from_unverified_case_scope():
    row = next(
        item for item in ROUTE_INVENTORY
        if item["endpoint"] == "preflight_case_member_assignment"
        and item["module"] == "app.api.routes.investigation_center_v2"
    )
    assert row["coverage_status"] == "v2_dependency_alias_resolved_review_required"
    assert row["security_class"] == "v2_dependency_alias_review_required"
    assert row["case_access_enforcement"] == "service_owned_case_gate"
    assert row["case_access_review_status"] == "service_body_static_controls_reviewed_live_postgres_concurrency_not_tested"
    assert "CaseGovernancePlanningService" in row["review_note"]
    assert "exact-case ASSIGN policy" in row["review_note"]
    assert "live PostgreSQL concurrency is not claimed" in row["review_note"]


def test_account_and_resource_scope_categories_are_not_misreported_as_workspace_policy_routes():
    account_rows = [
        row for row in ROUTE_INVENTORY
        if row.get("coverage_status") == "account_session_guard_verified"
    ]
    scope_rows = [
        row for row in ROUTE_INVENTORY
        if row.get("coverage_status") == "v2_guard_resource_scope_review_required"
    ]
    policy_rows = [
        row for row in ROUTE_INVENTORY
        if row.get("coverage_status") == "v2_route_policy_registry"
    ]
    assert len(account_rows) == 8
    assert len(scope_rows) == 0
    assert len(policy_rows) == 97


def test_live_iec_routes_have_both_v2_route_policy_and_acquisition_capability_guards():
    # Set DATABASE_URL=sqlite:// for this test suite; importing app.main only
    # registers the FastAPI application and does not invoke startup handlers.
    from app.main import app
    from app.services.authorization_v2.route_coverage_validator import (
        collect_fastapi_route_records,
    )

    records = {
        row["route_id"]: row
        for row in collect_fastapi_route_records(app)
    }
    expected = {
        "POST|/api/workspaces/{workspace_id}/institutional-evidence-connectivity/profiles/{profile_id}/institutional-sources/{system_connection_id}/claims/{claim_id}/versions/{claim_version_number}/acquisitions|app.api.routes.iec_claim_acquisition.acquire_staging_claim_evidence":
            "require_route_policy_iec_claim_acquisition",
        "POST|/api/workspaces/{workspace_id}/institutional-evidence-connectivity/profiles/{profile_id}/institutional-sources/{system_connection_id}/general-acquisitions|app.api.routes.iec_general_acquisition.acquire_general_institutional_source_evidence":
            "require_route_policy_iec_general_acquisition",
    }
    for route_id, policy_dependency in expected.items():
        assert route_id in records
        dependencies = set(records[route_id]["dependency_names"])
        assert policy_dependency in dependencies
        assert "require_v2_capability_evidence_acquisition_manage" in dependencies
        assert "get_v2_workspace_authorization" in dependencies
        # A legacy router-level membership fact remains during compatibility;
        # the legacy owner/operator role is no longer an authorization grant.
        assert "_require_workspace_member" in dependencies
        assert "_require_workspace_operator" not in dependencies
