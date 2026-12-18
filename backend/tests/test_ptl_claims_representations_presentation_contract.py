from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def test_institutional_claims_register_remains_exact_scope_and_has_details_flow():
    component = _read("frontend/src/components/public-trust-layer/InstitutionalClaimsRepresentations.tsx")
    presentation = _read("frontend/src/components/public-trust-layer/InstitutionalProfilePresentation.tsx")
    api = _read("frontend/src/lib/public-trust-layer-api.ts")

    assert "Claims &amp; Representations" in component
    assert "source_connection_count" in component
    assert "mapped_connection_count" in component
    assert "Open representation details" in component
    assert "P12 synthesis" in component
    assert "claim_evidence_intelligence" in component
    assert "tvs_verification" in component
    assert "Open exact claim version in Claim Operations" in component
    assert "Open PTL-02 claims & verification" in component
    assert "getPTLPublicClaimCEIDetail" in component
    assert "detail.workspace_id !== workspaceId" in component
    assert "Loading exact-version CEI detail" in component
    assert "LOCKED/PUBLIC describes Claim Operations lifecycle and visibility" in component
    assert "DRAFT / PRIVATE versions remain internal" in component
    assert "<InstitutionalClaimsRepresentations" in presentation
    assert '["claims-tvs", "Claims & Representations"]' in presentation
    assert "PTLInstitutionalClaimTVSSummary" in api
    assert "tvs_verification?: PTLInstitutionalClaimTVSSummary | null" in api


def test_profile_does_not_project_full_claim_payload_or_tvs_result_values():
    component = _read("frontend/src/components/public-trust-layer/InstitutionalClaimsRepresentations.tsx")
    assert "claim_payload" not in component.lower()
    assert "verification.score" not in component
    assert "verification.band" not in component
    assert "verification.state" not in component
    assert "full declared claim scope/payload" in component.lower()
    assert "TVS result fields remain in the canonical verification view" in component


def test_tvs_availability_projection_is_exact_and_read_only():
    service = _read("backend/app/services/public_trust_layer_v2/services/public_claims_service.py")
    route = _read("backend/app/api/routes/institutional_profile_intelligence_v2.py")

    assert "def load_institutional_claim_tvs_availability_summaries" in service
    assert "_snapshot_public_claim_projections(" in service
    assert "projection.get(\"is_current\") is not True" in service
    assert "provenance_status" in service
    assert "canonical_hash != snapshot_hash" in service
    assert "_locate_public_verification_records(" in service
    assert "located != (workspace_id, key[0], key[1])" in service
    assert "available_revision != current_revision" in service
    assert "available_composite != current_composite" in service
    assert "canonical_hash != current_snapshot_hash" in service
    assert "NOT_IN_LOCKED_PUBLIC_SCOPE" in service
    assert "load_institutional_claim_tvs_availability_summaries" in route
    assert "ptl.profile.claims.tvs_availability_projection" in route
    assert "result state/band/score remain" in service
