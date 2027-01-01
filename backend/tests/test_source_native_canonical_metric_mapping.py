"""Isolated tests for exact server-owned source-native canonical metric mappings."""
from app.services.source_native_contract_v2 import MappingRule, describe_source_metric


def _metric(**overrides):
    value = {
        "canonical_evidence_id": "evidence-canonical-map-001",
        "evidence_type": "SOURCE_METRIC",
        "source_metric_key": "firm_gateway_uptime_fraction",
        "source_metric_value": 0.995,
        "source_metric_unit": "ratio",
        "quantity_dimension": "RATIO",
        "metric_definition_id": "gateway.availability.window.v1",
        "period_semantics": "WINDOW_AVAILABILITY",
        "source_metric_period_start": "2026-10-01T00:00:00Z",
        "source_metric_period_end": "2026-10-31T23:59:59Z",
        "source_metric_reported_at": "2026-11-01T00:05:00Z",
        "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
        "source_schema_version": "firm-infrastructure-v7",
        "source_system_id": "firm-infrastructure-api",
        "source_environment": "PRODUCTION",
        "metadata": {},
    }
    value.update(overrides)
    return value


def _rule(**overrides):
    values = {
        "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
        "source_schema_version": "firm-infrastructure-v7",
        "native_object_kind": "SOURCE_METRIC",
        "native_key": "firm_gateway_uptime_fraction",
        "target_semantic_type": "SOURCE_METRIC",
        "mapping_version": "FIRM-GATEWAY-METRIC-CROSSWALK-V1",
        "approved": True,
        "source_system_id": "firm-infrastructure-api",
        "quantity_dimension": "RATIO",
        "metric_definition_id": "gateway.availability.window.v1",
        "period_semantics": "WINDOW_AVAILABILITY",
        "allowed_environments": ("PRODUCTION",),
        "claim_types": ("INFRASTRUCTURE",),
        "canonical_metric_key": "gateway_availability_ratio",
    }
    values.update(overrides)
    return MappingRule(**values)


def test_exact_approved_rule_assigns_canonical_key_and_preserves_native_key():
    descriptor = describe_source_metric(_metric(), mapping_rules=(_rule(),))
    assert descriptor["mapping_status"] == "APPROVED"
    assert descriptor["native_key"] == "firm_gateway_uptime_fraction"
    assert descriptor["canonical_metric_key"] == "gateway_availability_ratio"
    assert descriptor["mapping_fingerprint"] == _rule().fingerprint()


def test_provider_cannot_self_approve_canonical_metric_key():
    metric = _metric(
        canonical_metric_key="gateway_availability_ratio",
        metadata={"canonical_source_metric_key": "gateway_availability_ratio"},
    )
    descriptor = describe_source_metric(metric)
    assert descriptor["mapping_status"] == "UNMAPPED"
    assert descriptor.get("canonical_metric_key") is None


def test_wrong_environment_rejects_canonical_mapping():
    descriptor = describe_source_metric(_metric(source_environment="TEST"), mapping_rules=(_rule(),))
    assert descriptor["mapping_status"] == "MAPPING_CONTRACT_MISMATCH"
    assert descriptor.get("canonical_metric_key") is None


def test_source_profile_selector_disambiguates_identical_native_metric_contracts():
    expected = describe_source_metric(
        _metric(source_profile_id="institution-a-profile"),
        mapping_rules=(_rule(source_profile_id="institution-a-profile"),),
    )
    other_profile = describe_source_metric(
        _metric(source_profile_id="institution-b-profile"),
        mapping_rules=(_rule(source_profile_id="institution-a-profile"),),
    )

    assert expected["mapping_status"] == "APPROVED"
    assert expected["canonical_metric_key"] == "gateway_availability_ratio"
    assert other_profile["mapping_status"] == "UNMAPPED"
    assert other_profile.get("canonical_metric_key") is None


def test_adding_mapping_key_preserves_legacy_fingerprints_and_versions_target():
    common = {
        "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
        "source_schema_version": "schema-1",
        "native_object_kind": "SOURCE_METRIC",
        "native_key": "provider_metric",
        "target_semantic_type": "SOURCE_METRIC",
        "mapping_version": "map-v1",
        "approved": True,
        "source_system_id": "provider-1",
        "allowed_environments": ("PRODUCTION",),
    }
    legacy_a = MappingRule(**common)
    legacy_b = MappingRule(**common, canonical_metric_key=None)
    gateway = MappingRule(**common, canonical_metric_key="gateway_availability_ratio")
    connection = MappingRule(**common, canonical_metric_key="connection_availability_ratio")
    assert legacy_a.fingerprint() == legacy_b.fingerprint()
    assert gateway.fingerprint() != connection.fingerprint()
