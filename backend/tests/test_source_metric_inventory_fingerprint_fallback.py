from app.services.claim_operations_v2.source_metric_intelligence import (
    build_source_metric_inventory,
)


def test_source_metric_inventory_fingerprints_missing_evidence_id() -> None:
    descriptor = {
        "object_kind": "SOURCE_METRIC",
        "native_key": "net_asset_value",
        "source_system_id": "provider-x",
        "source_schema_version": "schema-1",
        "source_reported_value": 125.5,
        "source_reported_unit": "USD",
        "source_reported_currency": "USD",
        "scope": {"portfolio_id": "portfolio-1"},
    }
    record = {
        "evidence_id": None,
        "metadata": {"source_native_metric_descriptor": descriptor},
        "eligible": False,
        "matched_requirements": (),
        "excluded_reasons": (),
    }
    eligibility = {"records": (record,), "metadata": {}}

    inventory = build_source_metric_inventory(eligibility, claim_type="FINANCIAL")

    assert len(inventory["items"]) == 1
    assert inventory["items"][0]["evidence_id"] is None
    assert inventory["items"][0]["source_reported_value"] == 125.5
