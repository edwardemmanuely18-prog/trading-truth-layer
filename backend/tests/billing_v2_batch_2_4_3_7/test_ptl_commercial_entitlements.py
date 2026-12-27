from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest
from fastapi import HTTPException

from app.services.entitlements_v2.resource_mappings import PTL_ENTITLEMENT_RESOURCE_MAPPINGS
from app.services.public_trust_layer_v2 import commercial_entitlements as ptl_commercial

BACKEND_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_ROOT.parent
PAGE = {
    "profile": "feature.public_trust.page.fund_institution_strategy_profile.access",
    "claims": "feature.public_trust.page.public_claims_verification_records.access",
    "evidence": "feature.public_trust.page.evidence_transparency_provenance.access",
    "trust": "feature.public_trust.page.trust_intelligence_disclosure.access",
    "reports": "feature.public_trust.page.institutional_reports_certificates_evidence_packages.access",
    "governance": "feature.public_trust.page.publication_sharing_disclosure_governance.access",
}
OPS = {
    "profile_publish": "feature.public_trust.profile.publish",
    "claims_publish": "feature.public_trust.claims.publish",
    "provenance_read": "feature.public_trust.provenance.read",
    "trust_disclosure_read": "feature.public_trust.trust_disclosure.read",
    "reports_publish": "feature.public_trust.institutional_reports.publish",
    "disclosure_manage": "feature.public_trust.disclosure.manage",
    "account_subject_manage": "feature.public_trust.account_subject.manage",
}
ALL_KEYS = set(PAGE.values()) | set(OPS.values())
FORBIDDEN = {"feature.public_trust.verification.read", "feature.public_trust.advanced_distribution", "feature.public_trust.api"}


def _read(relative: str) -> str:
    return (PROJECT_ROOT / relative).read_text(encoding="utf-8")


def _tree(relative: str) -> ast.Module:
    return ast.parse(_read(relative), filename=relative)


def _service_decorators(relative: str) -> dict[str, list[tuple[str, ...]]]:
    tree = _tree(relative)
    found: dict[str, list[tuple[str, ...]]] = {}
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if isinstance(decorator, ast.Call) and ast.unparse(decorator.func) == "ptl_features_required":
                found.setdefault(node.name, []).append(tuple(ast.literal_eval(arg) for arg in decorator.args))
    return found


def test_ptl_mapping_contracts_are_exact_d05_page_and_operation_targets():
    expected = {
        PAGE["profile"]: ("subdomain", "public_trust_layer:fund_institution_strategy_profile"),
        PAGE["claims"]: ("subdomain", "public_trust_layer:public_claims_verification_records"),
        PAGE["evidence"]: ("subdomain", "public_trust_layer:evidence_transparency_provenance"),
        PAGE["trust"]: ("subdomain", "public_trust_layer:trust_intelligence_disclosure"),
        PAGE["reports"]: ("subdomain", "public_trust_layer:institutional_reports_certificates_evidence_packages"),
        PAGE["governance"]: ("subdomain", "public_trust_layer:publication_sharing_disclosure_governance"),
        OPS["profile_publish"]: ("operation", "public_trust_layer:profile.publish"),
        OPS["claims_publish"]: ("operation", "public_trust_layer:claims.publish"),
        OPS["provenance_read"]: ("operation", "public_trust_layer:provenance.read"),
        OPS["trust_disclosure_read"]: ("operation", "public_trust_layer:trust_disclosure.read"),
        OPS["reports_publish"]: ("operation", "public_trust_layer:institutional_reports.publish"),
        OPS["disclosure_manage"]: ("operation", "public_trust_layer:disclosure.manage"),
        OPS["account_subject_manage"]: ("operation", "public_trust_layer:account_subject.manage"),
    }
    assert PTL_ENTITLEMENT_RESOURCE_MAPPINGS == expected
    assert not (FORBIDDEN & set(PTL_ENTITLEMENT_RESOURCE_MAPPINGS))


