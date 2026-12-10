from __future__ import annotations

from types import SimpleNamespace

from app.services.claim_operations_v2.source_metric_intelligence import (
    build_source_metric_finding_candidates,
    build_source_metric_inventory,
    claim_types_for_metric,
    source_metric_keys_for_claim,
    SOURCE_METRIC_CLAIM_APPLICABILITY,
)
from app.services.temporal_trust_v2.service import TemporalTrustService
from app.services.verification_v2.scoring.claim_evidence_scoring import (
    _source_metric_contract_coverage,
)


def _metric_record(
    *,
    value=0.25,
    eligible=True,
    mapping_status="UNMAPPED",
    native_key="account_count",
    evidence_id="metric-evidence-1",
    period_start="2026-10-01",
    period_end="2026-10-31",
):
    return SimpleNamespace(
        evidence_id=evidence_id,
        eligible=eligible,
        matched_requirements=("SOURCE_METRIC:account_count",) if eligible else (),
        excluded_reasons=() if eligible else ("SOURCE_METRIC_PERIOD_START_OUTSIDE_SCOPE",),
        metadata={
            "source_native_metric_descriptor": {
                "object_kind": "SOURCE_METRIC",
                "evidence_id": evidence_id,
                "native_key": native_key,
                "source_system_id": "mature-firm-api",
                "source_adapter_family": "INSTITUTIONAL_SOURCE_HTTPS_JSON",
                "source_schema_version": "mature-source-v1",
                "source_reported_value": value,
                "source_reported_unit": "count",
                "source_reported_currency": None,
                "period_start": period_start,
                "period_end": period_end,
                "reported_at": "2026-10-31T20:00:00Z",
                "methodology_name": "Institutional source calculation",
                "methodology_version": "1.0",
                "quantity_dimension": (
                    "COUNT" if native_key.endswith("_count") or native_key in {"account_count", "sanctions_unresolved_match_count", "active_authorized_person_count"}
                    else "PERCENT" if native_key.endswith("_pct")
                    else "RATIO" if native_key.endswith("_ratio")
                    else "MONETARY" if native_key.endswith("_usd")
                    else "UNKNOWN"
                ),
                "mapping_status": mapping_status,
                "mapping_reason": None if mapping_status == "APPROVED" else "No approved exact source-native mapping",
                "mapping_version": "TEST_MAPPING_V1" if mapping_status == "APPROVED" else None,
                "mapping_fingerprint": "test-mapping-fingerprint" if mapping_status == "APPROVED" else None,
                "target_semantic_type": "SOURCE_METRIC" if mapping_status == "APPROVED" else None,
                "claim_types": ["IDENTITY"] if mapping_status == "APPROVED" else [],
            }
        },
    )


def test_metric_applicability_is_explicit_and_unknown_keys_fail_closed() -> None:
    assert claim_types_for_metric("account_count") == ("IDENTITY",)
    assert "RISK" in claim_types_for_metric("risk_limit_utilization_ratio")
    assert claim_types_for_metric("unreviewed_custom_metric") == ()
    # Every lower claim type has a curated supporting-metric candidate set; Trust
    # Intelligence remains synthesis-only and is intentionally excluded.
    expected_claim_types = {
        "IDENTITY", "INFRASTRUCTURE", "FINANCIAL", "TRADING", "RISK",
        "GOVERNANCE", "DUE_DILIGENCE", "TRANSPARENCY", "INTEGRITY",
        "COMPLIANCE", "REPUTATION",
    }
    observed_claim_types = {claim for claims in SOURCE_METRIC_CLAIM_APPLICABILITY.values() for claim in claims}
    assert observed_claim_types == expected_claim_types
    assert all(source_metric_keys_for_claim(claim) for claim in expected_claim_types)
    assert source_metric_keys_for_claim("TRUST_INTELLIGENCE") == ()
    # Trust Intelligence synthesizes lower-pillar state; it is not a direct raw-metric consumer.
    assert "TRUST_INTELLIGENCE" not in claim_types_for_metric("account_count")


