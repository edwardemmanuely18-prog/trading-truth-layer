from __future__ import annotations

import ast
import json
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.services.public_trust_layer_v2 import commercial_entitlements as ptl_commercial
from app.services.public_trust_layer_v2.services import profile_service

BACKEND_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_ROOT.parent
PAGE_PROFILE = "feature.public_trust.page.fund_institution_strategy_profile.access"
DISCLOSURE_MANAGE = "feature.public_trust.disclosure.manage"
PROFILE_PUBLISH = "feature.public_trust.profile.publish"


def _tree(relative: str) -> ast.Module:
    return ast.parse((PROJECT_ROOT / relative).read_text(encoding="utf-8-sig"), filename=relative)


def _function(tree: ast.Module, name: str) -> ast.FunctionDef:
    return next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name)


def _decorators(node: ast.FunctionDef) -> list[ast.expr]:
    return node.decorator_list


def _feature_decorators(node: ast.FunctionDef) -> list[tuple[str, ...]]:
    found = []
    for decorator in _decorators(node):
        if isinstance(decorator, ast.Call) and ast.unparse(decorator.func) == "ptl_features_required":
            found.append(tuple(ast.literal_eval(arg) for arg in decorator.args))
    return found


def _pending_decorators(node: ast.FunctionDef) -> list[str]:
    found = []
    for decorator in _decorators(node):
        if isinstance(decorator, ast.Call) and ast.unparse(decorator.func) == "ptl_operation_entitlement_pending":
            found.append(ast.literal_eval(decorator.args[0]))
    return found


def test_subject_activation_fails_closed_for_direct_service_calls(monkeypatch):
    monkeypatch.setattr(ptl_commercial, "entitlements_v2_enabled", lambda: True)
    with pytest.raises(HTTPException) as exc:
        profile_service.activate_subject(
            object(), workspace_id=17, subject_id=uuid4(), actor_user_id=9,
            expected_version=1, reason="D05 guard acceptance probe",
        )
    assert exc.value.status_code == 503
    assert exc.value.detail["code"] == "ptl_operation_entitlement_mapping_pending"
    assert exc.value.detail["operation_id"] == "PTL-SUBJECT-ACTIVATION commercial capability not mapped"


def test_unmapped_profile_authoring_operations_remain_fail_closed():
    tree = _tree("backend/app/services/public_trust_layer_v2/services/profile_service.py")
    expected = {
        "create_subject": "PTL-PROF-01 subject creation commercial capability not mapped",
        "update_subject": "PTL-PROF-02 subject update commercial capability not mapped",
        "create_relationship": "PTL-PROF-03 relationship creation commercial capability not mapped",
        "set_profile_configuration": "PTL-PROF-05 profile configuration commercial capability not mapped",
    }
    for function_name, operation_id in expected.items():
        assert _pending_decorators(_function(tree, function_name)) == [operation_id]


def test_profile_activation_keeps_page_visibility_but_adds_operation_fail_closed_guard():
    tree = _tree("backend/app/services/public_trust_layer_v2/services/profile_service.py")
    node = _function(tree, "activate_subject")
    assert _pending_decorators(node) == ["PTL-SUBJECT-ACTIVATION commercial capability not mapped"]
    assert _feature_decorators(node) == [(PAGE_PROFILE,)]


def test_linked_institution_route_delegates_to_fail_closed_subject_creation():
    route_tree = _tree("backend/app/api/routes/public_trust_layer_v2.py")
    route = _function(route_tree, "post_ptl_linked_institution_subject")
    calls = {
        ast.unparse(node.func)
        for node in ast.walk(route)
        if isinstance(node, ast.Call)
    }
    assert "create_subject" in calls
    profile_tree = _tree("backend/app/services/public_trust_layer_v2/services/profile_service.py")
    assert _pending_decorators(_function(profile_tree, "create_subject"))


def test_profile_draft_requires_disclosure_manage_not_profile_publish():
    tree = _tree("backend/app/services/public_trust_layer_v2/services/profile_service.py")
    assert _feature_decorators(_function(tree, "create_publication_draft")) == [(DISCLOSURE_MANAGE,)]
    assert PROFILE_PUBLISH not in _feature_decorators(_function(tree, "create_publication_draft"))[0]


def test_governance_operations_use_the_approved_operation_allowlists():
    profile_tree = _tree("backend/app/services/public_trust_layer_v2/services/profile_service.py")
    governance_tree = _tree("backend/app/services/public_trust_layer_v2/services/publication_governance_service.py")
    assert _feature_decorators(_function(profile_tree, "create_draft_snapshot")) == [(DISCLOSURE_MANAGE,)]
    for name in ("submit_for_review", "request_approval", "record_approval", "issue_recipient_grant"):
        assert _feature_decorators(_function(governance_tree, name)) == [(DISCLOSURE_MANAGE,)]
    for name in ("publish_publication", "create_publication_revision"):
        assert _feature_decorators(_function(governance_tree, name)) == [(DISCLOSURE_MANAGE, PROFILE_PUBLISH)]


