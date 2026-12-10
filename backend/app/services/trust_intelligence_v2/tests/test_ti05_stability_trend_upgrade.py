from app.services.trust_intelligence_v2.graph_projection import TIEliteGraphProjector
from app.services.trust_intelligence_v2.profiles import TRUST_INTELLIGENCE_PILLARS
from app.services.trust_intelligence_v2.service import TrustIntelligenceService


def _pillars():
    result = {}
    for index, pillar in enumerate(TRUST_INTELLIGENCE_PILLARS, start=1):
        result[pillar] = {
            "claim_id": index,
            "version_number": 1,
            "claim_status": "LOCKED",
            "snapshot_state": "CURRENT",
            "snapshot_id": f"ucs:{pillar.lower()}",
            "snapshot_generated_at": "2026-11-07T08:00:00+03:00",
            "verification_state": "ESTABLISHED",
            "verification_band": "ESTABLISHED",
            "certificate_id": f"cert:{pillar.lower()}",
            "verification_verified_at": "2026-11-07T08:00:00+03:00",
            "analytics_materialized": True,
        }
    return result


def _snapshot(history, *, generated_at="2026-11-07T08:41:00+03:00", events=(), temporal_state=None):
    result = TrustIntelligenceService.synthesize(
        pillar_states=_pillars(),
        historical_states=history,
        events=events,
        temporal_state=temporal_state,
        generated_at=generated_at,
        workspace_id=1,
        claim_id=99,
        version_number=1,
    )
    snapshot = TrustIntelligenceService.to_canonical_snapshot(
        result,
        workspace_id=1,
        claim_id=99,
        version_number=1,
        generated_at=generated_at,
    )
    return result, snapshot


def test_ti05_state_graph_uses_timestamped_history_and_keeps_event_ownership_separate():
    history = [
        {
            "event_id": "ti-history-1",
            "timestamp": "2026-11-03T08:00:00+03:00",
            "generated_at": "2026-11-03T08:00:00+03:00",
            "snapshot_generated_at": "2026-11-03T08:00:00+03:00",
            "timestamp_basis": "CANONICAL_TI_SNAPSHOT_EFFECTIVE_AT",
            "current_trust_state": "ESTABLISHED",
            "claim_id": 99,
            "version_number": 1,
            "methodology_version": TrustIntelligenceService.METHODOLOGY_VERSION,
            "ledger_recorded_at": "2026-11-03T08:05:00+03:00",
        },
        {
            "event_id": "ti-history-2",
            "timestamp": "2026-11-05T08:00:00+03:00",
            "generated_at": "2026-11-05T08:00:00+03:00",
            "snapshot_generated_at": "2026-11-05T08:00:00+03:00",
            "timestamp_basis": "CANONICAL_TI_SNAPSHOT_EFFECTIVE_AT",
            "current_trust_state": "ESTABLISHED",
            "claim_id": 99,
            "version_number": 1,
            "methodology_version": TrustIntelligenceService.METHODOLOGY_VERSION,
            "ledger_recorded_at": "2026-11-05T08:07:00+03:00",
        },
    ]
    events = [
        {
            "event_id": "temporal-event-1",
            "event_type": "IDENTITY_CHANGE",
            "source_type": "TEMPORAL_TRUST",
            "effective_at": "2026-11-04T10:00:00+03:00",
            "observed_at": "2026-11-04T10:04:00+03:00",
            "revalidation_required": True,
            "before_state": "ESTABLISHED",
            "after_state": "LIMITED",
            "affected_pillars": ["IDENTITY"],
        },
     ]
    result, snapshot = _snapshot(
        history,
        events=events,
        temporal_state={
            "last_event_id": "temporal-event-1",
            "revalidation_required": True,
            "affected_pillars": ("IDENTITY",),
        },
    )
    graphs = TIEliteGraphProjector.project(
        state=result.state,
        snapshot=snapshot,
        historical_states=history,
        observations=events,
    )

    graph = graphs["trust_stability_timeline"]
    assert graph["graph_type"] == "INSTITUTIONAL_CATEGORICAL_STEP_LINE_WITH_STABILITY_INTERVALS"
    assert graph["not_a_numeric_score"] is True
    assert graph["history_manifest"]["connection_eligibility"]["status"] == "ESTABLISHED"
    assert len(graph["series"]) == 3
    assert len(graph["stability_intervals"]) == 2
    assert all(item["status"] == "STABLE" for item in graph["stability_intervals"])

    assert "temporal_events" not in graph
    assert "market_environment" not in graph
    assert graphs["revalidation_graph"]["owner"] == "TEMPORAL_TRUST"
    assert graphs["revalidation_graph"]["required"] is True
    assert graphs["revalidation_graph"]["event_count"] == 1
    assert any(
        node.get("kind") == "TEMPORAL_EVENT" and node.get("event_id") == "temporal-event-1"
        for node in graphs["revalidation_graph"]["nodes"]
    )


