"""Capability-driven source-native IEC ingestion policy regressions."""
from __future__ import annotations

from copy import deepcopy

import pytest

from app.services.institutional_evidence_connectivity.contracts.common import MetricPolicy, Pillar
from app.services.institutional_evidence_connectivity.general_acquisition_policy import (
    GENERAL_SOURCE_ACQUISITION_BINDINGS,
    GENERAL_SOURCE_MAPPING_BINDINGS,
    GeneralAcquisitionPolicyError,
    general_source_acquisition_binding_for,
    is_exact_local_lab_source_connection,
    source_native_capability_selection,
    source_native_binding_for_grant,
    validate_source_native_grant_payload,
)
from iec_institutional_systems_lab_api import LabState

BASE_URL = "http://127.0.0.1:8877"
ROLE_OVERRIDES = {
    "ttl-iec-lab-identity-api": ("identity-source-v1", "DILIGENCE"),
    "ttl-iec-lab-infrastructure-api": ("infrastructure-source-v1", "TECHNOLOGY"),
    "ttl-iec-lab-financial-api": ("financial-operations-v1", "FINANCIAL"),
    "ttl-iec-lab-trading-api": ("trading-operations-v1", "TRADING"),
    "ttl-iec-lab-governance-api": ("governance-controls-v1", "CONTROL"),
    "ttl-iec-lab-due-diligence-api": ("due-diligence-v1", "DILIGENCE"),
    "ttl-iec-lab-transparency-api": ("transparency-disclosure-v1", "REPORTING"),
    "ttl-iec-lab-integrity-api": ("integrity-controls-v1", "CONTROL"),
    "ttl-iec-lab-compliance-api": ("compliance-operations-v1", "CONTROL"),
    "ttl-iec-lab-reputation-api": ("reputation-cases-v1", "REPORTING"),
    "ttl-iec-lab-portfolio-api": ("portfolio-source-v1", "PORTFOLIO"),
}


def make_connection(system_key: str, *, base_url: str = BASE_URL, environment: str = "TEST") -> dict:
    state = LabState(run_id="079169a1964b409b")
    profile = state.profile_by_key(system_key)
    assert profile is not None
    snapshot = state.capabilities(profile)
    schema, role = ROLE_OVERRIDES[system_key]
    families = [item["evidence_family"] for item in snapshot["family_capabilities"]]
    record_types = sorted({v for fam in snapshot["family_capabilities"] for v in fam["record_types"]})
    fields = sorted({v for fam in snapshot["family_capabilities"] for v in fam["fields"]})
    metrics = sorted({m["metric_key"] for fam in snapshot["family_capabilities"] for m in fam["source_metrics"]})
    return {
        "system_connection_id": f"conn-{system_key}",
        "workspace_id": 1,
        "institutional_profile_id": "institution-test",
        "source_node_id": f"node-{system_key}",
        "psc_id": f"psc-{system_key}",
        "system_key": system_key,
        "expected_schema_version": schema,
        "source_role": role,
        "base_url": base_url,
        "environment": environment,
        "state": "CAPABILITIES_DISCOVERED",
        "discovered_capabilities_json": snapshot,
        "declared_evidence_families_json": families,
        "declared_record_types_json": record_types,
        "declared_fields_json": fields,
        "declared_source_metric_keys_json": metrics,
    }


def resolve_local(connection: dict):
    return general_source_acquisition_binding_for(
        connection,
        runtime_environment="local",
        source_environment="TEST",
        normalized_base_url=BASE_URL,
        allow_local_fixture=True,
    )