def test_protective_operations_are_not_blocked_by_publisher_entitlement_expiry():
    profile_tree = _tree("backend/app/services/public_trust_layer_v2/services/profile_service.py")
    governance_tree = _tree("backend/app/services/public_trust_layer_v2/services/publication_governance_service.py")
    assert _feature_decorators(_function(profile_tree, "end_relationship")) == []
    assert _pending_decorators(_function(profile_tree, "end_relationship")) == []
    for name in ("suspend_publication", "withdraw_publication", "begin_revalidation", "expire_publication", "revoke_recipient_grant"):
        assert _feature_decorators(_function(governance_tree, name)) == []
        assert _pending_decorators(_function(governance_tree, name)) == []
    complete = ast.unparse(_function(governance_tree, "complete_revalidation"))
    assert "if normalized == 'PASS'" in complete
    assert complete.count("require_ptl_feature_entitlement") == 2
    assert "REVALIDATION_FAIL" in complete


def test_artifact_generation_remains_fail_closed_until_allowlist_is_approved():
    tree = _tree("backend/app/services/public_trust_layer_v2/services/artifact_service.py")
    assert _pending_decorators(_function(tree, "create_artifact"))


def test_provenance_and_ti_reads_require_their_page_gate_and_exact_operation_key():
    evidence_tree = _tree("backend/app/services/public_trust_layer_v2/services/evidence_transparency_service.py")
    ti_tree = _tree("backend/app/services/public_trust_layer_v2/services/trust_intelligence_disclosure_service.py")
    evidence_page = "feature.public_trust.page.evidence_transparency_provenance.access"
    provenance_read = "feature.public_trust.provenance.read"
    ti_page = "feature.public_trust.page.trust_intelligence_disclosure.access"
    ti_read = "feature.public_trust.trust_disclosure.read"
    assert _feature_decorators(_function(evidence_tree, "get_public_claim_evidence_transparency")) == [(evidence_page, provenance_read)]
    assert _feature_decorators(_function(ti_tree, "get_public_claim_trust_intelligence_disclosure")) == [(ti_page, ti_read)]


def test_route_inventory_marks_subject_activation_as_unmapped_not_page_authorized():
    inventory = json.loads((PROJECT_ROOT / "backend/app/services/authorization_v2/route_policy_inventory.json").read_text(encoding="utf-8-sig"))
    rows = [row for row in inventory["routes"] if row.get("endpoint") == "post_ptl_subject_activate"]
    assert len(rows) == 1
    row = rows[0]
    assert row.get("commercial_entitlement_key") is None
    assert row.get("commercial_resource_type") is None
    assert row.get("commercial_resource_key") is None
    assert row.get("service_entitlement_keys") == []
    assert row.get("commercial_expected_resource_mappings") == []
    assert row.get("commercial_gate_status") == "fail_closed_unmapped_subject_activation_operation"
    assert row.get("implementation_status") == "fail_closed_until_approved_operation_mapping"
    # Keep the actual page-visibility dependency, but do not treat it as operation authorization.
    assert "_PTL_PROFILE_PAGE" in row.get("resolved_dependency_names", [])
    assert row.get("resolved_commercial_route_dependencies") == []

def test_d05_route_inventory_matches_service_operation_gates_and_protective_exceptions():
    inventory = json.loads((PROJECT_ROOT / "backend/app/services/authorization_v2/route_policy_inventory.json").read_text(encoding="utf-8-sig"))
    rows = {row["endpoint"]: row for row in inventory["routes"] if row.get("module") in {"app.api.routes.public_trust_layer_v2", "app.api.routes.ptl_governance_v2"}}
    assert rows["post_ptl_publication_draft"]["service_entitlement_keys"] == [DISCLOSURE_MANAGE]
    assert rows["post_ptl_draft_snapshot"]["service_entitlement_keys"] == [DISCLOSURE_MANAGE]
    for endpoint in ("post_ptl_disclosure_snapshot", "post_ptl_publication_submit_review", "post_ptl_publication_request_approval", "post_ptl_publication_approval", "post_ptl_recipient_grant"):
        assert rows[endpoint]["service_entitlement_keys"] == [DISCLOSURE_MANAGE]
    for endpoint in ("post_ptl_publication_publish", "post_ptl_publication_revision"):
        assert rows[endpoint]["service_entitlement_keys"] == [DISCLOSURE_MANAGE, PROFILE_PUBLISH]
    for endpoint in ("post_ptl_relationship_end", "post_ptl_publication_suspend", "post_ptl_publication_withdraw", "post_ptl_publication_expire", "post_ptl_recipient_grant_revoke"):
        assert rows[endpoint]["service_entitlement_keys"] == []
    assert rows["post_ptl_artifact"]["commercial_gate_status"].startswith("fail_closed")

