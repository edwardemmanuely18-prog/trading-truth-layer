from __future__ import annotations

import pytest

from institutional_evidence_connectivity.integrations.institutional_api import (
    InstitutionalApiContractError,
    build_workspace_capability_selection,
    inspect_capability_snapshot,
)


def capability_document(version: str = "1.1") -> dict:
    document = {
        "contract": "TTL_INSTITUTIONAL_SOURCE_API",
        "version": version,
        "system_id": "sample-institution-risk",
        "system_name": "Sample Institutional Risk API",
        "schema_version": "sample-risk-2",
        "evidence_families": ["RISK", "GOVERNANCE"],
        "record_types": [],
        "fields": [],
        "source_metrics": [],
        "history": {
            "coverage_state": "BOUNDED",
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-10-01T00:00:00Z",
            "notes": "Deterministic synthetic audit fixture",
        },
    }
    if version == "1.1":
        document["family_capabilities"] = [
            {
                "evidence_family": "RISK",
                "record_types": ["RISK_SNAPSHOT", "RISK_LIMIT_BREACH"],
                "fields": ["portfolio_id", "observed_at", "gross_exposure"],
                "granularities": ["SNAPSHOT", "EVENT"],
                "source_metrics": [
                    {
                        "metric_key": "var_99_1d",
                        "unit": "USD",
                        "methodology_name": "Historical Simulation",
                        "methodology_version": "1",
                        "input_basis": "RISK_SNAPSHOT",
                    },
                    {"metric_key": "stress_loss", "unit": "USD"},
                ],
                "history": {"coverage_state": "BOUNDED", "start": "2026-01-01T00:00:00Z", "end": "2026-10-01T00:00:00Z", "notes": "Risk records"},
            },
            {
                "evidence_family": "GOVERNANCE",
                "record_types": ["POLICY_RECORD", "APPROVAL_RECORD"],
                "fields": ["policy_id", "approved_at"],
                "granularities": ["EVENT"],
                "source_metrics": [{"metric_key": "open_exception_count", "unit": "COUNT"}],
                "history": {"coverage_state": "CURRENT_ONLY", "notes": "Current-state governance view"},
            },
        ]
    else:
        document["record_types"] = ["RISK_SNAPSHOT", "POLICY_RECORD"]
        document["fields"] = ["portfolio_id", "policy_id"]
        document["source_metrics"] = [{"metric_key": "var_99_1d", "unit": "USD"}]
    return document


def test_inspection_preserves_family_binding_and_never_claims_authorization():
    result = inspect_capability_snapshot(
        capability_document(),
        expected_system_id="sample-institution-risk",
        expected_schema_version="sample-risk-2",
    )
    assert result["inspection_status"] == "VALIDATED_SOURCE_DECLARATIONS"
    assert result["family_scoped"] is True
    assert result["family_selection_allowed"] is True
    assert result["counts"]["evidence_family_count"] == 2
    assert result["counts"]["record_type_declaration_count"] == 4
    assert result["counts"]["field_declaration_count"] == 5
    assert result["counts"]["source_metric_declaration_count"] == 3
    assert result["source_metric_values_included"] is False
    assert result["evidence_acquired"] is False
    assert result["authorization_granted"] is False
    assert result["acquisition_enabled"] is False
    assert [f["evidence_family"] for f in result["snapshot"]["family_capabilities"]] == ["RISK", "GOVERNANCE"]


def test_selection_returns_only_declarations_from_selected_family():
    result = build_workspace_capability_selection(
        capability_document(),
        ["risk"],
        expected_system_id="sample-institution-risk",
        expected_schema_version="sample-risk-2",
    )
    assert result["selected_evidence_families"] == ["RISK"]
    assert result["record_types"] == ["RISK_LIMIT_BREACH", "RISK_SNAPSHOT"]
    assert result["fields"] == ["gross_exposure", "observed_at", "portfolio_id"]
    assert result["source_metric_keys"] == ["stress_loss", "var_99_1d"]
    assert [f["evidence_family"] for f in result["selected_family_capabilities"]] == ["RISK"]
    assert result["authorization_granted"] is False
    assert result["evidence_acquired"] is False
    assert result["acquisition_enabled"] is False


def test_empty_selection_is_a_valid_clear_operation():
    result = build_workspace_capability_selection(
        capability_document(),
        [],
        expected_system_id="sample-institution-risk",
        expected_schema_version="sample-risk-2",
    )
    assert result["selected_evidence_families"] == []
    assert result["record_types"] == []
    assert result["fields"] == []
    assert result["source_metric_keys"] == []


def test_unknown_family_is_rejected():
    with pytest.raises(InstitutionalApiContractError):
        build_workspace_capability_selection(
            capability_document(),
            ["IDENTITY"],
            expected_system_id="sample-institution-risk",
            expected_schema_version="sample-risk-2",
        )


def test_duplicate_family_is_rejected():
    with pytest.raises(InstitutionalApiContractError):
        build_workspace_capability_selection(
            capability_document(),
            ["RISK", "risk"],
            expected_system_id="sample-institution-risk",
            expected_schema_version="sample-risk-2",
        )


def test_v1_0_can_be_inspected_but_not_selected_by_family():
    inspection = inspect_capability_snapshot(
        capability_document("1.0"),
        expected_system_id="sample-institution-risk",
        expected_schema_version="sample-risk-2",
    )
    assert inspection["family_scoped"] is False
    assert inspection["family_selection_allowed"] is False
    assert "LEGACY_AGGREGATE_DECLARATIONS_ARE_NOT_FAMILY_SCOPED" in inspection["limitations"]
    with pytest.raises(InstitutionalApiContractError) as error:
        build_workspace_capability_selection(
            capability_document("1.0"),
            ["RISK"],
            expected_system_id="sample-institution-risk",
            expected_schema_version="sample-risk-2",
        )
    assert error.value.http_status == 409


def test_source_identity_mismatch_is_rejected():
    with pytest.raises(InstitutionalApiContractError):
        inspect_capability_snapshot(
            capability_document(),
            expected_system_id="another-source",
            expected_schema_version="sample-risk-2",
        )


def test_schema_version_mismatch_is_rejected():
    with pytest.raises(InstitutionalApiContractError):
        inspect_capability_snapshot(
            capability_document(),
            expected_system_id="sample-institution-risk",
            expected_schema_version="old-schema",
        )