@pytest.mark.parametrize("system_key", sorted(ROLE_OVERRIDES))
def test_every_lab_identity_uses_discovered_family_record_field_and_metric_contract(system_key: str) -> None:
    connection = make_connection(system_key)
    binding = resolve_local(connection)
    assert binding is not None
    assert binding.test_only is True
    assert binding.approval_status == "TEST_ONLY"
    assert "NOT_PRODUCTION_APPROVAL" in binding.approval_reference
    assert binding.system_key == system_key
    assert binding.metadata["source_native_only"] is True
    assert binding.metadata["semantic_mapping_status"] == "UNMAPPED"
    selection = source_native_capability_selection(connection)
    expected_families = {item["evidence_family"] for item in connection["discovered_capabilities_json"]["family_capabilities"]}
    assert {r.evidence_family for r in binding.requirements} == expected_families
    assert {r.evidence_family for r in binding.requirements} == set(selection["selected_evidence_families"])
    for requirement in binding.requirements:
        family = next(x for x in selection["selected_family_capabilities"] if x["evidence_family"] == requirement.evidence_family)
        assert requirement.pillar_refs == ()
        assert requirement.metadata["source_native_only"] is True
        assert requirement.metadata["semantic_mapping_status"] == "UNMAPPED"
        assert requirement.record_types == tuple(family["record_types"])
        assert set(requirement.optional_fields) == set(family["fields"])
        assert set(requirement.metadata["authorization_required_fields"]) == set(family["fields"])
        expected_metrics = tuple(metric["metric_key"] for metric in family["source_metrics"])
        assert requirement.accepted_source_metric_keys == expected_metrics
        if requirement.record_types and expected_metrics:
            assert requirement.source_metric_policy == MetricPolicy.RAW_AND_SOURCE_METRIC
        elif expected_metrics:
            assert requirement.source_metric_policy == MetricPolicy.SOURCE_METRIC_ACCEPTABLE
        else:
            assert requirement.source_metric_policy == MetricPolicy.RAW_EVIDENCE_REQUIRED
        assert Pillar.TRUST_INTELLIGENCE not in requirement.pillar_refs


def test_source_native_contract_accepts_a_new_metric_without_a_code_level_metric_mapping() -> None:
    connection = make_connection("ttl-iec-lab-portfolio-api")
    snapshot = deepcopy(connection["discovered_capabilities_json"])
    family = snapshot["family_capabilities"][0]
    family["source_metrics"].append({
        "metric_key": "institution_specific_liquidity_buffer_index",
        "unit": "index",
        "input_basis": "SOURCE_RECORDS",
        "granularity": "1d",
        "methodology_name": "Institution calculation",
        "methodology_version": "7.2",
    })
    connection["discovered_capabilities_json"] = snapshot
    connection["declared_source_metric_keys_json"].append("institution_specific_liquidity_buffer_index")
    binding = resolve_local(connection)
    assert binding is not None
    all_keys = {key for req in binding.requirements for key in req.accepted_source_metric_keys}
    assert "institution_specific_liquidity_buffer_index" in all_keys
    payload = {
        "evidence_families": connection["declared_evidence_families_json"],
        "record_types": connection["declared_record_types_json"],
        "fields": connection["declared_fields_json"],
        "source_metric_keys": connection["declared_source_metric_keys_json"],
    }
    assert validate_source_native_grant_payload(connection, payload)["capability_snapshot_sha256"]


