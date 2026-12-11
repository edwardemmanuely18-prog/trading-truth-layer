from app.services.trust_intelligence_v2.analytical_projection import build_workspace_analytical_summary
from app.services.trust_intelligence_v2.service import TrustIntelligenceService


PILLARS = (
    "IDENTITY", "INFRASTRUCTURE", "FINANCIAL", "TRADING", "RISK", "GOVERNANCE",
    "DUE_DILIGENCE", "TRANSPARENCY", "INTEGRITY", "COMPLIANCE", "REPUTATION",
)


def _profiles(overrides=None):
    result = {pillar: {"claims": []} for pillar in PILLARS}
    result.update(overrides or {})
    return result


def _claim(claim_id, version, *, state="ASSESSED", score=72, certificate="cert-1"):
    return {
        "claim_id": claim_id,
        "version_number": version,
        "analytics": {
            "analytical_profile": {
                "observation_count": 10,
                "computed_observation_count": 6,
                "owners": {"TPS": 4, "DAS": 6},
                "verification": {
                    "state": "ASSESSED",
                    "score": score,
                    "certificate_id": certificate,
                    "components": [
                        {"component": "EVIDENCE_AUTHENTICITY", "assessment_state": state},
                        {"component": "INTEGRITY", "assessment_state": "NOT_ASSESSED"},
                    ],
                },
            }
        },
    }


def test_workspace_analytical_summary_exposes_computed_denominator_and_rate():
    result = build_workspace_analytical_summary(_profiles({
        "IDENTITY": {"claims": [_claim(11, 1)]},
        "RISK": {"claims": [_claim(22, 1, score=None, certificate=None)]},
    }))
    assert result["computed_coverage"] == {
        "numerator": 12,
        "denominator": 20,
        "percentage": 60.0,
        "basis": "COMPUTED_CANONICAL_OBSERVATIONS_OVER_ALL_CANONICAL_ANALYTICAL_OBSERVATIONS",
    }
    assert result["analytics_owners"] == {"DAS": 12, "TPS": 8}


def test_tvs_summary_counts_unique_claim_versions_and_separates_observed_from_assessed():
    repeated = _claim(11, 1, state="ASSESSED")
    result = build_workspace_analytical_summary(_profiles({
        "IDENTITY": {"claims": [repeated, repeated, _claim(11, 2, state="NOT_ASSESSED")]},
    }))
    summary = result["verification_summary"]
    assert summary["claim_version_context_count"] == 2
    assert summary["score_available_context_count"] == 2
    # Repeated certificate identifiers represent one distinct certificate.
    assert summary["distinct_certificate_count"] == 1
    evidence = next(row for row in summary["component_classes"] if row["component"] == "EVIDENCE_AUTHENTICITY")
    assert evidence["observed_count"] == 2
    assert evidence["assessment_state_counts"] == {"ASSESSED": 1, "NOT_ASSESSED": 1}
    integrity = next(row for row in summary["component_classes"] if row["component"] == "INTEGRITY")
    assert integrity["observed_count"] == 2
    assert integrity["assessment_state_counts"] == {"NOT_ASSESSED": 2}


def test_temporal_monitoring_does_not_invent_zero_requests_or_not_required_state():
    unknown = TrustIntelligenceService._temporal_context(None, [])
    assert unknown["monitoring_status"] == "NOT_ESTABLISHED"
    assert unknown["open_request_count"] is None
    assert unknown["revalidation_required"] is None

    explicit_empty_register = TrustIntelligenceService._temporal_context({"open_requests": []}, [])
    assert explicit_empty_register["monitoring_status"] == "CONTEXT_SUPPLIED"
    assert explicit_empty_register["open_request_count"] == 0
    assert explicit_empty_register["open_requests_supplied"] is True
    assert explicit_empty_register["revalidation_required"] is None

    explicit_negative_decision = TrustIntelligenceService._temporal_context({"revalidation_required": False}, [])
    assert explicit_negative_decision["monitoring_status"] == "CONTEXT_SUPPLIED"
    assert explicit_negative_decision["open_request_count"] is None
    assert explicit_negative_decision["revalidation_required"] is False

    malformed_register = TrustIntelligenceService._temporal_context({"open_requests": {}}, [])
    assert malformed_register["open_requests_supplied"] is False
    assert malformed_register["open_request_count"] is None


