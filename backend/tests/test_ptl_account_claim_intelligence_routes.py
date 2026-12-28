from __future__ import annotations

import inspect

from fastapi.routing import APIRoute

from app.api.routes import ptl_account_intelligence_v2 as route


def _route_map() -> dict[str, APIRoute]:
    return {
        item.path: item
        for item in route.router.routes
        if isinstance(item, APIRoute)
    }


def _source(function) -> str:
    return inspect.getsource(function)


def test_account_claim_intelligence_endpoints_are_read_only_get_routes():
    routes = _route_map()
    expected = (
        "/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/account-intelligence/"
        "pillars/{pillar_number}/claims/{claim_id}/versions/{version_number}/analytics",
        "/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/account-intelligence/"
        "pillars/{pillar_number}/claims/{claim_id}/versions/{version_number}/evidence-market-dependencies",
        "/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/account-intelligence/"
        "pillars/{pillar_number}/claims/{claim_id}/versions/{version_number}/market-context",
        "/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/account-intelligence/"
        "pillars/{pillar_number}/claims/{claim_id}/versions/{version_number}/events-timeline",
        "/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/account-intelligence/"
        "pillars/{pillar_number}/claims/{claim_id}/versions/{version_number}/investigations",
        "/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/account-intelligence/"
        "pillars/{pillar_number}/claims/{claim_id}/versions/{version_number}/investigation-timeline",
        "/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/account-intelligence/"
        "pillars/{pillar_number}/claims/{claim_id}/versions/{version_number}/evidence-assurance-detail",
        "/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/account-intelligence/"
        "pillars/{pillar_number}/claims/{claim_id}/versions/{version_number}/governance",
    )
    for path in expected:
        assert path in routes, path
        assert routes[path].methods == {"GET"}, path


def test_exact_account_claim_loader_fails_closed_for_wrong_subject_scope_or_pillar():
    source = _source(route._account_exact_claim_version)
    assert "_active_account_subject(" in source
    assert "ucs.load_claim_state(" in source
    assert "version_number=int(version_number)" in source
    assert "classify_account_claim_scope(" in source
    assert '"DIRECT_ACCOUNT_SCOPE"' in source
    assert '"DIRECT_ACCOUNT_SCOPE_LEGACY_UNIQUE"' in source
    assert "account_pillar_mappings_for_claim(claim)" in source
    assert 'raise HTTPException(status_code=404, detail={"code": "account_claim_version_not_found"})' in source
    assert 'raise HTTPException(status_code=404, detail={"code": "account_claim_not_mapped_to_pillar"})' in source


def test_account_snapshot_projection_requires_current_claim_hash_match():
    source = _source(route._account_current_snapshot)
    assert "UCSClaimSnapshotCurrent.workspace_id ==" in source
    assert "UCSClaimSnapshotCurrent.claim_id ==" in source
    assert "UCSClaimSnapshotCurrent.version_number ==" in source
    assert '"CURRENT_HASH_MATCH"' in source
    assert "source_hash != claim_hash" in source
    assert "UCSClaimSnapshotCurrent.bundle_json" in source


def test_account_evidence_projection_exposes_bounded_references_and_exact_scope_only():
    source = _source(route.get_account_subject_evidence)
    assert "_account_evidence_scope_filters(workspace_id, account)" in source
    assert "reference_limit = 25" in source
    assert ".limit(reference_limit + 1)" in source
    assert '"evidence_references_truncated": len(reference_rows) > reference_limit' in source
    assert '"scope_basis": "EXACT_WORKSPACE_PROVIDER_PLATFORM_NATIVE_ACCOUNT_AND_ENVIRONMENT"' in source
    assert '"canonical_payload":' not in source
    assert '"provenance_payload":' not in source


def test_market_context_uses_market_environment_domain_guard():
    source = _source(route.get_account_claim_version_market_context)
    assert "Depends(_PTL_MARKET_CONTEXT_ACCESS)" in source
    assert "MarketEnvironmentClaimContextSnapshot" in source
    assert '"owner": "MARKET_ENVIRONMENT"' in source


def test_temporal_timeline_uses_temporal_trust_and_allowlisted_event_fields():
    source = _source(route.get_account_claim_version_events)
    assert "TemporalTrustService(db).list_claim_version_event_timeline(" in source
    assert "event_fields = (" in source
    assert '"state_observation"' in source
    assert '"source_type"' in source


def test_investigations_require_explicit_purpose_and_current_iis_case_access():
    routes = _route_map()
    cases_path = next(path for path in routes if path.endswith("/investigations"))
    timeline_path = next(path for path in routes if path.endswith("/investigation-timeline"))
    cases = routes[cases_path]
    timeline = routes[timeline_path]
    assert "access_purpose" in str(cases.dependant.query_params) or "X-IIS-Access-Purpose" in _source(route.get_account_claim_version_investigations)
    assert "_IIS_READ" in _source(route.get_account_claim_version_investigations)
    assert "require_case_access(" in _source(route.get_account_claim_version_investigations)
    assert "_IIS_TEMPORAL_READ" in _source(route.get_account_claim_version_investigation_timeline)
    assert "TemporalReconstructionService(db).get_timeline(" in _source(route.get_account_claim_version_investigation_timeline)
    assert "X-IIS-Access-Purpose" in _source(route.get_account_claim_version_investigation_timeline)


def test_account_assurance_and_governance_use_canonical_domain_services():
    assurance = _source(route.get_account_claim_version_evidence_assurance)
    governance = _source(route.get_account_claim_version_governance)
    assert "get_public_claim_cei_detail(" in assurance
    assert "get_institutional_claim_tvs_detail(" in assurance
    assert "UCSAuditEvent" in governance
    assert "UCSClaimGovernanceRecord" in governance
    assert "UCSAuditEvent.version_number ==" in governance
    assert "UCSClaimGovernanceRecord.version_number ==" in governance


def test_account_safe_projection_blocks_identity_credentials_and_raw_payloads():
    assert "password" in route._ACCOUNT_BLOCKED_KEYS
    assert "provider_account_id" in route._ACCOUNT_BLOCKED_KEYS
    assert "canonical_payload" in route._ACCOUNT_BLOCKED_KEYS
    assert "provenance_payload" in route._ACCOUNT_BLOCKED_KEYS
    assert route._account_safe_value({"password": "do-not-return", "safe_label": "available"}) == {
        "safe_label": "available"
    }
