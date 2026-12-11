from app.services.trust_intelligence_v2.decision_context import project
from app.services.trust_intelligence_v2.profiles import TRUST_INTELLIGENCE_PILLARS
from app.services.trust_intelligence_v2.service import TrustIntelligenceService
from app.services.trust_intelligence_v2.domain_contract import build_public_subdomain_payload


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
            "verified_at": "2026-11-08T09:00:00Z",
            "analytics_materialized": True,
            "dependency_health": "HEALTHY",
        }
        for index, pillar in enumerate(TRUST_INTELLIGENCE_PILLARS)
    }


def test_decision_context_exposes_determination_confidence_readiness_and_driver_lineage():
    result = TrustIntelligenceService.synthesize(
        pillar_states=_pillars(),
        generated_at="2026-11-08T09:00:00Z",
        workspace_id=1,
        claim_id=61,
        version_number=1,
    )
    snapshot = TrustIntelligenceService.to_canonical_snapshot(
        result,
        workspace_id=1,
        claim_id=61,
        version_number=1,
        generated_at="2026-11-08T09:00:00Z",
    )

    projection = project(
        result.state,
        temporal_context=snapshot.temporal_context,
        generated_at=snapshot.generated_at,
    )
    context = projection["decision_context"]

    assert context["state_determination"]["selected_state"] == result.state.current_state
    assert context["state_determination"]["rule_name"]
    assert context["confidence_context"]["state"] == result.state.confidence
    assert context["confidence_context"]["determination_trace"]["owner"] == "TRUST_INTELLIGENCE"
    assert context["readiness_context"]["state"] == result.state.readiness.state

    register = context["primary_driver_register"]
    assert len(register) == 11
    assert tuple(item["pillar"] for item in register) == TRUST_INTELLIGENCE_PILLARS
    assert all(item["basis"] == "CANONICAL_TI_LOWER_PILLAR_POSTURE_CLASSIFICATION" for item in register)
    assert "TRUST_INTELLIGENCE" not in {item["pillar"] for item in register}
    assert context["primary_driver_inventory"]["synthesis_node_included_in_driver_denominator"] is False

    assert context["market_context_boundary"]["integration_owner"] == "PUBLIC_TRUST_LAYER"
    assert context["market_context_boundary"]["ti08_direct_market_acquisition"] is False


def test_contextual_signals_and_formal_temporal_triggers_are_separate():
    result = TrustIntelligenceService.synthesize(
        pillar_states=_pillars(),
        events=({"event_type": "IDENTITY:VERIFICATION_POSTURE_CHANGE"},),
        temporal_state={
            "evaluation_status": "ESTABLISHED",
            "revalidation_required": True,
            "revalidation_status": "REVALIDATION_REQUIRED",
            "reasons": ["FORMAL_TEMPORAL_EVENT_42"],
            "last_event_id": "temporal-event-42",
        },
        generated_at="2026-11-08T09:00:00Z",
        workspace_id=1,
        claim_id=61,
        version_number=1,
    )
    context = project(
        result.state,
        temporal_context=result.metadata.get("temporal_context"),
    )["decision_context"]

    assert "IDENTITY:VERIFICATION_POSTURE_CHANGE" in context["contextual_reconsideration_signals"]
    assert "FORMAL_TEMPORAL_EVENT_42" in context["formal_temporal_revalidation"]["formal_trigger_reasons"]
    assert "temporal-event-42" in context["formal_temporal_revalidation"]["formal_trigger_references"]
    assert "FORMAL_TEMPORAL_EVENT_42" not in context["formal_temporal_revalidation"]["formal_trigger_references"]
    assert context["formal_temporal_revalidation"]["state"] == "REVALIDATION_REQUIRED"
    assert context["contextual_reconsideration_signals"] != context["formal_temporal_revalidation"]["formal_trigger_reasons"]


def test_public_ti08_contract_enriches_existing_materialized_projection_without_market_query():
    canonical = {
        "current_state": "LIMITED",
        "confidence": "MODERATE",
        "readiness_state": "CONDITIONAL",
        "confidence_dimensions": {"evidence_availability": 0.9, "_determination_trace": {"owner": "TRUST_INTELLIGENCE"}},
        "pillar_states": [
            {"pillar": pillar, "posture": "DEVELOPING", "verification_state": "REVIEW", "verification_band": "DEVELOPING", "snapshot_state": "CURRENT"}
            for pillar in TRUST_INTELLIGENCE_PILLARS
        ],
        "temporal_context": {
            "revalidation_trigger_state": "REVALIDATION_REQUIRED",
            "revalidation_required": True,
            "revalidation_required_supplied": True,
            "evaluation_status": "ESTABLISHED",
            "last_event_id": "temporal-event-61",
            "reasons": ["IDENTITY_REVIEW_REQUIRED"],
        },
        "methodology_version": "TI-ELITE-V2-STATE-1.0",
        "generated_at": "2026-11-08T09:00:00Z",
    }
    result = build_public_subdomain_payload(
        payload={
            "workspace_id": 1,
            "claim_id": 61,
            "version_number": 1,
            "subdomain": {
                "decision_context": {"state_basis": ["identity limited"], "revalidation_reasons": ["legacy reason"]},
                "diligence_delta": {"status": "NO_CHANGE"},
                "institutional_use": "INSTITUTIONAL_DILIGENCE_CONTEXT",
            },
            "canonical_state": canonical,
            "decision_context_support": {
                "state_determination": {"selected_state": "LIMITED", "rule_name": "RULE_V1"},
                "contextual_reconsideration_signals": ["IDENTITY:VERIFICATION_POSTURE_CHANGE"],
                "formal_temporal_trigger_reasons": ["IDENTITY_REVIEW_REQUIRED"],
                "formal_temporal_trigger_references": ["temporal-event-61"],
                "readiness_context": {"state": "CONDITIONAL", "basis": ["limited posture"], "blockers": [], "limitations": ["identity limited"]},
                "revalidation_plan": {"state": "REVALIDATION_REQUIRED", "owner": "TEMPORAL_TRUST"},
            },
            "metadata": {"generated_at": "2026-11-08T09:00:00Z", "owner": "TRUST_INTELLIGENCE"},
        },
        subdomain_slug="decision-context",
    )

    decision_data = result["subdomain"]
    context = decision_data["decision_context"]
    assert context["state_determination"]["selected_state"] == "LIMITED"
    assert len(context["primary_driver_register"]) == 11
    assert context["contextual_reconsideration_signals"] == ["IDENTITY:VERIFICATION_POSTURE_CHANGE"]
    assert context["formal_temporal_revalidation"]["owner"] == "TEMPORAL_TRUST"
    assert context["formal_temporal_revalidation"]["required"] is True
    assert context["formal_temporal_revalidation"]["formal_trigger_reasons"] == ["IDENTITY_REVIEW_REQUIRED"]
    assert context["formal_temporal_revalidation"]["formal_trigger_references"] == ["temporal-event-61"]
    assert context["readiness_context"]["state"] == "CONDITIONAL"
    assert context["readiness_context"]["basis"] == ["limited posture"]
    assert context["market_context_boundary"]["integration_owner"] == "PUBLIC_TRUST_LAYER"
