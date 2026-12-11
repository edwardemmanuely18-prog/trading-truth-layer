from __future__ import annotations

from app.services.verification_v2.scoring.aggregate_score_engine import (
    CANONICAL_COMPONENT_KEYS,
    VerificationAggregateEngine,
)
from app.services.verification_v2.scoring.models import ScoringWeightSnapshot
from app.services.verification_v2.verification_models import ComponentResult


def test_aggregate_projection_preserves_evidence_source_metric_trace_without_recalculation() -> None:
    weights = {
        "EVIDENCE_AUTHENTICITY": 30.0,
        "INTEGRITY": 18.0,
        "GOVERNANCE": 12.0,
        "TRANSPARENCY": 8.0,
        "STABILITY": 6.0,
        "VERIFICATION_NETWORK": 8.0,
        "INDEPENDENT_REVIEW": 8.0,
        "DISPUTE_RESOLUTION": 8.0,
    }
    snapshot = ScoringWeightSnapshot(
        component_weights=weights,
        band_definitions=({"minimum": 0.0, "maximum": 100.0, "label": "Test", "code": "TEST"},),
        module_name="test-tvs-evidence-trace",
    )
    evidence_details = {
        "pre_source_metric_bonus_score": 5.5,
        "source_metric_contribution": {
            "bonus_points": 0.5,
            "bonus_cap_points": 2.0,
            "eligible_metric_key_count": 1,
            "eligible_metric_keys": ["identity_match_rate"],
            "scoring_state": "APPLIED",
        },
        "source_metric_records_excluded_from_base_traceability_denominator": 3,
        "interpretation": "Evidence metrics are source-reported support only.",
    }
    components = {}
    for name, weight_key in CANONICAL_COMPONENT_KEYS:
        components[name] = ComponentResult(
            name=name,
            status="ASSESSED",
            earned_points=6.0 if name == "evidence" else 0.0,
            maximum_points=weights[weight_key],
            details=evidence_details if name == "evidence" else {},
        )

    result = VerificationAggregateEngine(scoring_snapshot=snapshot).compute(components)
    evidence_trace = result.metadata["component_details"]["evidence"]

    assert result.verification_score == 6.0
    assert result.metadata["component_details"]["evidence"]["canonical_earned_points"] == 6.0
    assert evidence_trace["pre_source_metric_bonus_score"] == 5.5
    assert evidence_trace["source_metric_contribution"]["bonus_points"] == 0.5
    assert evidence_trace["source_metric_contribution"]["eligible_metric_keys"] == ["identity_match_rate"]
    assert evidence_trace["source_metric_records_excluded_from_base_traceability_denominator"] == 3
