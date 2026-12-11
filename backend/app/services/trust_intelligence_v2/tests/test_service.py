from app.services.trust_intelligence_v2.profiles import TRUST_INTELLIGENCE_PILLARS
from app.services.trust_intelligence_v2.service import TrustIntelligenceService


def _pillars(*, stale=(), limited=(), verification_state="VERIFIED"):
    stale = set(stale)
    limited = set(limited)
    result = {}
    for pillar in TRUST_INTELLIGENCE_PILLARS:
        is_stale = pillar in stale
        is_limited = pillar in limited
        result[pillar] = {
            "claim_id": len(result) + 1,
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


def test_elite_ti_does_not_average_pillars():
    result = TrustIntelligenceService.synthesize(
        pillar_states=_pillars(limited={"FINANCIAL"}),
    )
    assert result.state.current_state == "LIMITED"
    assert result.state.coverage["current"] == 11
    assert result.state.readiness.state == "CONDITIONAL"
    assert result.metadata["formula_discipline"]["numeric_averaging"] is False


def test_stale_dependency_is_part_of_current_state_and_revalidation():
    result = TrustIntelligenceService.synthesize(
        pillar_states=_pillars(stale={"INTEGRITY"}),
    )
    assert result.state.current_state == "LIMITED"
    assert "INTEGRITY:STALE_SNAPSHOT" in result.state.revalidation_triggers
    assert result.state.coverage["stale"] == 1


def test_all_established_current_pillars_produce_established_state():
    result = TrustIntelligenceService.synthesize(
        pillar_states=_pillars(verification_state="ESTABLISHED"),
    )
    assert result.state.current_state == "ESTABLISHED"
    assert result.state.confidence == "HIGH"
    assert result.state.readiness.state == "READY"


def test_history_is_not_invented():
    result = TrustIntelligenceService.synthesize(
        pillar_states=_pillars(),
    )
    assert result.state.historical_state == "NO_PRIOR_GOVERNED_TRUST_STATE"
    assert result.state.trend == "INSUFFICIENT_HISTORY"
    assert result.state.stability == "NO_PRIOR_GOVERNED_TRUST_STATE"


def test_historical_transition_is_explicit():
    result = TrustIntelligenceService.synthesize(
        pillar_states=_pillars(verification_state="ESTABLISHED"),
        historical_states=[
            {
                "current_trust_state": "LIMITED",
                "snapshot_generated_at": "2026-10-03T00:00:00+00:00",
                "timestamp_basis": "CANONICAL_TI_SNAPSHOT_EFFECTIVE_AT",
                "methodology_version": TrustIntelligenceService.METHODOLOGY_VERSION,
            }
        ],
        generated_at="2026-10-04T00:00:00+00:00",
    )
    assert result.state.historical_state == "LIMITED"
    assert result.state.current_state == "ESTABLISHED"
    assert result.state.trend == "NOT_ESTABLISHED"
    assert result.state.stability == "STATE_CHANGED"


def test_phase3_composition_is_four_layer_state_only_and_does_not_self_count_ti():
    result = TrustIntelligenceService.synthesize(
        pillar_states=_pillars(verification_state="ESTABLISHED"),
        historical_states=[{"current_trust_state": "ESTABLISHED", "confidence": "HIGH", "readiness": "READY"}],
    )
    analytics = TrustIntelligenceService.build_elite_analytics(result)
    composition = analytics["trust_composition"]
    assert set(composition["layers"]) == {
        "FOUNDATIONAL_TRUST",
        "OPERATIONAL_TRUST",
        "VERIFICATION_TRUST",
        "MARKET_TRUST",
    }
    assert composition["composition_mode"] == "STATE_ONLY_NO_NUMERIC_CONTRIBUTION"
    assert composition["synthesis_role"]["pillar"] == "TRUST_INTELLIGENCE"
    assert composition["synthesis_role"]["dependency_member_counted"] is False
    assert composition["layers"]["MARKET_TRUST"]["required"] == 2


def test_phase3_diligence_delta_explicitly_reports_state_change():
    result = TrustIntelligenceService.synthesize(
        pillar_states=_pillars(verification_state="ESTABLISHED"),
        historical_states=[
            {
                "current_trust_state": "LIMITED",
                "confidence": "MODERATE",
                "readiness": "CONDITIONAL",
                "methodology_version": "TI-ELITE-V2-STATE-1.0",
            }
        ],
    )
    delta = result.state.diligence_delta
    assert delta.status == "STATE_CHANGED"
    assert delta.prior_state == "LIMITED"
    assert delta.current_state == "ESTABLISHED"
    assert "current_state" in delta.changed_dimensions
    assert delta.prior_confidence == "MODERATE"
    assert delta.current_confidence == "HIGH"

    analytics = TrustIntelligenceService.build_elite_analytics(result)
    assert analytics["diligence_delta"]["status"] == "STATE_CHANGED"
    assert analytics["decision_context"]["diligence_delta_status"] == "STATE_CHANGED"


def test_phase3_all_major_outputs_expose_governance_metadata():
    result = TrustIntelligenceService.synthesize(
        pillar_states=_pillars(verification_state="ESTABLISHED"),
        historical_states=[{"current_trust_state": "ESTABLISHED", "confidence": "HIGH", "readiness": "READY"}],
    )
    analytics = TrustIntelligenceService.build_elite_analytics(result)
    expected = {
        "institutional_trust_overview",
        "pillar_trust_composition",
        "cross_pillar_coverage",
        "dependency_health",
        "confidence",
        "allocation_readiness",
        "trust_composition",
        "stability",
        "trend",
        "trust_drivers",
        "diligence_delta",
        "decision_context",
        "dependency_graph",
        "revalidation_graph",
        "current_trust_state_timeline",
        "historical_trust_state_timeline",
        "trust_trend_timeline",
        "trust_observations",
        "revalidation_triggers",
    }
    metadata = analytics["output_metadata"]
    assert expected.issubset(metadata)
    for key in expected:
        record = metadata[key]
        assert (
            record["source"] == "TRUST_INTELLIGENCE"
            or key in {"historical_trust_state_timeline", "trust_observations", "revalidation_graph"}
        )
        if key == "revalidation_graph":
            assert record["owner"] == "TEMPORAL_TRUST"
        assert record["basis"]
        assert record["methodology_version"]
        assert "limitations" in record


def test_phase3_stability_and_trend_use_retained_history_only():
    result = TrustIntelligenceService.synthesize(
        pillar_states=_pillars(verification_state="ESTABLISHED"),
        historical_states=[
            {
                "current_trust_state": "LIMITED",
                "confidence": "MODERATE",
                "readiness": "CONDITIONAL",
                "snapshot_generated_at": "2026-10-02T00:00:00+00:00",
                "timestamp_basis": "CANONICAL_TI_SNAPSHOT_EFFECTIVE_AT",
                "methodology_version": TrustIntelligenceService.METHODOLOGY_VERSION,
            },
            {
                "current_trust_state": "LIMITED",
                "confidence": "MODERATE",
                "readiness": "CONDITIONAL",
                "snapshot_generated_at": "2026-10-03T00:00:00+00:00",
                "timestamp_basis": "CANONICAL_TI_SNAPSHOT_EFFECTIVE_AT",
                "methodology_version": TrustIntelligenceService.METHODOLOGY_VERSION,
            },
        ],
        generated_at="2026-10-04T00:00:00+00:00",
    )
    analytics = TrustIntelligenceService.build_elite_analytics(result)
    assert analytics["stability"]["history_depth"] == 2
    assert analytics["stability"]["state_transition_count"] == 1
    assert analytics["trend"]["trend"] == "NOT_ESTABLISHED"
    assert analytics["trend"]["prior_state"] == "LIMITED"


def test_phase3_historical_timeline_is_temporal_state_history_and_observations_remain_distinct():
    result = TrustIntelligenceService.synthesize(
        pillar_states=_pillars(verification_state="ESTABLISHED"),
        historical_states=[
            {
                "event_id": "tevt:1",
                "current_trust_state": "LIMITED",
                "confidence": "MODERATE",
                "readiness": "CONDITIONAL",
                "generated_at": "2026-10-03T00:00:00+00:00",
            }
        ],
        events=[
            {
                "event_type": "IDENTITY_CHANGE",
                "source_type": "TEMPORAL_TRUST",
                "materiality": "MATERIAL",
                "effective_at": "2026-10-04T00:00:00+00:00",
            }
        ],
    )
    analytics = TrustIntelligenceService.build_elite_analytics(result)
    assert len(analytics["historical_trust_state_timeline"]) == 1
    assert analytics["historical_trust_state_timeline"][0]["current_trust_state"] == "LIMITED"
    assert len(analytics["trust_observations"]) == 1
    assert analytics["trust_observations"][0]["event_type"] == "IDENTITY_CHANGE"
    assert analytics["output_metadata"]["historical_trust_state_timeline"]["owner"] == "TEMPORAL_TRUST"
    assert analytics["output_metadata"]["trust_observations"]["owner"] == "TEMPORAL_TRUST"


def test_phase4_temporal_dataclass_boundary_and_minimum_scope_are_exposed():
    from app.services.temporal_trust_v2.models import RevalidationRequest, TemporalTrustSnapshot

    temporal = TemporalTrustSnapshot(
        claim_id=99,
        version_number=1,
        current_state="REVALIDATION_REQUIRED",
        revalidation_required=True,
        stale_since="2026-10-04T08:00:00+00:00",
        last_event_id="tevt:1",
        reasons=("VERIFICATION_CHANGED",),
        open_requests=(
            RevalidationRequest(
                request_id="reval:1",
                event_id="tevt:1",
                workspace_id=1,
                claim_id=99,
                version_number=1,
                scope="TI_DEPENDENCY_RECONSTRUCTION",
                status="OPEN",
                reasons=("lower pillar changed",),
                metadata={"affected_pillars": ("IDENTITY",)},
            ),
        ),
    )
    result = TrustIntelligenceService.synthesize(
        pillar_states=_pillars(),
        temporal_state=temporal,
    )
    context = result.metadata["temporal_context"]
    assert context["revalidation_required"] is True
    assert context["minimum_revalidation_scopes"] == ("TI_DEPENDENCY_RECONSTRUCTION",)
    assert context["affected_pillars"] == ("IDENTITY",)
    assert "SCOPE:TI_DEPENDENCY_RECONSTRUCTION" in result.state.revalidation_triggers
