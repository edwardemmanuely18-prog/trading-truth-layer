"""Regression tests for canonical DEAL-to-EXECUTION semantics in UCS/IEC."""
from app.services.claim_operations_v2.models import CLAIM_EVIDENCE_MATRIX, ClaimType
from app.services.claim_operations_v2.evidence_taxonomy import semantic_types_for_evidence_type
from app.api.routes.iec_claim_acquisition import (
    _STAGING_RISK_MAPPING_ID,
    _build_staging_deal_mapping_registry,
    _build_staging_risk_mapping_registry,
    _staging_mapping_binding,
)
from app.services.institutional_evidence_connectivity.contracts.common import MetricPolicy


def _value(value):
    return str(getattr(value, "value", value)).strip().lower()


def test_trading_institutional_requirement_uses_execution_not_deal_alias():
    requirements = CLAIM_EVIDENCE_MATRIX[ClaimType.TRADING]
    institutional = [
        item for item in requirements
        if tuple(getattr(item, "source_adapter_families", ())) == ("INSTITUTIONAL_SOURCE_ADAPTER",)
        and _value(getattr(item, "origin", "")) == "acquisition"
    ]
    assert not any(_value(item.evidence_type) == "deal" for item in institutional)
    matches = [item for item in institutional if _value(item.evidence_type) == "execution"]
    assert len(matches) == 1
    assert _value(matches[0].level) == "supporting"
    assert _value(matches[0].role) == "supporting"


def test_native_deal_mapping_preserves_raw_type_but_targets_execution_requirement():
    assert semantic_types_for_evidence_type("DEAL") == ("execution", "deal")
    registry = _build_staging_deal_mapping_registry()
    mapping = registry._mappings_by_id["staging-trading-deal-fixture-v1"]
    assert mapping.record_types == ("DEAL",)
    assert _value(mapping.semantic_evidence_type) == "execution"
    assert mapping.metadata["fixture_marker"] == "SYNTHETIC_FIXTURE_ONLY"
    assert mapping.metadata["not_for_production"] is True


def test_risk_claim_exposes_narrow_raw_snapshot_plus_var_composite_requirement():
    institutional = [
        item for item in CLAIM_EVIDENCE_MATRIX[ClaimType.RISK]
        if tuple(getattr(item, "source_adapter_families", ())) == ("INSTITUTIONAL_SOURCE_ADAPTER",)
        and _value(getattr(item, "origin", "")) == "acquisition"
        and _value(getattr(item, "evidence_type", "")) == "risk_snapshot"
        and tuple(str(value).lower() for value in getattr(item, "source_metric_keys", ())) == ("var_99_1d",)
    ]
    assert len(institutional) == 1
    assert _value(institutional[0].level) == "supporting"
    assert _value(institutional[0].role) == "supporting"


def test_risk_staging_mapping_requires_raw_snapshot_and_only_var_99_1d():
    registry = _build_staging_risk_mapping_registry()
    assert len(registry._mappings_by_id) == 1
    mapping = registry._mappings_by_id[_STAGING_RISK_MAPPING_ID]
    assert mapping.claim_type == "RISK"
    assert mapping.record_types == ("RISK_SNAPSHOT",)
    assert mapping.required_fields == ("gross_exposure", "observed_at", "portfolio_id")
    assert mapping.source_metric_policy == MetricPolicy.RAW_AND_SOURCE_METRIC
    assert mapping.source_metric_keys == ("var_99_1d",)
    assert mapping.accepted_source_metric_keys == ("var_99_1d",)
    assert mapping.metadata["composite_contract"] == "RISK_SNAPSHOT_PLUS_SOURCE_VAR_99_1D"
    assert mapping.metadata["fixture_marker"] == "SYNTHETIC_FIXTURE_ONLY"
    assert mapping.metadata["not_for_production"] is True


def test_staging_mapping_binding_preserves_deal_and_adds_exact_risk_core_pair():
    deal_family, deal_registry, deal_ids = _staging_mapping_binding(
        "ttl-synthetic-institutional-source", "synthetic-schema-1.1"
    )
    assert deal_family == "TRADING_ACTIVITY"
    assert deal_ids == ("staging-trading-deal-fixture-v1",)
    assert len(deal_registry._mappings_by_id) == 1

    risk_family, risk_registry, risk_ids = _staging_mapping_binding("risk-core", "risk-v1")
    assert risk_family == "RISK_POSITION"
    assert risk_ids == (_STAGING_RISK_MAPPING_ID,)
    assert len(risk_registry._mappings_by_id) == 1

    for system_key, schema in (
        ("risk-core", "synthetic-schema-1.1"),
        ("unknown-system", "risk-v1"),
        ("ttl-synthetic-institutional-source", "risk-v1"),
    ):
        try:
            _staging_mapping_binding(system_key, schema)
        except Exception as exc:
            from fastapi import HTTPException
            assert isinstance(exc, HTTPException)
            assert exc.status_code == 403
        else:
            raise AssertionError("non-allowlisted staging system/schema pair was accepted")