def test_unknown_https_institution_can_use_source_native_contract_without_pillar_guessing() -> None:
    connection = make_connection("ttl-iec-lab-trading-api", base_url="https://api.institution.example", environment="PRODUCTION")
    connection["system_key"] = "institution.example-native-api"
    connection["expected_schema_version"] = "institution-schema-2032-04"
    connection["source_role"] = "REPORTING"
    snapshot = deepcopy(connection["discovered_capabilities_json"])
    snapshot["system_id"] = connection["system_key"]
    snapshot["schema_version"] = connection["expected_schema_version"]
    snapshot["evidence_families"] = ["COLLATERAL_MOVEMENT_NATIVE"]
    snapshot["family_capabilities"] = [{
        "evidence_family": "COLLATERAL_MOVEMENT_NATIVE",
        "record_types": ["COLLATERAL_MOVEMENT"],
        "fields": ["movement_id", "currency", "amount", "observed_at"],
        "granularities": ["intraday"],
        "source_metrics": [{"metric_key": "LiquidityBufferV2", "unit": "ratio"}],
        "history": {"coverage_state": "BOUNDED"},
    }]
    connection["discovered_capabilities_json"] = snapshot
    connection["declared_evidence_families_json"] = ["COLLATERAL_MOVEMENT_NATIVE"]
    connection["declared_record_types_json"] = ["COLLATERAL_MOVEMENT"]
    connection["declared_fields_json"] = ["movement_id", "currency", "amount", "observed_at"]
    connection["declared_source_metric_keys_json"] = ["LiquidityBufferV2"]
    binding = general_source_acquisition_binding_for(
        connection,
        runtime_environment="production",
        source_environment="PRODUCTION",
        normalized_base_url=connection["base_url"],
        allow_local_fixture=False,
    )
    assert binding is not None and not binding.test_only
    assert binding.metadata["semantic_mapping_status"] == "UNMAPPED"
    requirement = binding.requirements[0]
    assert requirement.evidence_family == "COLLATERAL_MOVEMENT_NATIVE"
    assert requirement.pillar_refs == ()
    assert requirement.record_types == ("COLLATERAL_MOVEMENT",)
    assert requirement.accepted_source_metric_keys == ("LiquidityBufferV2",)


def test_current_snapshot_fingerprint_changes_when_capabilities_or_selection_changes() -> None:
    connection = make_connection("ttl-iec-lab-portfolio-api")
    original = source_native_capability_selection(connection)["capability_snapshot_sha256"]
    changed = deepcopy(connection)
    changed["discovered_capabilities_json"]["family_capabilities"][0]["fields"].append("new_native_field")
    changed["declared_fields_json"].append("new_native_field")
    revised = source_native_capability_selection(changed)["capability_snapshot_sha256"]
    assert original != revised


def test_source_native_grant_can_select_a_least_privilege_subset_and_narrow_the_binding() -> None:
    connection = make_connection("ttl-iec-lab-portfolio-api")
    selection = source_native_capability_selection(connection)
    risk_family = next(item for item in selection["selected_family_capabilities"] if item["evidence_family"] == "RISK_POSITION")
    # This metric declares RISK_SNAPSHOT as its raw input, so the subset includes
    # that record type to preserve source-metric input lineage.
    payload = {
        "evidence_families": ["RISK_POSITION"],
        "record_types": ["RISK_SNAPSHOT"],
        "fields": ["portfolio_id", "observed_at", "gross_exposure"],
        "source_metric_keys": ["gross_exposure"],
    }
    validated = validate_source_native_grant_payload(connection, payload)
    assert validated["capability_snapshot_sha256"] == selection["capability_snapshot_sha256"]
    assert validated["grant_evidence_families"] == ("RISK_POSITION",)
    binding = resolve_local(connection)
    assert binding is not None
    narrowed = source_native_binding_for_grant(connection, binding, payload)
    assert narrowed.contract_id != binding.contract_id
    assert [req.evidence_family for req in narrowed.requirements] == ["RISK_POSITION"]
    requirement = narrowed.requirements[0]
    assert requirement.record_types == ("RISK_SNAPSHOT",)
    assert set(requirement.optional_fields) == set(payload["fields"])
    assert requirement.accepted_source_metric_keys == ("gross_exposure",)
    assert set(requirement.metadata["authorization_required_fields"]) == set(payload["fields"])


