from __future__ import annotations

from app.services.claim_operations_v2.evidence_eligibility import ClaimEvidenceEligibilityResolver
from app.services.claim_operations_v2.evidence_taxonomy import semantic_types_for_evidence_type
from app.services.claim_operations_v2.models import (
    CLAIM_EVIDENCE_MATRIX,
    ClaimScope,
    ClaimType,
    EvidenceOrigin,
    EvidenceRequirementLevel,
    ScopeBoundary,
    ScopeBoundaryType,
    ScopeInclusionMode,
)

ADAPTER_FAMILY = "INSTITUTIONAL_SOURCE_ADAPTER"


def _resolve(claim_type: ClaimType, item: dict, scope: ClaimScope | None = None):
    return ClaimEvidenceEligibilityResolver().resolve(
        claim_type=claim_type,
        scope=scope or ClaimScope(),
        registry_context={"evidence": {"registry_items": [item]}},
    )


def _registry_item(
    evidence_type: str,
    *,
    key: str | None = None,
    record_type: str | None = None,
    adapter_family: str = ADAPTER_FAMILY,
) -> dict:
    metadata = {
        "origin": EvidenceOrigin.ACQUISITION.value,
        "source_adapter_family": adapter_family,
        "dispatch_family": adapter_family,
        "institutional_profile_id": "institution:test-profile",
        "source_node_id": "iec-source:test-node",
        "psc_id": "psc:test-source",
        "institutional_source_connection_id": "iec-inst-api:test-connection",
        "source_schema_version": "risk-v1",
        "institutional_source_environment": "TEST",
        "raw_payload_hash": "a" * 64,
        "institutional_source_scope": {"portfolio_id": "PORT-1", "entity_id": "FUND-1"},
    }
    if key:
        metadata.update({
            "source_system_id": "ttl-iec-wave16-sample-risk-api",
            "source_schema_version": "sample-risk-v1",
            "source_metric_key": key,
            "source_metric_id": "metric-native-1",
            "source_metric_value": 12.5,
            "source_metric_unit": "USD",
            "source_metric_period_start": "2026-10-01T00:00:00Z",
            "source_metric_period_end": "2026-10-02T00:00:00Z",
            "source_metric_reported_at": "2026-10-02T00:00:00Z",
            "source_metric_producer": "Risk Engine",
            "source_metric_methodology_name": "Historical simulation",
        })
    if record_type:
        if record_type == "RISK_SNAPSHOT":
            metadata["source_system_id"] = "ttl-iec-wave16-sample-risk-api"
            metadata["source_schema_version"] = "sample-risk-v1"
        elif record_type == "ORDER":
            metadata["source_system_id"] = "ttl-iec-lab-trading-api"
            metadata["source_schema_version"] = "trading-operations-v1"
        metadata["institutional_source_record_type"] = record_type
        metadata["institutional_source_fields"] = {"portfolio_id": "PORT-1", "exposure": 250000.0}
    return {
        "canonical_evidence_id": f"canonical:{evidence_type}:{key or record_type or '1'}",
        "evidence_type": evidence_type,
        "origin": EvidenceOrigin.ACQUISITION.value,
        "workspace_id": 1,
        "metadata": metadata,
    }


def test_institutional_risk_snapshot_maps_to_canonical_risk_supporting_requirement():
    item = _registry_item(
        "INSTITUTIONAL_SOURCE_RECORD",
        record_type="RISK_SNAPSHOT",
    )
    result = _resolve(ClaimType.RISK, item)
    record = result.records[0]
    assert record.eligible is True
    assert "RISK_SNAPSHOT" in record.matched_requirements
    assert record.metadata["source_adapter_family"] == ADAPTER_FAMILY
    assert "risk_snapshot" in record.metadata["semantic_types"]


def test_source_metric_maps_only_when_metric_key_is_allowlisted_for_claim():
    valid = _resolve(
        ClaimType.RISK,
        _registry_item("SOURCE_METRIC", key="var_99_1d"),
    ).records[0]
    invalid = _resolve(
        ClaimType.RISK,
        _registry_item("SOURCE_METRIC", key="unreviewed_manager_confidence"),
    ).records[0]
    assert valid.eligible is True
    assert "SOURCE_METRIC" in valid.matched_requirements
    assert invalid.eligible is False
    assert "CLAIM_TYPE_EVIDENCE_MAPPING_MISMATCH" in invalid.excluded_reasons


def test_institutional_adapter_family_is_enforced():
    item = _registry_item(
        "INSTITUTIONAL_SOURCE_RECORD",
        record_type="RISK_SNAPSHOT",
        adapter_family="GATEWAY_ENGINE",
    )
    record = _resolve(ClaimType.RISK, item).records[0]
    assert record.eligible is False
    assert "CLAIM_TYPE_EVIDENCE_MAPPING_MISMATCH" in record.excluded_reasons


def test_unknown_native_record_type_does_not_gain_a_claim_mapping():
    semantics = semantic_types_for_evidence_type(
        "INSTITUTIONAL_SOURCE_RECORD",
        institutional_source_record_type="UNREVIEWED_VENDOR_OBJECT",
    )
    assert semantics == ("institutional_source_record",)
    record = _resolve(
        ClaimType.RISK,
        _registry_item("INSTITUTIONAL_SOURCE_RECORD", record_type="UNREVIEWED_VENDOR_OBJECT"),
    ).records[0]
    assert record.eligible is False