def test_commercial_helper_is_staged_and_unmapped_operations_fail_closed(monkeypatch):
    monkeypatch.setattr(ptl_commercial, "entitlements_v2_enabled", lambda: False)
    ptl_commercial.require_ptl_feature_entitlement(object(), workspace_id=8, entitlement_key=PAGE["profile"])

    calls = []
    monkeypatch.setattr(ptl_commercial, "entitlements_v2_enabled", lambda: True)
    monkeypatch.setattr(ptl_commercial, "require_validated_resource_mapping", lambda db, **kwargs: calls.append(("mapping", kwargs)))
    class Decision:
        allowed = True
    monkeypatch.setattr(ptl_commercial, "evaluate_feature_entitlement", lambda db, **kwargs: calls.append(("evaluation", kwargs)) or Decision())
    ptl_commercial.require_ptl_feature_entitlement(object(), workspace_id=8, entitlement_key=OPS["profile_publish"])
    assert calls[-1] == ("evaluation", {"workspace_id": 8, "entitlement_key": OPS["profile_publish"]})

    @ptl_commercial.ptl_operation_entitlement_pending("PTL-PROF-01")
    def unmapped_service(db, *, workspace_id):
        return "must not execute when rollout is on"
    with pytest.raises(HTTPException) as exc:
        unmapped_service(object(), workspace_id=8)
    assert exc.value.status_code == 503
    assert exc.value.detail == {"code": "ptl_operation_entitlement_mapping_pending", "operation_id": "PTL-PROF-01"}


def test_service_decorator_fails_closed_when_workspace_context_is_missing(monkeypatch):
    monkeypatch.setattr(ptl_commercial, "entitlements_v2_enabled", lambda: True)
    @ptl_commercial.ptl_features_required(PAGE["profile"])
    def service(db, *, workspace_id=None):
        return "called"
    with pytest.raises(HTTPException) as exc:
        service(object())
    assert exc.value.status_code == 503
    assert exc.value.detail == {"code": "ptl_entitlement_context_missing"}


def test_read_services_use_their_exact_d05_page_and_operation_keys():
    expected = {
        "profile_service.py": {
            "get_subject": [(PAGE["profile"],)], "list_subjects": [(PAGE["profile"],)],
            "list_relationships": [(PAGE["profile"],)], "get_profile_configuration": [(PAGE["profile"],)],
            "list_publication_drafts": [(PAGE["governance"],)],
        },
        "public_claims_service.py": {"list_public_claim_records": [(PAGE["claims"],)]},
        "evidence_transparency_service.py": {"get_public_claim_evidence_transparency": [(PAGE["evidence"], OPS["provenance_read"])]},
        "trust_intelligence_disclosure_service.py": {"get_public_claim_trust_intelligence_disclosure": [(PAGE["trust"], OPS["trust_disclosure_read"])]},
        "historical_profile_intelligence_service.py": {"get_public_claim_historical_profile_intelligence": [(PAGE["profile"],)]},
        "investigation_disclosure_handoff_service.py": {
            "list_ptl_iis_disclosure_handoffs": [(PAGE["reports"],)], "get_ptl_iis_disclosure_handoff": [(PAGE["reports"],)],
        },
        "artifact_service.py": {
            "list_artifacts": [(PAGE["reports"],)], "get_artifact": [(PAGE["reports"],)],
            "load_artifact_bytes": [(PAGE["reports"],)],
        },
        "publication_governance_service.py": {
            "evaluate_eligibility": [(PAGE["governance"],)], "list_governance_publications": [(PAGE["governance"],)],
            "get_publication_governance": [(PAGE["governance"],)],
        },
    }
    for filename, functions in expected.items():
        actual = _service_decorators(f"backend/app/services/public_trust_layer_v2/services/{filename}")
        for name, decorators in functions.items():
            assert actual.get(name) == decorators, (filename, name, actual.get(name))


