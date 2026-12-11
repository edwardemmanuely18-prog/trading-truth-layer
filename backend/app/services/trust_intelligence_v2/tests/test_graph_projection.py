from app.services.trust_intelligence_v2.graph_projection import TIEliteGraphProjector
from app.services.trust_intelligence_v2.profiles import TRUST_INTELLIGENCE_PILLARS
from app.services.trust_intelligence_v2.service import TrustIntelligenceService


def _pillars(*, stale=(), limited=(), verification_state="ESTABLISHED"):
    stale = set(stale)
    limited = set(limited)
    result = {}
    for index, pillar in enumerate(TRUST_INTELLIGENCE_PILLARS, start=1):
        is_stale = pillar in stale
        is_limited = pillar in limited
        result[pillar] = {
            "claim_id": index,
            "version_number": 1,
            "claim_status": "LOCKED",
            "snapshot_state": "STALE" if is_stale else "CURRENT",
            "snapshot_id": f"ucs:{pillar.lower()}",
            "snapshot_generated_at": "2026-10-04T00:00:00+00:00",
            "verification_state": "LIMITED_OR_CONDITIONAL" if is_limited else verification_state,
            "verification_band": "LIMITED" if is_limited else verification_state,
            "certificate_id": f"cert:{pillar.lower()}",
            "verification_verified_at": "2026-10-04T00:00:00+00:00",
            "analytics_materialized": True,
        }
    return result


def test_phase5_projects_full_elite_graph_set_without_numeric_trust_score():
    result = TrustIntelligenceService.synthesize(
        pillar_states=_pillars(),
        historical_states=[
            {
                "event_id": "ti-state:1",
                "generated_at": "2026-10-03T00:00:00+00:00",
                "current_trust_state": "LIMITED",
                "confidence": "MODERATE",
                "readiness": "CONDITIONAL",
            }
        ],
        events=[
            {
                "event_id": "evt:1",
                "event_type": "IDENTITY_CHANGE",
                "materiality": "MATERIAL",
                "effective_at": "2026-10-04T08:00:00+00:00",
                "affected_pillars": ("IDENTITY",),
                "revalidation_required": True,
            }
        ],
        temporal_state={
            "current_state": "REVALIDATION_REQUIRED",
            "revalidation_required": True,
            "last_event_id": "evt:1",
            "affected_pillars": ("IDENTITY",),
            "minimum_revalidation_scopes": ("TI_DEPENDENCY_RECONSTRUCTION",),
            "open_requests": (
                {
                    "request_id": "reval:1",
                    "scope": "TI_DEPENDENCY_RECONSTRUCTION",
                    "status": "OPEN",
                },
            ),
        },
    )
    analytics = TrustIntelligenceService.build_elite_analytics(result)

    expected = {
        "institutional_trust_state_timeline",
        "trust_pillar_matrix",
        "trust_composition_graph",
        "trust_stability_timeline",
        "verification_coverage_graph",
        "capital_allocation_readiness_state_graph",
        "confidence_evidence_quality_graph",
        "dependency_graph",
        "revalidation_graph",
    }
    assert expected.issubset(analytics)

    # Preserve the existing timeline-consumer contract while exposing the new
    # canonical graph object separately.
    assert isinstance(analytics["trust_intelligence_trust_state_timeline"], tuple)
    assert len(analytics["trust_intelligence_trust_state_timeline"]) == 2

    institutional = analytics["institutional_trust_state_timeline"]
    assert institutional["graph_type"] == "CATEGORICAL_EVENT_TIME_STEP_LINE"
    assert institutional["not_a_numeric_score"] is True
    assert len(institutional["series"]) == 2

    matrix = analytics["trust_pillar_matrix"]
    assert matrix["graph_type"] == "HEATMAP_MATRIX"
    assert matrix["row_count"] == 11

    composition = analytics["trust_composition_graph"]
    assert composition["numeric_contribution_available"] is False
    assert composition["value_semantics"] == "STATE_ONLY_NO_NUMERIC_CONTRIBUTION"

    stability = analytics["trust_stability_timeline"]
    assert len(stability["series"]) == 2
    assert stability["graph_type"] == "INSTITUTIONAL_CATEGORICAL_STEP_LINE_WITH_STABILITY_INTERVALS"
    assert "event_markers" not in stability
    assert "temporal_events" not in stability
    assert "market_environment" not in stability

    # Temporal Trust keeps observation and revalidation ownership separate from
    # the TI categorical stability timeline.
    assert len(analytics["trust_observations"]) == 1
    assert analytics["trust_observations"][0]["event_id"] == "evt:1"
    assert analytics["trust_observations"][0]["owner"] == "TEMPORAL_TRUST"
    assert analytics["output_metadata"]["trust_observations"]["owner"] == "TEMPORAL_TRUST"
    assert analytics["revalidation_graph"]["owner"] == "TEMPORAL_TRUST"

    readiness = analytics["capital_allocation_readiness_state_graph"]
    assert readiness["investment_recommendation"] is False
    assert readiness["series"][-1]["state"] == result.state.readiness.state

    confidence = analytics["confidence_evidence_quality_graph"]
    assert confidence["numeric_composite"] is False
    assert all(item["authoritative"] for item in confidence["measurements"])

    dependency = analytics["dependency_graph"]
    assert dependency["dependency_count"] == 11
    assert dependency["node_count"] == 12

    revalidation = analytics["revalidation_graph"]
    assert revalidation["required"] is True
    assert any(node["kind"] == "TEMPORAL_EVENT" for node in revalidation["nodes"])
    assert any(node["kind"] == "REVALIDATION_REQUEST" for node in revalidation["nodes"])


def test_phase5_dependency_graph_is_lower_pillar_state_only():
    result = TrustIntelligenceService.synthesize(pillar_states=_pillars(stale={"REPUTATION"}))
    graph = TIEliteGraphProjector.project(
        state=result.state,
        snapshot=TrustIntelligenceService.to_canonical_snapshot(
            result, workspace_id=1, claim_id=99, version_number=1, generated_at="2026-10-04T00:00:00+00:00"
        ),
    )["cross_pillar_dependency_graph"]
    reputation = next(node for node in graph["nodes"] if node.get("id") == "REPUTATION")
    assert reputation["snapshot_state"] == "STALE"
    assert reputation["dependency_health"] != "MISSING"
    assert not any(edge.get("relation") == "CALCULATES_SCORE" for edge in graph["edges"])