def test_source_native_grant_rejects_undeclared_capabilities_and_missing_metric_inputs() -> None:
    connection = make_connection("ttl-iec-lab-trading-api")
    family = next(item for item in connection["discovered_capabilities_json"]["family_capabilities"] if item["evidence_family"] == "TRADING_ACTIVITY")
    available_field = family["fields"][0]
    invalid = {
        "evidence_families": ["TRADING_ACTIVITY"],
        "record_types": ["NOT_DECLARED"],
        "fields": [available_field],
        "source_metric_keys": [],
    }
    with pytest.raises(GeneralAcquisitionPolicyError, match="record type outside"):
        validate_source_native_grant_payload(connection, invalid)

    # The capability contract can explicitly declare metric-to-record lineage.
    # The validator must then require the declared raw input type in the grant.
    lineage_snapshot = deepcopy(connection["discovered_capabilities_json"])
    trading_family = next(item for item in lineage_snapshot["family_capabilities"] if item["evidence_family"] == "TRADING_ACTIVITY")
    return_metric = next(item for item in trading_family["source_metrics"] if item["metric_key"] == "source_reported_return")
    return_metric["input_record_type"] = "TRADE"
    connection["discovered_capabilities_json"] = lineage_snapshot
    metric_missing_input = {
        "evidence_families": ["TRADING_ACTIVITY"],
        "record_types": ["POSITION"],
        "fields": ["instrument_id", "net_quantity", "market_value", "observed_at"],
        "source_metric_keys": ["source_reported_return"],
    }
    with pytest.raises(GeneralAcquisitionPolicyError, match="requires its declared input record type"):
        validate_source_native_grant_payload(connection, metric_missing_input)


def test_source_native_grant_rejects_missing_source_declared_required_fields() -> None:
    connection = make_connection("ttl-iec-lab-portfolio-api")
    invalid = {
        "evidence_families": ["RISK_POSITION"],
        "record_types": ["RISK_SNAPSHOT"],
        "fields": ["portfolio_id", "gross_exposure"],
        "source_metric_keys": [],
    }
    with pytest.raises(GeneralAcquisitionPolicyError, match="omits source-declared required field"):
        validate_source_native_grant_payload(connection, invalid)


def test_lab_capability_snapshot_exposes_record_required_fields_and_metric_input_types() -> None:
    connection = make_connection("ttl-iec-lab-portfolio-api")
    snapshot = connection["discovered_capabilities_json"]
    for family in snapshot["family_capabilities"]:
        type_set = set(family["record_types"])
        field_set = set(family["fields"])
        requirements = family.get("record_requirements", [])
        assert {item["record_type"] for item in requirements} == type_set
        for item in requirements:
            assert item["required_fields"]
            assert set(item["required_fields"]).issubset(field_set)
        for metric in family["source_metrics"]:
            input_types = metric.get("input_record_types") or ([metric["input_record_type"]] if metric.get("input_record_type") else [])
            assert input_types
            assert set(input_types).issubset({record_type for item in snapshot["family_capabilities"] for record_type in item["record_types"]})


def test_source_native_binding_retains_declared_metric_input_lineage_by_key() -> None:
    connection = make_connection("ttl-iec-lab-portfolio-api")
    binding = resolve_local(connection)
    assert binding is not None
    selection = source_native_capability_selection(connection)
    families = selection["selected_family_capabilities"]
    payload = {
        "evidence_families": [family["evidence_family"] for family in families],
        "record_types": sorted({record_type for family in families for record_type in family["record_types"]}),
        "fields": sorted({field for family in families for field in family["fields"]}),
        "source_metric_keys": sorted({metric["metric_key"] for family in families for metric in family["source_metrics"]}),
    }
    narrowed = source_native_binding_for_grant(connection, binding, payload)
    for requirement in narrowed.requirements:
        expected = {
            metric["metric_key"]: [metric["input_record_type"]]
            for family in families
            if family["evidence_family"] == requirement.evidence_family
            for metric in family["source_metrics"]
            if metric.get("input_record_type")
        }
        assert requirement.metadata["source_metric_input_record_types_by_key"] == expected


def test_source_native_grant_rejects_empty_field_projection_for_raw_records() -> None:
    connection = make_connection("ttl-iec-lab-identity-api")
    with pytest.raises(GeneralAcquisitionPolicyError, match="at least one declared field"):
        validate_source_native_grant_payload(connection, {
            "evidence_families": ["IEC_LAB_IDENTITY"],
            "record_types": ["LEGAL_ENTITY"],
            "fields": [],
            "source_metric_keys": [],
        })