def test_unmapped_profile_authoring_and_artifact_generation_are_fail_closed():
    profile = _tree("backend/app/services/public_trust_layer_v2/services/profile_service.py")
    artifact = _tree("backend/app/services/public_trust_layer_v2/services/artifact_service.py")
    expected_profile = {"create_subject", "update_subject", "create_relationship", "set_profile_configuration"}
    found_profile = set()
    for node in profile.body:
        if isinstance(node, ast.FunctionDef):
            if any(isinstance(d, ast.Call) and ast.unparse(d.func) == "ptl_operation_entitlement_pending" for d in node.decorator_list):
                found_profile.add(node.name)
    assert expected_profile <= found_profile
    create = next(n for n in artifact.body if isinstance(n, ast.FunctionDef) and n.name == "create_artifact")
    assert any(isinstance(d, ast.Call) and ast.unparse(d.func) == "ptl_operation_entitlement_pending" for d in create.decorator_list)


def test_d07_revision_and_revalidation_pass_require_current_entitlements_but_protective_fail_does_not():
    governance = _tree("backend/app/services/public_trust_layer_v2/services/publication_governance_service.py")
    dec = _service_decorators("backend/app/services/public_trust_layer_v2/services/publication_governance_service.py")
    required = (OPS["disclosure_manage"], OPS["profile_publish"])
    assert dec.get("create_publication_revision") == [required]
    assert dec.get("publish_publication") == [required]
    complete = next(n for n in governance.body if isinstance(n, ast.FunctionDef) and n.name == "complete_revalidation")
    source = ast.unparse(complete)
    assert "normalized == 'PASS'" in source
    assert source.count("require_ptl_feature_entitlement") == 2
    assert "REVALIDATION_FAIL" in source


def test_d08_restricts_only_public_and_generic_external_and_preserves_named_classes():
    service = _read("backend/app/services/public_trust_layer_v2/services/publication_governance_service.py")
    schema = _read("backend/app/schemas/public_trust_layer_v2.py")
    model = _read("backend/app/models/public_trust_layer_v2.py")
    ui = _read("frontend/src/components/public-trust-layer/PublicationGovernanceWorkspace.tsx")
    api_types = _read("frontend/src/lib/public-trust-layer-api.ts")
    for audience in ["ALLOCATOR", "REGULATOR", "INDEPENDENT_AUDITOR", "MANAGEMENT_REPRESENTATIVE", "INTERNAL_USER"]:
        assert f'"{audience}"' in service and f'"{audience}"' in schema and audience in model and f'"{audience}"' in ui and f'"{audience}"' in api_types
    assert '"PUBLIC"' not in service.split("AUDIENCE_PURPOSE_POLICY", 1)[1].split("APPROVAL_STAGES", 1)[0]
    assert '"AUTHORIZED_EXTERNAL"' not in service.split("AUDIENCE_PURPOSE_POLICY", 1)[1].split("APPROVAL_STAGES", 1)[0]
    assert '"PUBLIC"' not in schema.split("class PTLDisclosureSnapshotCreate",1)[1].split("class PTLApprovalDecisionCreate",1)[0]
    assert '"AUTHORIZED_EXTERNAL"' not in schema
    assert "ck_ttl_ptl08_publication_audience_purpose_v2" in model
    assert "ck_ttl_ptl08_disclosure_audience_purpose_v2" in model and "ck_ttl_ptl08_grant_audience_purpose_v2" in model
    access_model = model.split("class PTLRecipientAccessEventV2", 1)[1]
    assert "ck_ttl_ptl09_access_audience_purpose_v2" in access_model
    assert '"PUBLIC"' not in api_types.split("export type PTLAudienceClass",1)[1].split("export type PTLPurposeCode",1)[0]
    assert '"AUTHORIZED_EXTERNAL"' not in api_types
    assert "PUBLIC_PROFILE" not in api_types


