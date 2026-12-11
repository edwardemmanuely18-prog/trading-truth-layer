"""Regression tests for the canonical Institutional State event-time monitor.

The tests enforce the source chronology boundary: only timezone-aware canonical
TI snapshot timestamps can position observations or establish temporal links.
Temporal Trust ledger-recorded time is retained for audit inspection only.
"""
from __future__ import annotations

from types import SimpleNamespace

from app.services.trust_intelligence_v2.graph_projection import TIEliteGraphProjector
from app.services.trust_intelligence_v2.institutional_state import _comparison_payload
from app.services.trust_intelligence_v2.service import TrustIntelligenceService
from app.services.trust_intelligence_v2.profiles import TRUST_INTELLIGENCE_PILLARS


METHODOLOGY = "TI-ELITE-V2-STATE-1.0"


def _snapshot(**overrides):
    values = {
        "generated_at": "2026-11-07T10:00:00+03:00",
        "current_state": "LIMITED",
        "confidence": "MODERATE",
        "readiness_state": "CONDITIONAL",
        "stability": None,
        "trend": None,
        "state_id": "ti-state-current",
        "claim_id": 61,
        "version_number": 1,
        "methodology_version": METHODOLOGY,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _history_event(*, timestamp, state="LIMITED", **overrides):
    values = {
        "event_id": "tt-event-1",
        "state_id": "ti-state-history-1",
        "timestamp": timestamp,
        "timestamp_basis": "CANONICAL_TI_SNAPSHOT_EFFECTIVE_AT",
        "current_trust_state": state,
        "confidence": "MODERATE",
        "readiness": "CONDITIONAL",
        "stability": None,
        "trend": None,
        "methodology_version": METHODOLOGY,
        "claim_id": 61,
        "version_number": 1,
    }
    values.update(overrides)
    return values


def _pillars():
    result = {}
    for index, pillar in enumerate(TRUST_INTELLIGENCE_PILLARS, start=1):
        result[pillar] = {
            "claim_id": index,
            "version_number": 1,
            "claim_status": "LOCKED",
            "snapshot_state": "CURRENT",
            "snapshot_id": f"ucs:{pillar.lower()}",
            "snapshot_generated_at": "2026-11-06T00:00:00+03:00",
            "verification_state": "ESTABLISHED",
            "verification_band": "ESTABLISHED",
            "certificate_id": f"cert:{pillar.lower()}",
            "verification_verified_at": "2026-11-06T00:00:00+03:00",
            "analytics_materialized": True,
        }
    return result


def test_monitor_preserves_all_five_retained_events_and_separates_unplaced_records():
    history = (
        _history_event(timestamp="2026-11-01T10:00:00+03:00", event_id="event-dated"),
        _history_event(
            timestamp="2026-11-02T10:00:00+03:00",
            event_id="event-ledger-only",
            timestamp_basis="TEMPORAL_TRUST_LEDGER_RECORDED_AT",
            ledger_recorded_at="2026-11-02T10:05:00+03:00",
        ),
        _history_event(
            timestamp="2026-11-03T10:00:00+03:00",
            event_id="event-no-basis",
            timestamp_basis=None,
        ),
        _history_event(
            timestamp=None,
            event_id="event-no-time",
            timestamp_basis="NOT_SUPPLIED",
            ledger_recorded_at="2026-11-04T10:05:00+03:00",
        ),
        _history_event(
            timestamp=None,
            event_id="event-no-effective-time",
            timestamp_basis="NOT_SUPPLIED",
        ),
    )
    graph = TIEliteGraphProjector._institutional_trust_state_timeline(
        state=SimpleNamespace(),
        snapshot=_snapshot(),
        history=history,
    )

    manifest = graph["history_manifest"]
    assert len(graph["series"]) == 6  # five retained events plus current snapshot
    assert manifest["retained_history_event_count"] == 5
    assert manifest["historical_time_axis_eligible_count"] == 1
    assert manifest["current_snapshot_time_axis_eligible"] is True
    assert manifest["total_time_axis_eligible_count"] == 2
    assert manifest["not_placed_on_time_axis_count"] == 4
    assert manifest["connection_eligibility"]["status"] == "NOT_ESTABLISHED"

    ledger_only = next(item for item in graph["series"] if item["event_id"] == "event-ledger-only")
    assert ledger_only["timestamp"] is None
    assert ledger_only["ledger_recorded_at"] == "2026-11-02T10:05:00+03:00"
    assert ledger_only["time_axis_eligible"] is False

    no_basis = next(item for item in graph["series"] if item["event_id"] == "event-no-basis")
    assert no_basis["timestamp"] is None
    assert no_basis["timestamp_basis"] == "NOT_SUPPLIED"


def test_missing_stability_and_trend_are_not_replaced_with_synthetic_markers():
    graph = TIEliteGraphProjector._institutional_trust_state_timeline(
        state=SimpleNamespace(),
        snapshot=_snapshot(stability=None, trend=None),
        history=(_history_event(timestamp="2026-11-06T10:00:00+03:00", stability=None, trend=None),),
    )
    assert graph["series"][0]["stability"] is None
    assert graph["series"][0]["trend"] is None
    assert graph["series"][-1]["stability"] is None
    assert graph["series"][-1]["trend"] is None


def test_chronological_connection_requires_complete_ordered_same_methodology_records():
    graph = TIEliteGraphProjector._institutional_trust_state_timeline(
        state=SimpleNamespace(),
        snapshot=_snapshot(),
        history=(
            _history_event(timestamp="2026-11-05T10:00:00+03:00"),
        ),
    )
    assert graph["graph_type"] == "CATEGORICAL_EVENT_TIME_SWIMLANE"
    assert graph["history_manifest"]["connection_eligibility"]["status"] == "ESTABLISHED"

    reversed_graph = TIEliteGraphProjector._institutional_trust_state_timeline(
        state=SimpleNamespace(),
        snapshot=_snapshot(generated_at="2026-11-04T10:00:00+03:00"),
        history=(
            _history_event(timestamp="2026-11-05T10:00:00+03:00"),
        ),
    )
    assert reversed_graph["history_manifest"]["connection_eligibility"]["status"] == "NOT_ESTABLISHED"
    assert "SOURCE_RECORD_ORDER_IS_NOT_STRICTLY_CHRONOLOGICAL" in reversed_graph["history_manifest"]["connection_eligibility"]["reasons"]


def test_history_timestamp_without_explicit_basis_is_not_promoted_to_canonical_time():
    temporal = TrustIntelligenceService._temporal_context(
        temporal_state=None,
        historical_states=(
            {
                "current_trust_state": "LIMITED",
                "generated_at": "2026-11-06T10:00:00+03:00",
                "methodology_version": METHODOLOGY,
            },
        ),
    )
    assert temporal["prior_generated_at"] == "2026-11-06T10:00:00+03:00"
    assert temporal["prior_timestamp_basis"] == "NOT_SUPPLIED"

    comparison = TrustIntelligenceService._temporal_comparison(
        [{"current_trust_state": "LIMITED", "generated_at": "2026-11-06T10:00:00+03:00", "methodology_version": METHODOLOGY}],
        "LIMITED",
        prior_state="LIMITED",
        prior_observed_at="2026-11-06T10:00:00+03:00",
        prior_timestamp_basis="NOT_SUPPLIED",
        current_observed_at="2026-11-07T10:00:00+03:00",
        current_timestamp_basis="CANONICAL_TI_SNAPSHOT_GENERATED_AT",
        prior_methodology_version=METHODOLOGY,
        current_methodology_version=METHODOLOGY,
    )
    assert comparison["comparison_status"] == "NOT_ESTABLISHED"


def test_pairwise_state_comparison_requires_current_snapshot_later_than_prior():
    comparison = TrustIntelligenceService._temporal_comparison(
        [],
        "LIMITED",
        prior_state="LIMITED",
        prior_observed_at="2026-11-07T10:00:00+03:00",
        prior_timestamp_basis="CANONICAL_TI_SNAPSHOT_EFFECTIVE_AT",
        current_observed_at="2026-11-07T10:00:00+03:00",
        current_timestamp_basis="CANONICAL_TI_SNAPSHOT_GENERATED_AT",
        prior_methodology_version=METHODOLOGY,
        current_methodology_version=METHODOLOGY,
    )
    assert comparison["comparison_status"] == "NOT_ESTABLISHED"
    assert any("strictly later" in item for item in comparison["limitations"])




def test_compact_state_comparison_does_not_establish_reversed_or_equal_snapshot_times():
    state = SimpleNamespace(
        stability="STABLE",
        current_state="LIMITED",
        methodology_version=METHODOLOGY,
    )
    snapshot = SimpleNamespace(generated_at="2026-11-06T10:00:00+03:00")
    temporal = {
        "prior_state": "LIMITED",
        "prior_generated_at": "2026-11-07T10:00:00+03:00",
        "prior_timestamp_basis": "CANONICAL_TI_SNAPSHOT_EFFECTIVE_AT",
        "prior_methodology_version": METHODOLOGY,
    }
    result = _comparison_payload(state, snapshot, {}, temporal)
    assert result["comparison_status"] == "NOT_ESTABLISHED"
    assert result["state"] == "NOT_ESTABLISHED"


def test_ti02_subdomain_contains_the_same_canonical_monitoring_graph():
    historical = _history_event(timestamp="2026-11-06T10:00:00+03:00", event_id="prior-event")
    result = TrustIntelligenceService.synthesize(
        pillar_states=_pillars(),
        historical_states=(historical,),
        generated_at="2026-11-07T10:00:00+03:00",
        workspace_id=1,
        claim_id=61,
        version_number=1,
    )
    snapshot = TrustIntelligenceService.to_canonical_snapshot(
        result,
        workspace_id=1,
        claim_id=61,
        version_number=1,
        generated_at="2026-11-07T10:00:00+03:00",
    )
    analytics = TrustIntelligenceService.build_elite_analytics(result, snapshot=snapshot)
    ti02 = analytics["subdomains"]["TI-02"]
    graph = ti02["institutional_monitoring_graph"]
    assert graph["graph_type"] == "CATEGORICAL_EVENT_TIME_SWIMLANE"
    assert graph["history_manifest"]["retained_history_event_count"] == 1
    assert len(graph["series"]) == 2