def test_institutional_requirements_are_supporting_only_and_ti_does_not_acquire_raw_sources():
    for claim_type, requirements in CLAIM_EVIDENCE_MATRIX.items():
        if claim_type is ClaimType.TRUST_INTELLIGENCE:
            assert not any(getattr(req, "source_adapter_families", ()) for req in requirements)
            continue
        for req in requirements:
            if getattr(req, "source_adapter_families", ()) == (ADAPTER_FAMILY,):
                assert req.level is EvidenceRequirementLevel.SUPPORTING
                assert req.origin is EvidenceOrigin.ACQUISITION
                if req.evidence_type == "source_metric":
                    assert req.source_metric_keys


def test_source_metric_semantics_are_separate_from_raw_institutional_records():
    assert semantic_types_for_evidence_type("SOURCE_METRIC") == ("source_metric",)
    assert semantic_types_for_evidence_type(
        "INSTITUTIONAL_SOURCE_RECORD",
        institutional_source_record_type="RISK_LIMIT_BREACH",
    ) == ("risk_limit_breach",)


def test_institutional_order_cannot_satisfy_legacy_required_trading_order():
    # ORDER has a legacy required requirement for desktop/gateway acquisition.
    # An institutional OMS record must only match the explicit institutional
    # crosswalk requirement, which is supporting-only.
    record = _resolve(
        ClaimType.TRADING,
        _registry_item("INSTITUTIONAL_SOURCE_RECORD", record_type="ORDER"),
    ).records[0]

    assert record.eligible is True
    assert "SUPPORTING" in record.requirement_levels
    assert "REQUIRED" not in record.requirement_levels
    assert all("ORDER" in key.upper() for key in record.matched_requirements)


def _institutional_connection_scope(connection_ids: tuple[str, ...], *, account_ids: tuple[str, ...] = ()) -> ClaimScope:
    return ClaimScope(
        account_ids=account_ids,
        boundaries=(
            ScopeBoundary(
                boundary_type=ScopeBoundaryType.INSTITUTIONAL_SOURCE_CONNECTION,
                values=connection_ids,
                mode=ScopeInclusionMode.INCLUDE,
                source="UCS_CLAIM_SCOPE",
                required=True,
                notes="Selected IEC parent connection and linked descendants.",
            ),
        ),
    )


def test_selected_institutional_parent_connection_scopes_iec_records_and_metrics():
    scope = _institutional_connection_scope(
        ("iec-inst-api:test-connection",),
        account_ids=("separate-provider-account",),
    )
    item = _registry_item("INSTITUTIONAL_SOURCE_RECORD", record_type="RISK_SNAPSHOT")
    record = _resolve(ClaimType.RISK, item, scope).records[0]
    metric = _resolve(
        ClaimType.RISK,
        _registry_item("SOURCE_METRIC", key="var_99_1d"),
        scope,
    ).records[0]

    assert record.eligible is True
    assert "OUTSIDE_INSTITUTIONAL_SOURCE_CONNECTION_SCOPE" not in record.excluded_reasons
    assert "OUTSIDE_ACCOUNT_SCOPE" not in record.excluded_reasons
    assert metric.eligible is True
    assert "OUTSIDE_INSTITUTIONAL_SOURCE_CONNECTION_SCOPE" not in metric.excluded_reasons
    assert "OUTSIDE_ACCOUNT_SCOPE" not in metric.excluded_reasons


def test_unselected_institutional_connection_is_excluded_from_selected_parent_scope():
    item = _registry_item("INSTITUTIONAL_SOURCE_RECORD", record_type="RISK_SNAPSHOT")
    record = _resolve(
        ClaimType.RISK,
        item,
        _institutional_connection_scope(("iec-inst-api:another-connection",)),
    ).records[0]

    assert record.eligible is False
    assert "OUTSIDE_INSTITUTIONAL_SOURCE_CONNECTION_SCOPE" in record.excluded_reasons


def test_selected_institutional_connection_scope_fails_closed_when_connection_identity_is_missing():
    item = _registry_item("SOURCE_METRIC", key="var_99_1d")
    item["metadata"].pop("institutional_source_connection_id", None)
    record = _resolve(
        ClaimType.RISK,
        item,
        _institutional_connection_scope(("iec-inst-api:test-connection",)),
    ).records[0]

    assert record.eligible is False
    assert "INSTITUTIONAL_SOURCE_CONNECTION_UNRESOLVED" in record.excluded_reasons



def test_institutional_connection_scope_does_not_bypass_provider_account_scope_for_non_iec_evidence():
    scope = _institutional_connection_scope(
        ("iec-inst-api:test-connection",),
        account_ids=("selected-provider-account",),
    )
    item = {
        "canonical_evidence_id": "canonical:trade:scope-control",
        "evidence_type": "TRADE",
        "metadata": {
            "source_adapter_family": "GATEWAY_ENGINE",
            "account_id": "different-provider-account",
        },
    }

    reason = ClaimEvidenceEligibilityResolver()._scope_exclusion_reason(item, scope)

    assert reason == "OUTSIDE_ACCOUNT_SCOPE"