def test_d08_recipient_selector_is_exactly_one_and_never_has_public_bypass():
    schema = _read("backend/app/schemas/public_trust_layer_v2.py")
    service = _read("backend/app/services/public_trust_layer_v2/services/publication_governance_service.py")
    sql = _read("backend/app/services/public_trust_layer_v2/sql/016_ptl_d08_recipient_scope_apply.sql")
    disclosure_schema = schema.split("class PTLDisclosureSnapshotCreate", 1)[1].split("class PTLDisclosureSnapshotTransition", 1)[0]
    grant_schema = schema.split("class PTLRecipientGrantCreate", 1)[1].split("class PTLRecipientGrantRevoke", 1)[0]
    registration_schema = schema.split("class PTLRecipientRegistrationCreate", 1)[1].split("class PTLRecipientRegistrationVerify", 1)[0]

    # INTERNAL_USER is a disclosure audience, but not an external recipient registration class.
    assert '"INTERNAL_USER"' in disclosure_schema
    assert '"INTERNAL_USER"' not in registration_schema

    # A grant must bind exactly one canonical external reference or one workspace user ID.
    assert "recipient_reference: str | None = Field(default=None" in grant_schema
    assert "recipient_user_id: int | None = Field(default=None, ge=1)" in grant_schema
    assert "Provide exactly one recipient_reference or recipient_user_id." in grant_schema
    assert "PTLR-[A-F0-9]{24}" in grant_schema

    # Preserve the D08 no-public-bypass and forward-only migration contract.
    assert "g.audience_class = 'PUBLIC' OR" not in sql
    assert "p_recipient_reference_sha256 IS NOT NULL" in sql
    assert "g.recipient_reference_sha256 = p_recipient_reference_sha256" in sql
    assert "normalize_recipient_reference" in service
    assert "PTLD08_APPLY_UNSUPPORTED_AUDIENCE_ROWS_FOUND" in sql
    assert "ck_ttl_ptl08_publication_audience_purpose_v2" in sql
    assert "ttl244_acceptance" in sql and "COMMIT;" in sql
    assert "DROP CONSTRAINT ck_ttl_ptl09_access_audience_purpose_v2" in sql
    assert "DROP CONSTRAINT ck_ttl_ptl08_disclosure_audience_purpose_v2" not in sql
    assert "DROP CONSTRAINT ck_ttl_ptl08_grant_audience_purpose_v2" not in sql

    preflight = _read("backend/app/services/public_trust_layer_v2/sql/015_ptl_d08_recipient_scope_preflight_read_only.sql")
    postcheck = _read("backend/app/services/public_trust_layer_v2/sql/017_ptl_d08_recipient_scope_postcheck_read_only.sql")
    api_types = _read("frontend/src/lib/public-trust-layer-api.ts")
    component = _read("frontend/src/components/public-trust-layer/PublicationGovernanceWorkspace.tsx")
    assert "to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)')" in preflight
    assert "PTLD08_PREFLIGHT_ACCESS_LEDGER_CONSTRAINT_NOT_EXPECTED_SQL005_BASELINE" in preflight
    assert "p.source_profile_version = s.version" in preflight
    assert "g.expires_at > statement_timestamp()" in preflight
    assert "ttl.ptl08_definer_access" in preflight
    assert "PTLD08_APPLY_RECIPIENT_RESOLVER_BASELINE_NOT_CONFIRMED" in sql
    assert "PTLD08_POSTCHECK_PASS" in postcheck and "convalidated" in postcheck and "PTLD08_POSTCHECK_CONSTRAINT_SCOPE_INVALID" in postcheck

    # Later recipient-registry phase-2 source is the source-parity record for the live internal-member branch.
    # SQL 024 is retained as migration history; do not rerun it over the richer resolver.
    registry_sql = _read("backend/app/services/public_trust_layer_v2/sql/recipient_registry_phase2_integration_1_0_0/002_phase2_apply.sql")
    assert "IF NEW.audience_class = 'INTERNAL_USER' THEN" in registry_sql
    assert "PTL_INTERNAL_USER_ACTIVE_WORKSPACE_MEMBERSHIP_REQUIRED" in registry_sql
    assert "'TTL-INTERNAL-USER:'" in registry_sql
    assert "membership.membership_status = 'active'" in registry_sql
    assert "grant_row.audience_class = 'INTERNAL_USER'" in registry_sql
    assert "grant_row.audience_class <> 'INTERNAL_USER'" in registry_sql
    assert "LEFT JOIN public.ttl_ptl_workspace_recipient_registrations_v2" in registry_sql

    # Frontend must use the same mutually exclusive selector contract and an active workspace-member list.
    assert "recipient_reference: string;" in api_types
    assert "recipient_user_id: number;" in api_types
    assert "recipient_user_id?: never;" in api_types
    assert "recipient_reference?: never;" in api_types
    assert "api.listWorkspaceMembersV2(workspaceId)" in component
    assert 'membership_status.toLowerCase() === "active"' in component
    assert "recipient_user_id: selectedInternalMember.user_id" in component
    assert "TTL-INTERNAL-USER:${workspaceId}:${selectedInternalMember.user_id}" in component