def test_ti05_state_change_does_not_infer_improvement_or_deterioration():
    history = [
        {
            "event_id": "ti-history-1",
            "timestamp": "2026-11-03T08:00:00+03:00",
            "generated_at": "2026-11-03T08:00:00+03:00",
            "snapshot_generated_at": "2026-11-03T08:00:00+03:00",
            "timestamp_basis": "CANONICAL_TI_SNAPSHOT_EFFECTIVE_AT",
            "current_trust_state": "LIMITED",
            "claim_id": 99,
            "version_number": 1,
            "methodology_version": TrustIntelligenceService.METHODOLOGY_VERSION,
        }
    ]
    result, snapshot = _snapshot(history)
    assert result.state.trend == "NOT_ESTABLISHED"
    graphs = TIEliteGraphProjector.project(state=result.state, snapshot=snapshot, historical_states=history)
    graph = graphs["trust_stability_timeline"]
    assert graph["history_manifest"]["connection_eligibility"]["status"] == "ESTABLISHED"
    assert graph["transition_register"]
    assert graph["transition_register"][0]["direction"] == "NOT_INFERRED"
    assert graph["transition_register"][0]["improvement_or_deterioration"] == "NOT_ESTABLISHED"


def test_ti05_missing_methodology_keeps_points_inspectable_but_disables_line_connections():
    history = [
        {
            "event_id": "ti-history-1",
            "timestamp": "2026-11-03T08:00:00+03:00",
            "generated_at": "2026-11-03T08:00:00+03:00",
            "snapshot_generated_at": "2026-11-03T08:00:00+03:00",
            "timestamp_basis": "CANONICAL_TI_SNAPSHOT_EFFECTIVE_AT",
            "current_trust_state": "ESTABLISHED",
            "claim_id": 99,
            "version_number": 1,
            # Historical methodology deliberately absent; do not backfill it.
        }
    ]
    result, snapshot = _snapshot(history)
    graph = TIEliteGraphProjector.project(state=result.state, snapshot=snapshot, historical_states=history)["trust_stability_timeline"]
    assert graph["series"][0]["time_axis_eligible"] is True
    assert graph["series"][0]["methodology_version"] is None
    assert graph["history_manifest"]["connection_eligibility"]["status"] == "NOT_ESTABLISHED"
    assert "METHODOLOGY_IDENTITY_NOT_SUPPLIED_FOR_EVERY_OBSERVATION" in graph["history_manifest"]["connection_eligibility"]["reasons"]
    assert graph["stability_intervals"] == ()


def test_ti05_ledger_recorded_time_is_not_used_as_state_or_event_effective_time():
    history = [
        {
            "event_id": "ti-history-1",
            "observed_at": "2026-11-03T08:05:00+03:00",
            "ledger_recorded_at": "2026-11-03T08:05:00+03:00",
            "current_trust_state": "ESTABLISHED",
            "methodology_version": TrustIntelligenceService.METHODOLOGY_VERSION,
        }
    ]
    events = [
        {
            "event_id": "temporal-event-1",
            "event_type": "IDENTITY_CHANGE",
            "source_type": "TEMPORAL_TRUST",
            "observed_at": "2026-11-04T10:04:00+03:00",
        }
    ]
    result, snapshot = _snapshot(history, events=events)
    graph = TIEliteGraphProjector.project(state=result.state, snapshot=snapshot, historical_states=history, observations=events)["trust_stability_timeline"]

    retained = next(item for item in graph["series"] if item.get("historical") is True)
    assert retained["time_axis_eligible"] is False
    assert retained["timestamp"] is None
    assert retained["ledger_recorded_at"] == "2026-11-03T08:05:00+03:00"
    assert "unplaced_temporal_events" not in graph

    analytics = TrustIntelligenceService.build_elite_analytics(result, snapshot=snapshot)
    observation = analytics["trust_observations"][0]
    assert observation["event_id"] == "temporal-event-1"
    assert observation["observed_at"] == "2026-11-04T10:04:00+03:00"
    assert observation["owner"] == "TEMPORAL_TRUST"


def test_ti05_unknown_revalidation_is_not_converted_to_not_required():
    history = [
        {
            "event_id": "ti-history-1",
            "timestamp": "2026-11-03T08:00:00+03:00",
            "generated_at": "2026-11-03T08:00:00+03:00",
            "snapshot_generated_at": "2026-11-03T08:00:00+03:00",
            "timestamp_basis": "CANONICAL_TI_SNAPSHOT_EFFECTIVE_AT",
            "current_trust_state": "ESTABLISHED",
            "methodology_version": TrustIntelligenceService.METHODOLOGY_VERSION,
        }
    ]
    result, snapshot = _snapshot(history)
    unknown_graphs = TIEliteGraphProjector.project(
        state=result.state, snapshot=snapshot, historical_states=history
    )
    unknown_revalidation = unknown_graphs["revalidation_graph"]
    assert unknown_revalidation["required"] is None
    assert unknown_revalidation["determination_state"] == "NOT_ESTABLISHED"
    assert unknown_revalidation["determination_established"] is False
    assert "revalidation_required" not in unknown_graphs["trust_stability_timeline"]

    required_result, required_snapshot = _snapshot(history, temporal_state={"revalidation_required": False})
    required_graphs = TIEliteGraphProjector.project(
        state=required_result.state,
        snapshot=required_snapshot,
        historical_states=history,
    )
    required_revalidation = required_graphs["revalidation_graph"]
    assert required_revalidation["required"] is False
    assert required_revalidation["determination_state"] == "NOT_REQUIRED"
    assert required_revalidation["determination_established"] is True
