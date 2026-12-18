"""Regression coverage for source-adaptive inventory transport and scope boundaries."""
from __future__ import annotations

from app.services.claim_operations_v2.source_metric_intelligence import build_source_metric_inventory
from app.services.claim_operations_v2.claim_service import (
    _compact_source_metric_inventory_for_ti_projection,
)


def _eligibility(*, scope_eligible: bool = True):
    attribute = {
        "field": "confidence_interval",
        "display_label": "Confidence Interval",
        "source_container": "source_metric",
        "source_reported_value": {"lower": 0.02, "upper": 0.05, "refresh_token": "must-not-pass"},
        "value_type": "OBJECT",
        "presentation_role": "SOURCE_REPORTED_DETAIL",
        "semantic_status": "NOT_INFERRED_FROM_FIELD_NAME",
        "display_only": True,
        "requirement_eligible": False,
    }
    descriptor = {
        "contract_version": "SOURCE-NATIVE-V2",
        "object_kind": "SOURCE_METRIC",
        "evidence_id": "metric-source-001",
        "native_key": "reported_var",
        "source_system_id": "risk-provider",
        "source_adapter_family": "institutional_source_adapter",
        "source_schema_version": "risk-v4",
        "source_environment": "PRODUCTION",
        "source_reported_value": 0.035,
        "source_reported_unit": "ratio",
        "quantity_dimension": "RATIO",
        "quantity_dimension_conflict": False,
        "source_reported_period_semantics": "MONTH_END",
        "period_semantics": "TRAILING_WINDOW",
        "mapping_status": "APPROVED",
        "mapping_version": "1.0.0",
        "mapping_fingerprint": "a" * 64,
        "target_semantic_type": "SOURCE_METRIC",
        "claim_types": ("RISK",),
        "evidence_role": "SUPPORTING",
        "source_attributes": (attribute,),
        "period_start": "2026-01-01",
        "period_end": "2026-01-31",
        "reported_at": "2026-02-01T00:00:00Z",
    }
    record = {
        "evidence_id": "metric-source-001",
        "eligible": False,
        "matched_requirements": (),
        "excluded_reasons": ("CLAIM_TYPE_EVIDENCE_MAPPING_MISMATCH",),
        "metadata": {
            "source_native_metric_descriptor": descriptor,
            "source_metric_scope_eligible": scope_eligible,
            "source_metric_scope_exclusion_reason": (
                None if scope_eligible else "OUTSIDE_ACCOUNT_SCOPE"
            ),
        },
    }
    return {"records": (record,), "metadata": {"generated_at": "2026-12-15T00:00:00Z"}}


def test_source_metric_inventory_preserves_adaptive_details_and_period_semantics():
    inventory = build_source_metric_inventory(_eligibility(), claim_type="RISK")
    item = inventory["items"][0]

    assert item["source_reported_period_semantics"] == "MONTH_END"
    assert item["approved_mapping_period_semantics"] == "TRAILING_WINDOW"
    assert item["source_attributes"][0]["field"] == "confidence_interval"
    assert item["source_attributes"][0]["display_only"] is True
    assert item["source_attributes"][0]["requirement_eligible"] is False
    assert inventory["summary"]["source_adaptive_attributes_disclosed"] == 1


def test_source_metric_inventory_withholds_adaptive_details_outside_scope():
    inventory = build_source_metric_inventory(_eligibility(scope_eligible=False), claim_type="RISK")
    item = inventory["items"][0]

    assert item["scope_eligible"] is False
    assert item["source_reported_value"] is None
    assert item["source_attributes"] == ()


def test_ti_projection_compactor_preserves_only_display_only_attributes_and_scope():
    inventory = build_source_metric_inventory(_eligibility(), claim_type="RISK")
    # Simulate malformed persisted JSONB to prove the projection boundary does
    # not trust stale or provider-originated presentation flags.
    inventory["items"][0]["source_attributes"] = tuple(inventory["items"][0]["source_attributes"]) + (
        {
            "field": "api_token",
            "source_reported_value": "do-not-display",
            "display_only": True,
            "requirement_eligible": False,
        },
        {
            "field": "promoted_metric",
            "source_reported_value": 0.99,
            "display_only": True,
            "requirement_eligible": True,
        },
    )
    projection = _compact_source_metric_inventory_for_ti_projection(inventory)
    item = projection["items"][0]

    assert [attribute["field"] for attribute in item["source_attributes"]] == ["confidence_interval"]
    assert item["source_attributes"][0]["display_only"] is True
    assert item["source_attributes"][0]["requirement_eligible"] is False
    # Nested credential-like properties are filtered again at the compact boundary.
    assert "refresh_token" not in item["source_attributes"][0]["source_reported_value"]


def test_ti_projection_compactor_does_not_forward_attributes_from_out_of_scope_rows():
    inventory = build_source_metric_inventory(_eligibility(scope_eligible=False), claim_type="RISK")
    projection = _compact_source_metric_inventory_for_ti_projection(inventory)

    assert projection["items"][0]["source_attributes"] == ()
