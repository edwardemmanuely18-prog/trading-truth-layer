from app.services.trust_intelligence_v2.service import TrustIntelligenceService
from app.services.trust_intelligence_v2.profiles import TRUST_INTELLIGENCE_PILLARS


def _pillars():
    return {
        pillar: {
            "claim_id": index + 1,
            "version_number": 1,
            "lifecycle": "VERIFIED",
            "snapshot_id": f"snap-{index + 1}",
            "snapshot_state": "CURRENT",
            "verification_state": "VERIFIED",
            "verification_band": "HIGH",
            "certificate_id": f"cert-{index + 1}",
            "verified_at": "2026-10-04T00:00:00Z",
            "analytics_materialized": True,
            "dependency_health": "HEALTHY",
        }
        for index, pillar in enumerate(TRUST_INTELLIGENCE_PILLARS)
    }


def test_all_eight_ti_subdomains_are_materialized():
    result = TrustIntelligenceService.synthesize(
        pillar_states=_pillars(),
        generated_at="2026-10-04T00:00:00Z",
        workspace_id=1,
        claim_id=47,
        version_number=1,
    )
    analytics = TrustIntelligenceService.build_elite_analytics(result)
    assert set(analytics["subdomains"]) == {
        "TI-01", "TI-02", "TI-03", "TI-04",
        "TI-05", "TI-06", "TI-07", "TI-08",
    }
    assert analytics["subdomains"]["TI-01"]["complete"] is True
    assert analytics["subdomains"]["TI-01"]["pillar_count"] == 11
    assert analytics["subdomains"]["TI-02"]["current_state"] == "ESTABLISHED"
    assert analytics["subdomains"]["TI-04"]["readiness"]["state"] == "READY"
    assert analytics["subdomains"]["TI-07"]["owner"] == "TEMPORAL_TRUST"


def test_no_numeric_trust_computation_is_introduced_by_subdomains():
    result = TrustIntelligenceService.synthesize(pillar_states=_pillars())
    analytics = TrustIntelligenceService.build_elite_analytics(result)
    for subdomain in analytics["subdomains"].values():
        assert "score" not in subdomain
        assert "trust_score" not in subdomain