def test_inventory_withholds_values_for_metrics_outside_claim_eligibility() -> None:
    eligible = _metric_record(value=7, eligible=True)
    out_of_scope = _metric_record(
        value=999,
        eligible=False,
        evidence_id="metric-evidence-2",
        period_start="2026-03-01",
        period_end="2026-10-31",
    )
    inventory = build_source_metric_inventory(
        SimpleNamespace(records=(eligible, out_of_scope), metadata={"generated_at": "2026-11-01T00:00:00Z"}),
        claim_type="IDENTITY",
    )

    by_id = {item["evidence_id"]: item for item in inventory["items"]}
    assert by_id["metric-evidence-1"]["claim_disposition"] == "IN_SCOPE_UNMAPPED_SOURCE_METRIC"
    assert by_id["metric-evidence-1"]["source_reported_value"] == 7
    assert by_id["metric-evidence-1"]["value_disclosed"] is True
    assert by_id["metric-evidence-2"]["source_reported_value"] is None
    assert by_id["metric-evidence-2"]["value_disclosed"] is False
    assert by_id["metric-evidence-2"]["exclusion_reasons"]
    assert inventory["summary"]["eligible_source_reported_unmapped"] == 1
    assert inventory["summary"]["unmapped_candidates"] >= 1


def test_unmapped_source_metric_can_appear_only_in_diagnostic_graph_lane() -> None:
    metric = _metric_record(value=7, eligible=True, mapping_status="UNMAPPED", native_key="account_count")
    inventory = build_source_metric_inventory(
        SimpleNamespace(records=(metric,), metadata={"generated_at": "2026-10-31T21:00:00Z"}),
        claim_type="IDENTITY",
    )

    item = inventory["items"][0]
    assert item["diagnostic_visualization_state"] == "SOURCE_REPORTED_DIAGNOSTIC_ONLY"
    assert item["diagnostic_visualization_mode"] == "INDEPENDENT_OBSERVATION_DOTS"
    assert item["diagnostic_visualization_graphable"] is True
    assert "EXACT_SOURCE_NATIVE_MAPPING_NOT_APPROVED" in item["diagnostic_visualization_reasons"]
    # The diagnostic view must not weaken any authoritative eligibility gate.
    assert item["mapping_status"] == "UNMAPPED"
    assert item["eligible_for_claim"] is False
    assert inventory["summary"]["eligible_supporting"] == 0
    assert inventory["summary"]["diagnostic_graphable_source_reported_observations"] == 1
    assert build_source_metric_finding_candidates(inventory, claim_type="IDENTITY") == ()


def test_out_of_scope_source_metric_is_not_diagnostic_graphable_or_disclosed() -> None:
    metric = _metric_record(
        value=999, eligible=False, mapping_status="UNMAPPED", evidence_id="metric-outside-scope",
        period_start="2026-03-01", period_end="2026-03-31",
    )
    inventory = build_source_metric_inventory(
        SimpleNamespace(records=(metric,), metadata={}), claim_type="IDENTITY"
    )

    item = inventory["items"][0]
    assert item["scope_eligible"] is False
    assert item["value_disclosed"] is False
    assert item["source_reported_value"] is None
    assert item["diagnostic_visualization_state"] == "WITHHELD_SCOPE_OR_VALUE"
    assert item["diagnostic_visualization_graphable"] is False


def test_approved_eligible_source_metric_stays_on_existing_authoritative_analytics_lane() -> None:
    metric = _metric_record(
        value=7, eligible=True, mapping_status="APPROVED", native_key="account_count"
    )
    inventory = build_source_metric_inventory(
        SimpleNamespace(records=(metric,), metadata={}), claim_type="IDENTITY"
    )

    item = inventory["items"][0]
    assert item["claim_disposition"] == "ELIGIBLE_SUPPORTING"
    assert item["eligible_for_claim"] is True
    assert item["diagnostic_visualization_state"] == "AUTHORITATIVE_ANALYTICS_LANE"
    assert item["diagnostic_visualization_graphable"] is False



def test_source_metric_findings_require_approved_mapping_and_eligibility() -> None:
    metric = _metric_record(
        value=2,
        eligible=True,
        mapping_status="APPROVED",
        native_key="sanctions_unresolved_match_count",
    )
    inventory = build_source_metric_inventory(
        SimpleNamespace(records=(metric,), metadata={}),
        claim_type="IDENTITY",
    )
    candidates = build_source_metric_finding_candidates(inventory, claim_type="IDENTITY")
    assert len(candidates) == 1
    assert candidates[0]["rule_id"] == "IDENTITY_SANCTIONS_MATCH_REVIEW"
    assert candidates[0]["source_reported_only"] is True

    unmapped = _metric_record(
        value=2,
        eligible=True,
        mapping_status="UNMAPPED",
        native_key="sanctions_unresolved_match_count",
    )
    unmapped_inventory = build_source_metric_inventory(
        SimpleNamespace(records=(unmapped,), metadata={}),
        claim_type="IDENTITY",
    )
    assert build_source_metric_finding_candidates(unmapped_inventory, claim_type="IDENTITY") == ()


