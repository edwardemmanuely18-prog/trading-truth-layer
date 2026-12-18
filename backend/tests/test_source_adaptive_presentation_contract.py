"""Regression tests for source-adaptive, display-only source details."""
from __future__ import annotations

from app.services.source_native_contract_v2 import MappingRule, describe_source_metric, describe_source_native_record


def test_native_record_exposes_unknown_safe_attributes_without_exposing_raw_payload() -> None:
    record = {
        "canonical_evidence_id": "native-001",
        "evidence_type": "INSTITUTIONAL_SOURCE_RECORD",
        "institutional_source_record_type": "RISK_SNAPSHOT_V4",
        "source_adapter_family": "institutional_source_adapter",
        "source_schema_version": "risk-v4",
        "metadata": {
            "institutional_source_fields": {
                "var_99_1d": 125000.25,
                "net_exposure": {"value": 860000, "currency": "USD", "account_number": "masked-me"},
                "scenario_labels": ["BASE", "ADVERSE"],
                "api_token": "must-not-be-presented",
            }
        },
        "raw_payload": {
            "provider_private_note": "must-not-be-presented",
            "raw_unmapped_value": 999,
        },
    }

    descriptor = describe_source_native_record(record)
    attributes = {item["field"]: item for item in descriptor["source_attributes"]}

    assert attributes["var_99_1d"]["source_reported_value"] == 125000.25
    assert attributes["net_exposure"]["source_reported_value"] == {
        "value": 860000,
        "currency": "USD",
    }
    assert attributes["scenario_labels"]["source_reported_value"] == ["BASE", "ADVERSE"]
    assert all(item["display_only"] is True for item in attributes.values())
    assert all(item["requirement_eligible"] is False for item in attributes.values())
    assert "api_token" not in attributes
    assert "provider_private_note" not in attributes
    assert "raw_unmapped_value" not in attributes


def test_source_metric_preserves_custom_metrics_and_separates_source_period_from_mapping_period() -> None:
    metric = {
        "canonical_evidence_id": "metric-001",
        "evidence_type": "SOURCE_METRIC",
        "source_adapter_family": "institutional_source_adapter",
        "source_schema_version": "schema-4",
        "source_system_id": "provider-risk-api",
        "source_environment": "TEST",
        "source_metric_key": "reported_var",
        "source_metric_value": 0.035,
        "source_metric_unit": "ratio",
        "source_metric_period_semantics": "MONTH_END",
        "metadata": {
            "source_metric": {
                "source_metric_key": "reported_var",
                "source_metric_value": 0.035,
                "source_metric_period_semantics": "MONTH_END",
                "custom_tracking_error": 0.012,
                "confidence_interval": {"lower": 0.02, "upper": 0.05, "refresh_token": "secret"},
                "client_secret": "secret",
            }
        },
    }
    rule = MappingRule(
        source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
        source_schema_version="schema-4",
        native_object_kind="SOURCE_METRIC",
        native_key="reported_var",
        target_semantic_type="SOURCE_METRIC",
        mapping_version="test-period-v1",
        approved=True,
        source_system_id="provider-risk-api",
        quantity_dimension="RATIO",
        allowed_environments=("TEST",),
        period_semantics="TRAILING_WINDOW",
        claim_types=("RISK",),
        evidence_role="SUPPORTING",
    )

    descriptor = describe_source_metric(metric, mapping_rules=(rule,))
    attributes = {item["field"]: item for item in descriptor["source_attributes"]}

    assert descriptor["source_reported_period_semantics"] == "MONTH_END"
    assert descriptor["mapping_status"] == "MAPPING_CONTRACT_MISMATCH"
    assert descriptor["period_semantics"] is None
    assert attributes["custom_tracking_error"]["source_reported_value"] == 0.012
    assert attributes["confidence_interval"]["source_reported_value"] == {
        "lower": 0.02,
        "upper": 0.05,
    }
    assert "source_metric_value" not in attributes
    assert "client_secret" not in attributes


def test_claim_evidence_detail_rows_render_adaptive_attributes_as_display_only() -> None:
    from app.services.claim_operations_v2.evidence_eligibility import ClaimEvidenceEligibilityResolver
    from app.services.claim_operations_v2.models import ClaimType

    rows, summary = ClaimEvidenceEligibilityResolver._map_evidence_details(
        obj={},
        claim_type=ClaimType.RISK,
        evidence_type="INSTITUTIONAL_SOURCE_RECORD",
        matches=(),
        custom_surface=None,
        source_native_descriptor={
            "mapping_status": "UNMAPPED",
            "source_attributes": ({
                "field": "risk_adjusted_exposure",
                "display_label": "Risk Adjusted Exposure",
                "source_container": "institutional_source_fields",
                "source_reported_value": 425000.0,
                "value_type": "NUMBER",
                "presentation_role": "SOURCE_REPORTED_DETAIL",
                "semantic_status": "NOT_INFERRED_FROM_FIELD_NAME",
                "display_only": True,
                "requirement_eligible": False,
            },),
        },
        source_attributes_disclosable=True,
    )

    adaptive = next(row for row in rows if row["field"] == "risk_adjusted_exposure")
    assert adaptive["source_reported_value"] == 425000.0
    assert adaptive["display_only"] is True
    assert adaptive["satisfies_requirement"] is False
    assert adaptive["requirement_eligible"] is False
    assert adaptive["matched_requirement_keys"] == ()
    assert summary["source_adaptive_attributes_available"] == 1
    assert summary["source_adaptive_attributes_display_only"] == 1
    assert summary["field_total"] == summary["contract_field_count"]



def test_claim_evidence_detail_rows_withhold_adaptive_attributes_without_scope_approval() -> None:
    from app.services.claim_operations_v2.evidence_eligibility import ClaimEvidenceEligibilityResolver
    from app.services.claim_operations_v2.models import ClaimType

    rows, summary = ClaimEvidenceEligibilityResolver._map_evidence_details(
        obj={},
        claim_type=ClaimType.RISK,
        evidence_type="INSTITUTIONAL_SOURCE_RECORD",
        matches=(),
        custom_surface=None,
        source_native_descriptor={
            "source_attributes": ({
                "field": "restricted_portfolio_note",
                "display_label": "Restricted Portfolio Note",
                "source_reported_value": "sensitive scope-bound detail",
                "display_only": True,
                "requirement_eligible": False,
            },),
        },
    )

    assert not any(row["field"] == "restricted_portfolio_note" for row in rows)
    assert summary["source_adaptive_attributes_available"] == 0
    assert summary["source_adaptive_attributes_withheld_for_scope"] == 1