def test_family_declaration_drift_and_v10_aggregate_snapshot_fail_closed() -> None:
    connection = make_connection("ttl-iec-lab-trading-api")
    drifted = deepcopy(connection)
    drifted["declared_record_types_json"].remove("TRADE")
    with pytest.raises(GeneralAcquisitionPolicyError, match="do not exactly match"):
        resolve_local(drifted)
    aggregate = deepcopy(connection)
    aggregate["discovered_capabilities_json"]["version"] = "1.0"
    aggregate["discovered_capabilities_json"].pop("family_capabilities")
    aggregate["discovered_capabilities_json"]["record_types"] = list(connection["declared_record_types_json"])
    aggregate["discovered_capabilities_json"]["fields"] = list(connection["declared_fields_json"])
    aggregate["discovered_capabilities_json"]["source_metrics"] = []
    with pytest.raises(GeneralAcquisitionPolicyError, match="v1.1"):
        resolve_local(aggregate)


def test_trust_intelligence_cannot_be_a_direct_source_native_family() -> None:
    connection = make_connection("ttl-iec-lab-trading-api")
    snapshot = deepcopy(connection["discovered_capabilities_json"])
    snapshot["evidence_families"] = ["TRUST_INTELLIGENCE"]
    snapshot["family_capabilities"] = [{
        "evidence_family": "TRUST_INTELLIGENCE", "record_types": ["TRUST_SCORE"],
        "fields": ["observed_at"], "granularities": [], "source_metrics": [], "history": {},
    }]
    connection["discovered_capabilities_json"] = snapshot
    connection["declared_evidence_families_json"] = ["TRUST_INTELLIGENCE"]
    connection["declared_record_types_json"] = ["TRUST_SCORE"]
    connection["declared_fields_json"] = ["observed_at"]
    connection["declared_source_metric_keys_json"] = []
    with pytest.raises(GeneralAcquisitionPolicyError, match="downstream-only"):
        resolve_local(connection)


def test_local_lab_activation_remains_bound_to_exact_test_fixture_identity() -> None:
    connection = make_connection("ttl-iec-lab-trading-api")
    assert general_source_acquisition_binding_for(
        connection, runtime_environment="local", source_environment="TEST",
        normalized_base_url=BASE_URL, allow_local_fixture=False,
    ) is None
    assert general_source_acquisition_binding_for(
        connection, runtime_environment="production", source_environment="TEST",
        normalized_base_url=BASE_URL, allow_local_fixture=True,
    ) is None
    assert general_source_acquisition_binding_for(
        {**connection, "base_url": "http://localhost:8877"}, runtime_environment="local",
        source_environment="TEST", normalized_base_url="http://localhost:8877", allow_local_fixture=True,
    ) is None
    assert is_exact_local_lab_source_connection(connection, source_environment="TEST", local_ui_request=True) is True
    assert is_exact_local_lab_source_connection(connection, source_environment="TEST", local_ui_request=False) is False


def test_original_risk_contract_and_empty_mapping_catalogs_are_preserved() -> None:
    connection = {
        "system_key": "ttl-iec-wave16-sample-risk-api",
        "expected_schema_version": "sample-risk-v1",
        "source_role": "RISK",
        "base_url": BASE_URL,
    }
    binding = general_source_acquisition_binding_for(
        connection, runtime_environment="local", source_environment="TEST",
        normalized_base_url=BASE_URL, allow_local_fixture=True,
    )
    assert binding is not None
    assert binding.contract_id == "local-risk-snapshot-source-contract"
    assert binding.requirements[0].record_types == ("RISK_SNAPSHOT",)
    assert binding.requirements[0].accepted_source_metric_keys == ("var_99_1d",)
    assert GENERAL_SOURCE_ACQUISITION_BINDINGS == ()
    assert GENERAL_SOURCE_MAPPING_BINDINGS == ()