def test_tvs_source_metric_support_dimension_is_na_when_no_eligible_metric_exists() -> None:
    result = _source_metric_contract_coverage(
        [{"evidence_type": "SOURCE_METRIC", "source_metric_keys": ["account_count", "ownership_percentage"]}],
        [],
    )
    assert result["coverage_ratio"] is None
    assert result["scoring_state"] == "NO_ELIGIBLE_SUPPORTING_METRICS"


def test_temporal_trust_tracks_source_metric_measurement_fingerprint() -> None:
    def make_bundle(value, scope=None, mapping_version="1.0", producer_version="2.0"):
        return SimpleNamespace(
            calculation_run_id="calc-1",
            composite_snapshot_id="snapshot-1",
            normalized_calculation_context=None,
            evidence={
                "source_metrics": [
                    {
                        "canonical_evidence_id": "metric-evidence-1",
                        "metadata": {
                            "source_native_metric_descriptor": {
                                "object_kind": "SOURCE_METRIC",
                                "native_key": "account_count",
                                "source_system_id": "mature-firm-api",
                                "source_schema_version": "mature-source-v1",
                                "metric_definition_id": "ACCOUNT_COUNT_V1",
                                "source_reported_value": value,
                                "source_reported_unit": "count",
                                "source_reported_currency": None,
                                "period_start": "2026-10-01",
                                "period_end": "2026-10-31",
                                "reported_at": "2026-10-31T20:00:00Z",
                                "methodology_name": "Source inventory",
                                "methodology_version": "1.0",
                                "scope": scope if scope is not None else {"fund_id": "FUND-1"},
                                "provider_source_context_id": "psc-test-1",
                                "source_environment": "TEST",
                                "producer": "test-firm",
                                "producer_version": producer_version,
                                "mapping_status": "APPROVED",
                                "mapping_version": mapping_version,
                                "mapping_fingerprint": "mapping-fingerprint-1",
                                "target_semantic_type": "SOURCE_METRIC",
                                "claim_types": ["IDENTITY"],
                            }
                        },
                    }
                ]
            },
            evidence_reasoning_context=None,
            trust_intelligence=None,
        )

    first = TemporalTrustService.dependency_keys_for_bundle(
        workspace_id=1, claim_id=48, version_number=1, bundle=make_bundle(7)
    )
    changed = TemporalTrustService.dependency_keys_for_bundle(
        workspace_id=1, claim_id=48, version_number=1, bundle=make_bundle(8)
    )
    changed_scope = TemporalTrustService.dependency_keys_for_bundle(
        workspace_id=1,
        claim_id=48,
        version_number=1,
        bundle=make_bundle(7, scope={"fund_id": "FUND-2"}),
    )
    changed_mapping = TemporalTrustService.dependency_keys_for_bundle(
        workspace_id=1,
        claim_id=48,
        version_number=1,
        bundle=make_bundle(7, mapping_version="1.1"),
    )
    first_metric = next(item for item in first if item.dependency_type == "SOURCE_METRIC_OBSERVATION")
    changed_metric = next(item for item in changed if item.dependency_type == "SOURCE_METRIC_OBSERVATION")
    changed_scope_metric = next(item for item in changed_scope if item.dependency_type == "SOURCE_METRIC_OBSERVATION")
    changed_mapping_metric = next(item for item in changed_mapping if item.dependency_type == "SOURCE_METRIC_OBSERVATION")
    assert first_metric.dependency_key == changed_metric.dependency_key
    assert first_metric.metadata["observation_fingerprint"] != changed_metric.metadata["observation_fingerprint"]
    assert first_metric.metadata["observation_fingerprint"] != changed_scope_metric.metadata["observation_fingerprint"]
    assert first_metric.metadata["observation_fingerprint"] != changed_mapping_metric.metadata["observation_fingerprint"]
    assert any(item.dependency_type == "PSC" and item.dependency_key == "psc:psc-test-1" for item in first)

    family, scope, _ = TemporalTrustService.classify_trigger(
        event_type="SOURCE_METRIC_VALUE_CHANGED",
        dependency_type="SOURCE_METRIC_OBSERVATION",
    )
    assert family == "ANALYTICAL"
    assert scope == "ANALYTICS_REBUILD"