def test_workspace_analytical_summary_preserves_missing_monitor_counts():
    missing = build_workspace_analytical_summary(_profiles())
    assert missing["materialized_claim_versions"] is None
    assert missing["unresolved_claim_versions"] is None

    explicit_zero = build_workspace_analytical_summary(
        _profiles(),
        monitoring={
            "lower_pillar_claim_versions": 0,
            "materialized_claim_versions": 0,
            "unresolved_claim_versions": 0,
            "claim_series_count": 0,
        },
    )
    assert explicit_zero["materialized_claim_versions"] == 0
    assert explicit_zero["unresolved_claim_versions"] == 0


def test_workspace_analytical_summary_does_not_turn_missing_owner_counts_into_zero():
    missing = build_workspace_analytical_summary(_profiles({
        "IDENTITY": {"claims": [{"claim_id": 3, "version_number": 1, "analytics": {"analytical_profile": {"observation_count": 0, "computed_observation_count": 0}}}]},
    }))
    assert missing["analytics_owners"] is None
    assert missing["analytics_owners_population_complete"] is False
    assert missing["owner_count_missing_claim_versions"] == 1

    explicit_zero = build_workspace_analytical_summary(_profiles({
        "IDENTITY": {"claims": [{"claim_id": 3, "version_number": 1, "analytics": {"analytical_profile": {"observation_count": 0, "computed_observation_count": 0, "owners": {}}}}]},
    }))
    assert explicit_zero["analytics_owners"] == {}
    assert explicit_zero["analytics_owners_population_complete"] is True


def test_temporal_revalidation_boolean_is_strictly_typed():
    malformed = TrustIntelligenceService._temporal_context({"revalidation_required": "false"}, [])
    assert malformed["revalidation_required"] is None
    assert malformed["revalidation_required_supplied"] is False
    assert malformed["monitoring_status"] == "NOT_ESTABLISHED"


def test_workspace_analytical_summary_does_not_treat_missing_observation_counts_as_zero():
    result = build_workspace_analytical_summary(_profiles({
        "IDENTITY": {"claims": [{"claim_id": 99, "version_number": 1, "analytics": {"analytical_profile": {}}}]},
    }))
    assert result["total_observation_count"] is None
    assert result["computed_observation_count"] is None
    assert result["computed_coverage"]["numerator"] is None
    assert result["computed_coverage"]["denominator"] is None
    assert result["computed_coverage"]["percentage"] is None
    assert result["observation_count_missing_claim_versions"] == 1
    assert result["computed_count_missing_claim_versions"] == 1
    assert result["pillars_with_analytics"] is None
    assert result["pillars_with_analytics_population_complete"] is False


def test_workspace_analytical_summary_requires_all_eleven_pillar_populations():
    partial = build_workspace_analytical_summary({"IDENTITY": {"claims": []}})
    assert partial["claim_population_complete"] is False
    assert partial["claim_population_missing_pillars"] == 10
    assert partial["computed_coverage"]["percentage"] is None
    complete_empty = build_workspace_analytical_summary(_profiles())
    assert complete_empty["claim_population_complete"] is True
    assert complete_empty["claim_population_missing_pillars"] == 0


def test_transparent_tvs_component_outcome_counts_as_an_assessment():
    result = build_workspace_analytical_summary(_profiles({
        "TRANSPARENCY": {
            "claims": [
                {
                    "claim_id": 501,
                    "version_number": 1,
                    "analytics": {
                        "analytical_profile": {
                            "verification": {
                                "components": [
                                    {"component": "TRANSPARENCY", "assessment_state": "TRANSPARENT"},
                                    {"component": "EVIDENCE_AUTHENTICITY", "assessment_state": "NOT_ASSESSED"},
                                ]
                            }
                        }
                    },
                }
            ]
        }
    }))
    components = {row["component"]: row for row in result["verification_summary"]["component_classes"]}
    assert components["TRANSPARENCY"]["observed_count"] == 1
    assert components["TRANSPARENCY"]["assessed_count"] == 1
    assert components["TRANSPARENCY"]["not_assessed_count"] == 0
    assert components["EVIDENCE_AUTHENTICITY"]["observed_count"] == 1
    assert components["EVIDENCE_AUTHENTICITY"]["assessed_count"] == 0
    assert components["EVIDENCE_AUTHENTICITY"]["not_assessed_count"] == 1


