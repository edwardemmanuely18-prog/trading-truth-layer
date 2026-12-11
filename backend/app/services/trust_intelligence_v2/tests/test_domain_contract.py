from app.services.trust_intelligence_v2.domain_contract import (
    PUBLIC_CONTRACT_VERSION,
    PUBLIC_SUBDOMAINS,
    build_institutional_domain_payload,
    resolve_public_subdomain,
)


def _canonical_payload():
    return {
        "workspace_id": 1,
        "claim_id": 47,
        "version_number": 1,
        "trust_intelligence": {
            "temporal_context": {"current_state": "CURRENT"},
        },
        "elite_analytics": {
            "methodology_version": "TI-ELITE-V2-STATE-1.0",
            "basis": "CANONICAL_UCS_CROSS_PILLAR_PROJECTION",
            "canonical_state": {
                "snapshot_contract_version": "TI-ELITE-V2-SNAPSHOT-1.0",
                "state_id": "ti-state:test",
                "current_state": "SUPPORTED",
                "historical_state": "NO_PRIOR_GOVERNED_TRUST_STATE",
                "confidence": "MODERATE",
                "readiness": {"state": "CONDITIONAL"},
                "stability": "NO_PRIOR_GOVERNED_TRUST_STATE",
                "trend": "INSUFFICIENT_HISTORY",
                "limitations": (),
                "temporal_context": {"current_state": "CURRENT"},
            },
            "subdomains": {
                "TI-01": {"pillars": (), "pillar_count": 11, "required_pillar_count": 11, "complete": True},
                "TI-02": {"state_id": "ti-state:test", "current_state": "SUPPORTED", "confidence": "MODERATE", "readiness": "CONDITIONAL", "stability": "STABLE", "trend": "STABLE"},
                "TI-03": {"layers": {}, "posture_distribution": {}, "drivers": {}, "composition_mode": "STATE_ONLY_NO_NUMERIC_CONTRIBUTION"},
                "TI-04": {"coverage": {}, "confidence": {}, "confidence_classification": "MODERATE", "readiness": {"state": "CONDITIONAL"}},
                "TI-05": {"stability": {}, "trend": {}, "current_state": "SUPPORTED"},
                "TI-06": {"observations": (), "material_event_count": 0},
                "TI-07": {"state": "NO_MATERIAL_TRIGGER_OBSERVED", "required": False, "triggers": (), "affected_pillars": (), "minimum_scopes": (), "open_requests": ()},
                "TI-08": {"decision_context": {}, "diligence_delta": {}, "institutional_use": "INSTITUTIONAL_DILIGENCE_CONTEXT"},
            },
            "limitations": (),
        },
        "metadata": {},
    }


def test_public_domain_contract_contains_all_eight_semantic_subdomains():
    payload = build_institutional_domain_payload(payload=_canonical_payload())
    assert payload["contract_version"] == PUBLIC_CONTRACT_VERSION
    assert set(payload["subdomains"]) == {
        "cross-pillar-state",
        "institutional-state",
        "composition-drivers",
        "coverage-confidence-readiness",
        "stability-trend",
        "material-change",
        "revalidation",
        "decision-context",
    }
    assert len(PUBLIC_SUBDOMAINS) == 8
    assert payload["availability"]["status"] == "AVAILABLE"
    assert payload["subdomains"]["revalidation"]["owner"] == "TEMPORAL_TRUST"
    assert "TI-01" not in str(payload)
    assert payload["metadata"]["dependency_model"]["required_count"] == 11
    assert payload["metadata"]["reliance_boundary"]["investment_recommendation"] is False


def test_public_contract_never_requires_internal_ti_ids_for_navigation():
    for slug in (
        "cross-pillar-state",
        "institutional-state",
        "composition-drivers",
        "coverage-confidence-readiness",
        "stability-trend",
        "material-change",
        "revalidation",
        "decision-context",
    ):
        definition = resolve_public_subdomain(slug)
        assert definition is not None
        assert definition["internal_key"].startswith("TI-")


def test_unmaterialized_domain_is_explicit_not_a_generic_404_payload():
    payload = build_institutional_domain_payload(
        payload={
            "workspace_id": 1,
            "claim_id": None,
            "version_number": None,
            "trust_intelligence": {},
            "elite_analytics": {},
            "metadata": {},
        }
    )
    assert payload["availability"]["status"] == "NOT_ESTABLISHED"
    assert payload["state"]["current"] == "NOT_ESTABLISHED"
    assert set(payload["subdomains"]) == {
        "cross-pillar-state",
        "institutional-state",
        "composition-drivers",
        "coverage-confidence-readiness",
        "stability-trend",
        "material-change",
        "revalidation",
        "decision-context",
    }
    assert all(
        value["availability"]["status"] == "NOT_ESTABLISHED"
        for value in payload["subdomains"].values()
    )