def test_tvs_metric_bonus_is_positive_only_and_requires_approved_claim_mapping() -> None:
    from app.services.verification_v2.scoring.claim_evidence_scoring import score_claim_evidence

    def context(metric_records):
        account = SimpleNamespace(evidence_type="ACCOUNT", source="registry", metadata={})
        return SimpleNamespace(
            scope=SimpleNamespace(metadata={"claim_type": "IDENTITY"}),
            evidence_profile=SimpleNamespace(
                metadata={"v2_claim_analytical_contract": {"requirements": [
                    {"evidence_type": "ACCOUNT", "role": "PRIMARY"},
                    {"evidence_type": "SOURCE_METRIC", "role": "SUPPORTING", "source_metric_keys": ["account_count", "ownership_percentage"]},
                ]}},
                evidence_type_counts={"ACCOUNT": 1},
            ),
            eligible_evidence_records=(account, *metric_records),
            authority_context={"state": "NOT_REQUIRED"},
            freshness_context={"state": "NOT_REQUIRED"},
            reconciliation_context={"state": "NOT_REQUIRED"},
        )

    unmapped = _metric_record(value=7, eligible=True, mapping_status="UNMAPPED")
    approved = _metric_record(value=7, eligible=True, mapping_status="APPROVED")
    base = score_claim_evidence(context([]))
    with_unmapped = score_claim_evidence(context([unmapped]))
    with_approved = score_claim_evidence(context([approved]))
    assert with_unmapped["earned_points"] == base["earned_points"]
    # Source metrics cannot change the base evidence score's denominator; only
    # an approved, claim-applicable, eligible metric can add the separate bonus.
    assert with_unmapped["pre_source_metric_bonus_score"] == base["pre_source_metric_bonus_score"]
    assert with_approved["pre_source_metric_bonus_score"] == base["pre_source_metric_bonus_score"]
    assert with_approved["earned_points"] >= base["earned_points"]
    assert with_approved["source_metric_contribution"]["absence_penalty"] == 0.0

    # An approved source mapping without an explicit claim-type declaration is
    # not eligible to contribute a TVS bonus to the current claim.
    undeclared_claim = _metric_record(value=7, eligible=True, mapping_status="APPROVED")
    undeclared_claim.metadata["source_native_metric_descriptor"]["claim_types"] = []
    with_undeclared_claim = score_claim_evidence(context([undeclared_claim]))
    assert with_undeclared_claim["earned_points"] == base["earned_points"]
    assert with_undeclared_claim["source_metric_contribution"]["bonus_points"] == 0.0

    # The inventory must not silently fold an approved but claim-unscoped rule into
    # the unmapped/eligible population. It receives an explicit disposition.
    unmapped_claim_types = _metric_record(value=7, eligible=True, mapping_status="APPROVED")
    unmapped_claim_types.metadata["source_native_metric_descriptor"]["claim_types"] = []
    inventory = build_source_metric_inventory(
        SimpleNamespace(records=(unmapped_claim_types,), metadata={}), claim_type="IDENTITY"
    )
    assert inventory["items"][0]["claim_disposition"] == "APPROVED_MAPPING_CLAIM_APPLICABILITY_MISSING"
    assert inventory["summary"]["mapping_applicability_missing"] == 1
    assert inventory["summary"]["unmapped_candidates"] == 0


def test_identity_source_metric_control_requires_approved_mapping_and_valid_dimension() -> None:
    metric = _metric_record(
        value=100, eligible=True, mapping_status="APPROVED", native_key="kyc_refresh_completion_pct"
    )
    metric.metadata["source_native_metric_descriptor"]["quantity_dimension"] = "PERCENT"
    inventory = build_source_metric_inventory(SimpleNamespace(records=(metric,), metadata={}), claim_type="IDENTITY")
    candidates = build_source_metric_finding_candidates(inventory, claim_type="IDENTITY")
    assert len(candidates) == 1
    assert candidates[0]["finding_category"] == "OBSERVED_CONTROL"
    assert candidates[0]["source_reported_only"] is True

    bad_dimension = _metric_record(
        value=100, eligible=True, mapping_status="APPROVED", native_key="kyc_refresh_completion_pct"
    )
    bad_dimension.metadata["source_native_metric_descriptor"]["quantity_dimension"] = "COUNT"
    bad_inventory = build_source_metric_inventory(SimpleNamespace(records=(bad_dimension,), metadata={}), claim_type="IDENTITY")
    assert build_source_metric_finding_candidates(bad_inventory, claim_type="IDENTITY") == ()