def test_internal_ptl_route_inventory_preserves_45_actor_policy_ids_and_exact_crosswalk():
    data = json.loads(_read("backend/app/services/authorization_v2/route_policy_inventory.json"))
    rows = [r for r in data["routes"] if r.get("module") in {"app.api.routes.public_trust_layer_v2", "app.api.routes.ptl_governance_v2"} and r.get("endpoint") not in {"post_ptl_artifact_public_verification", "delete_ptl_artifact_public_verification"}]
    assert len(rows) == 45
    assert len({r["policy_id"] for r in rows}) == 45
    assert data["route_registration_count"] == len(data["routes"])
    assert data["unique_method_path_count"] == len({(r["method"], r["path"]) for r in data["routes"]})
    assert all(r.get("commercial_mapping_is_source_contract_only") is True for r in rows)
    assert not (FORBIDDEN & {k for r in rows for k in (r.get("service_entitlement_keys") or [])})
    by_endpoint = {r["endpoint"]: r for r in rows}
    assert by_endpoint["post_ptl_publication_revision"]["service_entitlement_keys"] == [OPS["disclosure_manage"], OPS["profile_publish"]]
    assert by_endpoint["post_ptl_publication_draft"]["service_entitlement_keys"] == [OPS["disclosure_manage"]]
    assert by_endpoint["post_ptl_publication_draft"]["additional_commercial_entitlement_key"] is None
    assert by_endpoint["post_ptl_recipient_grant"]["elevated_action"] == "administer"
    assert by_endpoint["post_ptl_recipient_grant"]["service_entitlement_keys"] == [OPS["disclosure_manage"]]
    assert by_endpoint["post_ptl_recipient_grant_revoke"]["elevated_action"] == "administer"
    assert by_endpoint["post_ptl_recipient_grant_revoke"]["service_entitlement_keys"] == []
    registry = {r["endpoint"]: r for r in rows if r["endpoint"].startswith(("get_ptl_recipient_registration", "post_ptl_recipient_registration"))}
    assert set(registry) == {
        "get_ptl_recipient_registrations", "post_ptl_recipient_registration",
        "post_ptl_recipient_registration_verify", "post_ptl_recipient_registration_suspend",
        "post_ptl_recipient_registration_revoke",
    }
    assert registry["post_ptl_recipient_registration"]["elevated_action"] is None
    assert registry["post_ptl_recipient_registration_verify"]["elevated_action"] == "approve"
    assert registry["post_ptl_recipient_registration_suspend"]["elevated_action"] == "administer"
    assert registry["post_ptl_recipient_registration_revoke"]["elevated_action"] == "administer"
    assert by_endpoint["post_ptl_subject"]["commercial_gate_status"].startswith("fail_closed")
    assert by_endpoint["post_ptl_artifact"]["commercial_gate_status"].startswith("fail_closed")
    assert by_endpoint["post_ptl_recipient_grant_revoke"]["commercial_gate_status"].startswith("protective")
    bearer = [r for r in data["routes"] if r.get("module") == "app.api.routes.ptl_recipient_access_v2"]
    assert len(bearer) == 1 and bearer[0].get("policy_id") is None


