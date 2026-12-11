from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
ROUTER = ROOT / "app/api/routes/investigation_center_v2.py"
CAPABILITIES = ROOT / "app/services/authorization_v2/capabilities.py"
POLICIES = ROOT / "app/services/authorization_v2/policies.py"
ACCESS_POLICY = Path(__file__).resolve().parents[1] / "policies/access_policy.py"


def _route_decorators():
    module = ast.parse(ROUTER.read_text(encoding="utf-8"))
    result = []
    for node in module.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in node.decorator_list:
                if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and isinstance(dec.func.value, ast.Name) and dec.func.value.id == "router":
                    if dec.args and isinstance(dec.args[0], ast.Constant):
                        result.append((dec.func.attr.upper(), dec.args[0].value, node.name))
    return result


def test_existing_single_iis_router_has_recommendation_action_and_completion_routes():
    routes = _route_decorators()
    paths = {path for _, path, _ in routes}
    expected_suffixes = {
        "/recommendations", "/recommendations/{recommendation_id}",
        "/recommendations/{recommendation_id}/submit", "/recommendations/{recommendation_id}/revisions",
        "/recommendations/{recommendation_id}/management-response", "/actions", "/actions/{action_id}",
        "/actions/{action_id}/status", "/actions/{action_id}/plan-revisions",
        "/actions/{action_id}/completion-history", "/actions/{action_id}/completion-evidence",
        "/actions/{action_id}/completion-validations", "/actions/{action_id}/resolution-assessments",
    }
    assert len([r for r in routes if "/recommendations" in r[1] or "/actions" in r[1]]) >= len(expected_suffixes)
    for suffix in expected_suffixes:
        assert any(path.endswith(suffix) for path in paths), suffix
    assert ROUTER.exists()
    assert not (ROUTER.parent / "investigation_center_v2_actions.py").exists()


def test_every_action_route_requires_access_purpose_and_capability_dependency():
    source = ROUTER.read_text(encoding="utf-8")
    assert 'alias="X-IIS-Access-Purpose"' in source
    assert "Depends(_IIS_ACTION_READ)" in source
    assert "Depends(_IIS_ACTION_MANAGE)" in source
    assert "Depends(_IIS_ACTION_RESPOND)" in source
    assert "Depends(_IIS_ACTION_EVIDENCE_SUBMIT)" in source
    assert "Depends(_IIS_ACTION_COMPLETION_VALIDATE)" in source
    assert "Depends(_IIS_ACTION_RESOLUTION_ASSESS)" in source
    assert "ActionCompletionEvidenceService(db)" in source
    assert "RecommendationActionService(db)" in source


def test_error_mapping_keeps_conflict_validation_and_registry_unavailable_distinct():
    source = ROUTER.read_text(encoding="utf-8")
    assert "RecommendationActionServiceConflict, ActionCompletionServiceConflict" in source
    assert "RecommendationActionServiceValidationError, ActionCompletionServiceValidationError" in source
    assert "EvidenceRegistryUnavailable" in source and "status_code=503" in source


def test_authorization_v2_capabilities_and_case_access_are_both_enforced():
    caps = CAPABILITIES.read_text(encoding="utf-8")
    policy = POLICIES.read_text(encoding="utf-8")
    access = ACCESS_POLICY.read_text(encoding="utf-8")
    for cap in (
        "INVESTIGATION_ACTION_READ", "INVESTIGATION_ACTION_MANAGE", "INVESTIGATION_ACTION_RESPOND",
        "INVESTIGATION_ACTION_EVIDENCE_SUBMIT", "INVESTIGATION_ACTION_COMPLETION_VALIDATE",
        "INVESTIGATION_ACTION_RESOLUTION_ASSESS",
    ):
        assert cap in caps and cap in policy
    assert "VALIDATE_ACTION_COMPLETION" in access
    assert "SUBMIT_ACTION_EVIDENCE" in access
    assert "ASSESS_ISSUE_RESOLUTION" in access


def test_verification_officer_and_independent_reviewer_can_have_workspace_validation_capability():
    policy = POLICIES.read_text(encoding="utf-8")
    for role in ("V2_ROLE_VERIFICATION_OFFICER", "V2_ROLE_INDEPENDENT_REVIEWER"):
        start = policy.index(role + ": frozenset(", policy.index("ROLE_CAPABILITIES"))
        end = policy.find("V2_ROLE_", start + len(role) + 1)
        block = policy[start:end if end != -1 else len(policy)]
        assert "INVESTIGATION_ACTION_COMPLETION_VALIDATE" in block