def test_tvs_source_metric_mapping_without_version_fingerprint_or_target_is_not_eligible() -> None:
    def contract_context(metric=None):
        account = SimpleNamespace(evidence_type="ACCOUNT", source="registry", metadata={})
        eligible_records = (account,) if metric is None else (account, metric)
        return SimpleNamespace(
            scope=SimpleNamespace(metadata={"claim_type": "IDENTITY"}),
            evidence_profile=SimpleNamespace(
                metadata={"v2_claim_analytical_contract": {"requirements": [
                    {"evidence_type": "ACCOUNT", "role": "PRIMARY"},
                    {"evidence_type": "SOURCE_METRIC", "role": "SUPPORTING", "source_metric_keys": ["account_count"]},
                ]}},
                evidence_type_counts={"ACCOUNT": 1},
            ),
            eligible_evidence_records=eligible_records,
            authority_context={"state": "NOT_REQUIRED"},
            freshness_context={"state": "NOT_REQUIRED"},
            reconciliation_context={"state": "NOT_REQUIRED"},
        )

    from app.services.verification_v2.scoring.claim_evidence_scoring import score_claim_evidence
    metric = _metric_record(value=7, eligible=True, mapping_status="APPROVED")
    descriptor = metric.metadata["source_native_metric_descriptor"]
    descriptor["mapping_fingerprint"] = None
    descriptor["target_semantic_type"] = None
    # Compare the same single raw ACCOUNT record with and without the invalid
    # metric. A rejected metric must not enter the raw-evidence denominator.
    baseline = score_claim_evidence(contract_context())
    scored = score_claim_evidence(contract_context(metric))
    assert scored["earned_points"] == baseline["earned_points"]
    assert scored["source_metric_contribution"]["bonus_points"] == 0.0


def test_inventory_separates_scope_eligibility_from_requirement_mismatch() -> None:
    metric = _metric_record(value=14, eligible=False, mapping_status="UNMAPPED")
    metric.excluded_reasons = ("CLAIM_TYPE_EVIDENCE_MAPPING_MISMATCH",)
    metric.metadata["source_metric_scope_eligible"] = True
    metric.metadata["source_metric_scope_exclusion_reason"] = None

    inventory = build_source_metric_inventory(
        SimpleNamespace(records=(metric,), metadata={}), claim_type="IDENTITY"
    )
    item = inventory["items"][0]

    assert item["scope_eligible"] is True
    assert item["scope_status"] == "IN_SCOPE"
    assert item["source_reported_value"] == 14
    assert item["value_disclosed"] is True
    assert item["eligible_for_claim"] is False
    assert item["claim_disposition"] == "IN_SCOPE_UNMAPPED_SOURCE_METRIC"


def test_inventory_withholds_source_metric_when_scope_is_unresolved() -> None:
    metric = _metric_record(value=88, eligible=False, mapping_status="APPROVED")
    metric.metadata["source_metric_scope_eligible"] = False
    metric.metadata["source_metric_scope_exclusion_reason"] = "TIMESTAMP_REQUIRED_FOR_CLAIM_SCOPE"
    metric.excluded_reasons = ("TIMESTAMP_REQUIRED_FOR_CLAIM_SCOPE", "CLAIM_TYPE_EVIDENCE_MAPPING_MISMATCH")

    inventory = build_source_metric_inventory(
        SimpleNamespace(records=(metric,), metadata={}), claim_type="IDENTITY"
    )
    item = inventory["items"][0]

    assert item["scope_eligible"] is False
    assert item["scope_status"] == "SCOPE_UNRESOLVED"
    assert item["source_reported_value"] is None
    assert item["value_disclosed"] is False
    assert "TIMESTAMP_REQUIRED_FOR_CLAIM_SCOPE" in item["exclusion_reasons"]