def test_page_registry_has_six_independent_d05_keys_and_home_aggregates_them():
    inventory = json.loads(_read("backend/app/services/authorization_v2/page_access_inventory.json"))
    rows = [r for r in inventory["pages"] if r.get("page_id", "").startswith("/workspace/{workspaceId}/public-trust-layer")]
    assert len(rows) == 9
    assert set(r.get("entitlement_key") for r in rows if r["page_id"] != "/workspace/{workspaceId}/public-trust-layer") == set(PAGE.values())
    home = next(r for r in rows if r["page_id"] == "/workspace/{workspaceId}/public-trust-layer")
    assert "entitlement_key" not in home
    assert home["review_status"] == "aggregate_six_ptl_subdomain_page_gates"
    content = _read("frontend/src/components/public-trust-layer/PublicTrustLayerHomeContent.tsx")
    assert all(key in content for key in PAGE.values())


def test_frontend_pages_actions_and_entitlement_api_use_exact_keys():
    entitlement_api = _read("backend/app/api/routes/entitlements_v2.py")
    for key in ALL_KEYS:
        assert key in entitlement_api
    for key in FORBIDDEN:
        assert key not in entitlement_api
    page_map = {
        "fund-institution-strategy-profile/page.tsx": PAGE["profile"],
        "public-claims-verification-records/page.tsx": PAGE["claims"],
        "evidence-transparency-provenance/page.tsx": PAGE["evidence"],
        "trust-intelligence-disclosure/page.tsx": PAGE["trust"],
        "historical-profile-intelligence/page.tsx": PAGE["profile"],
        "investigation-disclosure-handoffs/page.tsx": PAGE["reports"],
        "institutional-reports-certificates-evidence-packages/page.tsx": PAGE["reports"],
        "publication-sharing-disclosure-governance/page.tsx": PAGE["governance"],
    }
    base = "frontend/src/app/workspace/[workspaceId]/public-trust-layer/"
    for suffix, key in page_map.items():
        content = _read(base + suffix)
        assert key in content and "EntitlementPageGate" in content
    pending = _read("frontend/src/components/entitlement/PTLOperationPendingGate.tsx")
    profile = _read("frontend/src/components/public-trust-layer/ProfileFoundationWorkspace.tsx")
    governance = _read("frontend/src/components/public-trust-layer/PublicationGovernanceWorkspace.tsx")
    assert "ptl_operation_entitlement_mapping_pending" in _read("backend/app/services/public_trust_layer_v2/commercial_entitlements.py")
    assert "PTLOperationPendingGate" in pending and "PTLOperationPendingGate" in profile
    assert governance.count('entitlementKey="feature.public_trust.disclosure.manage"') >= 4
    assert 'entitlementKey="feature.public_trust.profile.publish"' in governance


def test_standalone_verification_and_bearer_recipient_route_remain_separate_from_workspace_gates():
    recipient = _read("backend/app/api/routes/ptl_recipient_access_v2.py")
    standalone = _read("backend/app/api/routes/public_verification_v2.py") if (BACKEND_ROOT / "app/api/routes/public_verification_v2.py").exists() else ""
    assert "resolve_recipient_content" in recipient
    assert "feature.public_trust.verification.read" not in recipient
    assert "feature.public_trust.advanced_distribution" not in recipient
    if standalone:
        assert "feature.public_trust.verification.read" not in standalone
    assert "PUBLIC" not in recipient