def test_iec_inventory_is_separate_from_tps_das_computed_coverage():
    claim = _claim(701, 1)
    claim["analytics"]["source_metric_inventory"] = {
        "contract_version": "TTL_SOURCE_METRIC_INVENTORY_V3",
        "summary": {"source_metric_records": 2, "scope_eligible_values_disclosed": 1},
        "items": [
            {"evidence_id": "iec-1", "label": "NAV", "reported_at": "2026-11-01T10:00:00Z", "value_disclosed": True, "source_reported_value": 125.5},
            {"evidence_id": "iec-2", "label": "AUM", "reported_at": "2026-11-01T11:00:00Z", "value_disclosed": False, "source_reported_value": None},
        ],
    }
    result = build_workspace_analytical_summary(_profiles({"IDENTITY": {"claims": [claim]}}))
    iec = result["iec_source_metrics"]
    assert iec["status"] == "AVAILABLE"
    assert iec["items_total"] == 2
    assert iec["summary"]["source_metric_records"] == 2
    assert result["total_observation_count"] == 10
    assert result["computed_observation_count"] == 6
    assert iec["limitation"].startswith("IEC source-reported metrics are not independently verified")


def test_analytical_monitoring_counts_only_explicit_change_states_and_emits_iec_lane():
    from app.services.trust_intelligence_v2.analytical_projection import build_workspace_analytical_monitoring_timeline

    profiles = {
        "IDENTITY": {
            "claims": [
                {
                    "claim_id": 901,
                    "version_number": 1,
                    "claim_type": "IDENTITY_CLAIM",
                    "analytics": {
                        "analytical_profile": {
                            "observations": [
                                {"key": "m1", "owner": "DAS", "state": "COMPUTED", "period_end": "2026-11-01T10:00:00Z", "change_status": "UNCHANGED"},
                                {"key": "m2", "owner": "DAS", "state": "COMPUTED", "period_end": "2026-11-02T10:00:00Z", "change_status": "VALUE_CHANGED"},
                                {"key": "m3", "owner": "TPS", "state": "COMPUTED", "period_end": "2026-11-03T10:00:00Z", "change_status": "OBSERVED", "prior_value": 1},
                            ]
                        },
                        "source_metric_inventory": {
                            "contract_version": "TTL_SOURCE_METRIC_INVENTORY_V3",
                            "items": [
                                {"evidence_id": "iec-graphable", "label": "Source NAV", "reported_at": "2026-11-02T12:00:00Z", "diagnostic_visualization_graphable": True, "eligible_for_claim": True, "value_disclosed": True, "source_reported_value": 125.5, "source_reported_currency": "USD"},
                                {"evidence_id": "iec-withheld", "label": "Source AUM", "reported_at": "2026-11-02T13:00:00Z", "diagnostic_visualization_graphable": True, "eligible_for_claim": True, "value_disclosed": False, "source_reported_value": 999},
                            ],
                        },
                    },
                }
            ]
        }
    }
    result = build_workspace_analytical_monitoring_timeline(profiles)
    assert result["observation_count"] == 3
    assert result["change_count"] == 1
    assert result["change_metadata_count"] == 3
    iec = result["iec_source_metric_timeline"]
    assert iec["observation_count"] == 2
    assert iec["counted_separately_from_specialist_observations"] is True
    points = iec["pillars"][0]["points"]
    assert points[1]["value"] is None  # second item is withheld / not disclosed
    summary_items = result["iec_source_metrics"]["items"]
    withheld = next(item for item in summary_items if item["evidence_id"] == "iec-withheld")
    assert "source_reported_value" not in withheld
    assert all(point["source_reported_not_independently_verified"] is True for point in points)
