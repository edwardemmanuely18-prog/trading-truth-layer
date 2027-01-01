"""Focused regression tests for governed source-native downstream compatibility."""
from __future__ import annotations

from datetime import date

import pytest

from app.services.source_native_contract_v2 import (
    DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG,
    MappingRule,
    SourceNativeMappingCatalog,
    build_source_metric_inventory,
    describe_source_metric,
    describe_source_native_record,
    evaluate_metric_fitness,
    project_source_native_record,
    resolve_mapping,
)
from app.services.currency_v2.registry_adapter import CurrencyEvidenceRegistryAdapter
from app.services.performance_v2.models import PerformanceScope
from app.services.performance_v2.registry_adapter import TPSRegistryAdapter
from app.services.analytics_v2.models import AnalyticsScope
from app.services.analytics_v2.registry_adapter import DASRegistryAdapter
from app.services.claim_operations_v2.evidence_eligibility import ClaimEvidenceEligibilityResolver
from app.services.claim_operations_v2.models import (
    ClaimType,
    EvidenceOrigin,
    EvidenceRequirement,
    EvidenceRequirementLevel,
    EvidenceRole,
)
from app.services.verification_v2.verification_context import build_verification_context
from app.services.verification_v2.verification_models import VerificationScope


@pytest.fixture
def metric():
    return {
        "canonical_evidence_id": "canonical-metric-001",
        "evidence_type": "SOURCE_METRIC",
        "source_metric_key": "source_reported_var",
        "source_metric_value": 0.15,
        "source_metric_unit": "ratio",
        "source_metric_currency": "USD",
        "source_adapter_family": "institutional_source_adapter",
        "source_schema_version": "schema-1",
        "origin": "ACQUISITION",
        "source_metric_methodology_name": "historical_var",
        "source_metric_period_start": "2026-09-01",
        "source_metric_period_end": "2026-09-30",
        "metadata": {"source_metric": {"value": 0.15}},
    }


@pytest.fixture
def raw_record():
    return {
        "canonical_evidence_id": "canonical-native-001",
        "evidence_type": "INSTITUTIONAL_SOURCE_RECORD",
        "institutional_source_record_type": "NATIVE_POSITION_V9",
        "source_adapter_family": "institutional_source_adapter",
        "source_schema_version": "schema-1",
        "source_native_payload_hash": "sha256:original-payload",
        "origin": "ACQUISITION",
        "metadata": {
            "institutional_source_fields": {
                "native_position_id": "position-7",
                "symbol": "XAUUSD",
                "quantity": 3,
            }
        },
    }


def raw_position_rule(**overrides):
    values = dict(
        source_adapter_family="institutional_source_adapter",
        source_schema_version="schema-1",
        native_object_kind="INSTITUTIONAL_SOURCE_RECORD",
        native_key="NATIVE_POSITION_V9",
        target_semantic_type="POSITION",
        mapping_version="1.0.0",
        approved=True,
        field_projection=(("position_id", "native_position_id"), ("symbol", "symbol"), ("quantity", "quantity")),
        domain_views=("TPS", "RISK"),
        claim_types=("RISK",),
        evidence_role="SUPPORTING",
    )
    values.update(overrides)
    return MappingRule(**values)


def test_source_metric_descriptor_reads_canonical_provenance_and_custom_envelopes() -> None:
    metric = {
        "canonical_evidence_id": "canonical-metric-nested-001",
        "evidence_type": "SOURCE_METRIC",
        "canonical_payload": {
            "source_metric_key": "identity_match_rate",
            "source_metric_value": 0.97,
            "source_metric_unit": "ratio",
            "source_metric_period_start": "2026-10-01",
            "source_metric_period_end": "2026-10-20",
            "source_metric_reported_at": "2026-10-21T06:00:00Z",
            "source_metric_methodology_name": "identity_reconciliation",
            "source_metric_quantity_dimension": "RATIO",
        },
        "provenance_payload": {
            "source_adapter_family": "institutional_source_adapter",
            "source_schema_version": "schema-identity-3",
            "source_system_id": "provider-identity-7",
        },
        "custom_fields": {
            "institutional_source_environment": "LIVE",
        },
    }

    descriptor = describe_source_metric(metric)

    assert descriptor["native_key"] == "identity_match_rate"
    assert descriptor["source_adapter_family"] == "institutional_source_adapter"
    assert descriptor["source_schema_version"] == "schema-identity-3"
    assert descriptor["source_system_id"] == "provider-identity-7"
    assert descriptor["source_reported_value"] == 0.97
    assert descriptor["source_reported_unit"] == "ratio"
    assert descriptor["period_start"] == "2026-10-01"
    assert descriptor["period_end"] == "2026-10-20"
    assert descriptor["reported_at"] == "2026-10-21T06:00:00Z"
    assert descriptor["source_environment"] == "LIVE"
    # Recovering metadata must not silently approve a production mapping.
    assert descriptor["mapping_status"] == "UNMAPPED"
    assert descriptor["mapping_reason"] == "NO_APPROVED_EXACT_MAPPING"


def test_nested_server_native_descriptor_resolves_metric_mapping_and_claim_requirement(metric):
    """Nested Registry descriptors must drive one exact, versioned mapping path."""
    from copy import deepcopy

    nested = {
        "canonical_evidence_id": "canonical-nested-map-001",
        "evidence_type": "SOURCE_METRIC",
        "origin": "ACQUISITION",
        "metadata": {
            "source_native_metric_descriptor": {
                "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
                "source_system_id": "meridian-crown-risk-api",
                "source_schema_version": "schema-1",
                "native_key": "source_reported_var",
                "source_environment": "TEST",
                "source_reported_value": 0.15,
                "source_reported_unit": "ratio",
                "quantity_dimension": "RATIO",
                "period_semantics": "TRAILING_WINDOW",
                "scope": {"portfolio_ids": ["portfolio-1"]},
            }
        },
    }
    before = deepcopy(nested)
    rule = MappingRule(
        source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
        source_schema_version="schema-1",
        native_object_kind="SOURCE_METRIC",
        native_key="source_reported_var",
        target_semantic_type="SOURCE_METRIC",
        mapping_version="nested-descriptor-1",
        approved=True,
        source_system_id="meridian-crown-risk-api",
        quantity_dimension="RATIO",
        allowed_environments=("TEST",),
        claim_types=("RISK",),
        evidence_role="SUPPORTING",
    )
    descriptor = describe_source_metric(nested, mapping_rules=(rule,))
    assert descriptor["mapping_status"] == "APPROVED"
    assert descriptor["mapping_version"] == "nested-descriptor-1"
    assert descriptor["native_key"] == "source_reported_var"
    assert descriptor["source_environment"] == "TEST"
    assert descriptor["source_reported_value"] == 0.15
    assert descriptor["source_reported_unit"] == "ratio"

    resolver = ClaimEvidenceEligibilityResolver(
        source_native_mapping_catalog=SourceNativeMappingCatalog(rules=(rule,))
    )
    requirement = EvidenceRequirement(
        evidence_type="SOURCE_METRIC",
        level=EvidenceRequirementLevel.SUPPORTING,
        role=EvidenceRole.SUPPORTING,
        origin=EvidenceOrigin.ACQUISITION,
        source_adapter_families=("INSTITUTIONAL_SOURCE_ADAPTER",),
        source_metric_keys=("source_reported_var",),
    )
    assert resolver._first_value(nested, "source_metric_key", "metric_key", "native_key") == "source_reported_var"
    assert resolver._first_value(nested, "source_environment") == "TEST"
    assert resolver._match_requirements(nested, (requirement,), claim_type=ClaimType.RISK) == (requirement,)
    assert nested == before, "Mapping and eligibility resolution must not mutate source evidence." 


def test_nested_server_native_descriptor_resolves_raw_record_mapping(raw_record):
    """Raw IEC records and source metrics share the same exact identity lookup."""
    from copy import deepcopy

    nested = {
        "canonical_evidence_id": raw_record["canonical_evidence_id"],
        "evidence_type": "INSTITUTIONAL_SOURCE_RECORD",
        "metadata": {
            "source_native_descriptor": {
                "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
                "source_system_id": "meridian-crown-risk-api",
                "source_schema_version": "mcc-risk-v1",
                "native_key": "RISK_SNAPSHOT",
                "source_environment": "TEST",
                "scope": {"portfolio_ids": ["portfolio-1"]},
            }
        },
    }
    before = deepcopy(nested)
    rule = MappingRule(
        source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
        source_schema_version="mcc-risk-v1",
        native_object_kind="INSTITUTIONAL_SOURCE_RECORD",
        native_key="RISK_SNAPSHOT",
        target_semantic_type="RISK_SNAPSHOT",
        mapping_version="raw-record-crosswalk-1",
        approved=True,
        source_system_id="meridian-crown-risk-api",
        allowed_environments=("TEST",),
        claim_types=("RISK",),
        evidence_role="SUPPORTING",
    )
    descriptor = describe_source_native_record(nested, mapping_rules=(rule,))
    assert descriptor["mapping_status"] == "APPROVED"
    assert descriptor["target_semantic_type"] == "RISK_SNAPSHOT"
    assert descriptor["claim_types"] == ("RISK",)
    assert nested == before, "Raw-record semantic mapping must not mutate the registered evidence."


def test_source_payload_cannot_self_supply_a_nested_mapping_descriptor(metric):
    """Untrusted raw source payloads do not become server-owned mapping metadata."""
    nested = {
        "evidence_type": "SOURCE_METRIC",
        "raw_payload": {
            "source_native_metric_descriptor": {
                "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
                "source_system_id": "meridian-crown-risk-api",
                "source_schema_version": "schema-1",
                "native_key": "source_reported_var",
                "source_environment": "TEST",
            }
        },
    }
    rule = MappingRule(
        source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
        source_schema_version="schema-1",
        native_object_kind="SOURCE_METRIC",
        native_key="source_reported_var",
        target_semantic_type="SOURCE_METRIC",
        mapping_version="must-not-match-raw-payload",
        approved=True,
        source_system_id="meridian-crown-risk-api",
        allowed_environments=("TEST",),
        claim_types=("RISK",),
    )
    assert resolve_mapping(nested, (rule,), object_kind="SOURCE_METRIC")["mapping_status"] == "UNMAPPED"
    resolver = ClaimEvidenceEligibilityResolver(
        source_native_mapping_catalog=SourceNativeMappingCatalog(rules=(rule,))
    )
    assert resolver._first_value(nested, "native_key", "source_metric_key") is None


def test_currency_attribute_alone_does_not_make_metric_monetary(metric):
    metric["source_metric_unit"] = None
    descriptor = describe_source_metric(metric)
    assert descriptor["quantity_dimension"] == "UNKNOWN"
    assert descriptor["fx_eligible"] is False
    assert CurrencyEvidenceRegistryAdapter().extract_observations([metric]) == []


def test_ratio_metric_is_inventoried_but_never_fx_converted(metric):
    before = dict(metric)
    descriptor = describe_source_metric(metric)
    assert descriptor["quantity_dimension"] == "RATIO"
    assert descriptor["fx_eligible"] is False
    assert CurrencyEvidenceRegistryAdapter().extract_observations([metric]) == []
    assert metric == before


def test_explicit_money_unit_and_currency_can_be_normalized(metric):
    metric["source_metric_key"] = "cash_balance"
    metric["source_metric_value"] = 250.0
    metric["source_metric_unit"] = "USD"
    metric["source_metric_currency"] = "USD"
    descriptor = describe_source_metric(metric)
    assert descriptor["quantity_dimension"] == "MONETARY"
    assert descriptor["fx_eligible"] is True
    observations = CurrencyEvidenceRegistryAdapter().extract_observations([metric])
    assert len(observations) == 1
    assert observations[0]["amount"] == 250.0
    assert observations[0]["currency"] == "USD"


def test_source_metric_mapping_is_exact_approved_and_versioned(metric):
    rule = MappingRule(
        source_adapter_family="institutional_source_adapter",
        source_schema_version="schema-1",
        native_object_kind="SOURCE_METRIC",
        native_key="source_reported_var",
        target_semantic_type="SOURCE_REPORTED_VAR",
        mapping_version="2026.1",
        approved=True,
        quantity_dimension="RATIO",
        domain_views=("DAS",),
        claim_types=("RISK",),
        evidence_role="SUPPORTING",
    )
    catalog = SourceNativeMappingCatalog(rules=(rule,), catalog_version="institutional-map-v1")
    decision = resolve_mapping(metric, catalog.rules, object_kind="SOURCE_METRIC")
    assert decision["mapping_status"] == "APPROVED"
    assert decision["mapping_version"] == "2026.1"
    assert len(catalog.fingerprint) == 64
    assert describe_source_metric(metric, mapping_rules=catalog.rules)["mapping_status"] == "APPROVED"
    assert evaluate_metric_fitness(
        describe_source_metric(metric, mapping_rules=catalog.rules),
        {"metric_key": "source_reported_var", "quantity_dimension": "RATIO"},
        claim_type="RISK",
    )["eligible_for_claim"] is False
    wrong_schema = dict(metric, source_schema_version="schema-2")
    assert resolve_mapping(wrong_schema, catalog.rules, object_kind="SOURCE_METRIC")["mapping_status"] == "UNMAPPED"


def test_unapproved_map_never_projects_raw_record(raw_record):
    rule = raw_position_rule(approved=False)
    assert project_source_native_record(
        raw_record,
        mapping_rules=(rule,),
        allowed_target_types=("POSITION",),
        allowed_domain_views=("TPS", "RISK"),
        claim_type="RISK",
    ) is None


def test_raw_projection_preserves_canonical_identity_and_requires_claim_domain(raw_record):
    original = dict(raw_record)
    projected = project_source_native_record(
        raw_record,
        mapping_rules=(raw_position_rule(),),
        allowed_target_types=("POSITION",),
        allowed_domain_views=("TPS", "RISK"),
        claim_type="RISK",
    )
    assert projected is not None
    assert projected["canonical_evidence_id"] == raw_record["canonical_evidence_id"]
    assert projected["source_native_payload_hash"] == raw_record["source_native_payload_hash"]
    assert projected["position_id"] == "position-7"
    assert projected["symbol"] == "XAUUSD"
    assert projected["metadata"]["source_native_projection"]["projection_is_not_new_registry_evidence"] is True
    assert raw_record == original
    assert project_source_native_record(
        raw_record,
        mapping_rules=(raw_position_rule(),),
        allowed_target_types=("POSITION",),
        allowed_domain_views=("TPS", "RISK"),
        claim_type="TRADING",
    ) is None


def test_fx_mapped_raw_field_does_not_project_until_normalized_value_exists(raw_record):
    raw_record["institutional_source_record_type"] = "RISK_SNAPSHOT"
    raw_record["source_schema_version"] = "schema-1"
    raw_record["source_adapter_family"] = "institutional_source_adapter"
    raw_record["currency"] = "EUR"
    raw_record["metadata"]["institutional_source_fields"]["gross_exposure"] = 125000.0
    raw_record["metadata"]["institutional_source_scope"] = {"portfolio_id": "portfolio-1", "currency": "EUR"}
    rule = MappingRule(
        source_adapter_family="institutional_source_adapter",
        source_schema_version="schema-1",
        native_object_kind="INSTITUTIONAL_SOURCE_RECORD",
        native_key="RISK_SNAPSHOT",
        target_semantic_type="POSITION",
        mapping_version="money-field-map-1",
        approved=True,
        field_projection=(("exposure", "gross_exposure"),),
        field_dimensions=(("gross_exposure", "MONETARY"),),
        currency_policy="FX_NORMALIZE",
        domain_views=("TPS", "RISK"),
        claim_types=("RISK",),
    )
    kwargs = dict(
        mapping_rules=(rule,),
        allowed_target_types=("POSITION",),
        allowed_domain_views=("TPS", "RISK"),
        claim_type="RISK",
    )
    assert project_source_native_record(raw_record, **kwargs) is None
    normalized = dict(raw_record, normalized_gross_exposure=100000.0, normalized_currency="USD")
    projected = project_source_native_record(normalized, **kwargs)
    assert projected is not None
    assert projected["exposure"] == 100000.0
    assert projected["currency"] == "USD"
    assert projected["source_native_currency"] == "EUR"
    assert projected["metadata"]["source_native_projection"]["normalized_fields"] == ("exposure",)


def test_mapping_enforces_required_scope_fields(raw_record):
    raw_record["institutional_source_record_type"] = "NATIVE_POSITION_V9"
    raw_record["source_adapter_family"] = "institutional_source_adapter"
    raw_record["source_schema_version"] = "schema-1"
    rule = raw_position_rule(required_scope_fields=("portfolio_id",))
    decision = resolve_mapping(raw_record, (rule,), object_kind="INSTITUTIONAL_SOURCE_RECORD")
    assert decision["mapping_status"] == "MAPPING_CONTRACT_MISMATCH"
    assert decision["mapping_reason"] == "REQUIRED_SOURCE_SCOPE_MISSING"
    raw_record["metadata"]["institutional_source_scope"] = {"portfolio_id": "portfolio-1"}
    assert resolve_mapping(raw_record, (rule,), object_kind="INSTITUTIONAL_SOURCE_RECORD")["mapping_status"] == "APPROVED"


def test_tps_projects_only_approved_raw_records_and_keeps_metrics_separate(raw_record, metric):
    adapter = TPSRegistryAdapter(source_native_mapping_catalog=SourceNativeMappingCatalog(rules=(raw_position_rule(),)))
    context = adapter.build_context(
        scope=PerformanceScope(workspace_id=11, claim_schema_id=5, metadata={"claim_type": "RISK"}),
        registry_context={
            "evidence": {
                "INSTITUTIONAL_SOURCE_RECORD": (raw_record,),
                "SOURCE_METRIC": (metric,),
            },
            "metadata": {"source_native_contract": {"claim_type": "RISK"}},
        },
    )
    assert len(context.institutional_source_records) == 1
    assert len(context.source_metrics) == 1
    assert len(context.positions) == 1
    assert context.trades == ()
    assert context.positions[0]["source_evidence_id"] == raw_record["canonical_evidence_id"]
    assert context.metadata["source_native_projection_inventory"]["projected_object_count"] == 1
    assert context.metadata["source_native_projection_inventory"]["unprojected_object_count"] == 0


def test_das_inventories_metrics_and_uses_only_approved_raw_projection(raw_record, metric):
    adapter = DASRegistryAdapter(source_native_mapping_catalog=SourceNativeMappingCatalog(rules=(raw_position_rule(domain_views=("DAS", "RISK")),)))
    context = adapter.build_context(
        scope=AnalyticsScope(workspace_id=11, claim_id=8, metadata={"claim_type": "RISK"}),
        registry_context={
            "evidence": {
                "INSTITUTIONAL_SOURCE_RECORD": (raw_record,),
                "SOURCE_METRIC": (metric,),
            },
            "metadata": {"source_native_contract": {"claim_type": "RISK"}},
        },
    )
    assert len(context.evidence["institutional_source_records"]) == 1
    assert len(context.evidence["source_metrics"]) == 1
    assert len(context.evidence["positions"]) == 1
    assert context.metadata["source_native_metric_inventory"]["total_metrics"] == 1
    assert context.metadata["source_native_metric_usage_policy"].startswith("INVENTORIED_NOT_AUTO_CONSUMED")


def test_ucs_requires_specific_authoritative_requirement_for_source_metric(metric):
    resolver = ClaimEvidenceEligibilityResolver()
    generic_requirement = EvidenceRequirement(
        evidence_type="SOURCE_METRIC",
        level=EvidenceRequirementLevel.SUPPORTING,
        role=EvidenceRole.SUPPORTING,
        origin=EvidenceOrigin.ACQUISITION,
        source_adapter_families=("institutional_source_adapter",),
        source_metric_keys=(),
    )
    specific_requirement = EvidenceRequirement(
        evidence_type="SOURCE_METRIC",
        level=EvidenceRequirementLevel.SUPPORTING,
        role=EvidenceRole.SUPPORTING,
        origin=EvidenceOrigin.ACQUISITION,
        source_adapter_families=("institutional_source_adapter",),
        source_metric_keys=("source_reported_var",),
    )
    assert resolver._match_requirements(metric, (generic_requirement,), claim_type=ClaimType.RISK) == ()
    # Exact key allow-listing is necessary but not sufficient. The source-native
    # catalog must also approve the exact source/schema/key and required environment.
    assert resolver._match_requirements(metric, (specific_requirement,), claim_type=ClaimType.RISK) == ()
    metric_rule = MappingRule(
        source_adapter_family="institutional_source_adapter",
        source_schema_version="schema-1",
        native_object_kind="SOURCE_METRIC",
        native_key="source_reported_var",
        target_semantic_type="SOURCE_METRIC",
        mapping_version="1.0.0",
        approved=True,
        quantity_dimension="RATIO",
        claim_types=("RISK",),
        evidence_role="SUPPORTING",
    )
    approved_resolver = ClaimEvidenceEligibilityResolver(
        source_native_mapping_catalog=SourceNativeMappingCatalog(rules=(metric_rule,))
    )
    assert approved_resolver._match_requirements(metric, (specific_requirement,), claim_type=ClaimType.RISK) == (specific_requirement,)
    required_requirement = EvidenceRequirement(
        evidence_type="SOURCE_METRIC",
        level=EvidenceRequirementLevel.REQUIRED,
        role=EvidenceRole.PRIMARY,
        origin=EvidenceOrigin.ACQUISITION,
        source_adapter_families=("institutional_source_adapter",),
        source_metric_keys=("source_reported_var",),
    )
    # The exact key alone cannot satisfy a REQUIRED obligation.
    assert resolver._match_requirements(metric, (required_requirement,), claim_type=ClaimType.RISK) == ()
    assert approved_resolver._match_requirements(metric, (required_requirement,), claim_type=ClaimType.RISK) == ()
    required_rule = MappingRule(
        source_adapter_family="institutional_source_adapter",
        source_schema_version="schema-1",
        native_object_kind="SOURCE_METRIC",
        native_key="source_reported_var",
        target_semantic_type="SOURCE_METRIC",
        mapping_version="1.0.1",
        approved=True,
        quantity_dimension="RATIO",
        claim_types=("RISK",),
        evidence_role="REQUIRED",
    )
    required_resolver = ClaimEvidenceEligibilityResolver(
        source_native_mapping_catalog=SourceNativeMappingCatalog(rules=(required_rule,))
    )
    assert required_resolver._match_requirements(metric, (required_requirement,), claim_type=ClaimType.RISK) == (required_requirement,)



def test_default_catalog_has_exact_support_only_test_raw_record_mappings():
    raw_rules = tuple(
        rule for rule in DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG.rules
        if rule.native_object_kind == "INSTITUTIONAL_SOURCE_RECORD"
    )
    assert len(raw_rules) == 73
    assert DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG.catalog_version == "TTL-SOURCE-NATIVE-CATALOG-SYNTHETIC-TEST-V2"
    assert DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG.approved_rule_count == 216
    assert all(rule.approved for rule in raw_rules)
    assert all(rule.source_system_id for rule in raw_rules)
    assert all(rule.allowed_environments == ("TEST",) for rule in raw_rules)
    assert all(rule.evidence_role == "SUPPORTING" for rule in raw_rules)
    assert all(len(rule.claim_types) == 1 and rule.claim_types == rule.domain_views for rule in raw_rules)


def test_unmapped_native_record_cannot_bypass_mapping_via_taxonomy(raw_record):
    from copy import deepcopy

    record = deepcopy(raw_record)
    record.update({
        "institutional_source_record_type": "RISK_SNAPSHOT",
        "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
        "institutional_source_system_id": "unapproved-risk-source",
        "source_schema_version": "mcc-risk-v1",
        "institutional_source_environment": "TEST",
        "origin": "ACQUISITION",
    })
    before = deepcopy(record)
    requirement = EvidenceRequirement(
        evidence_type="risk_snapshot",
        level=EvidenceRequirementLevel.SUPPORTING,
        role=EvidenceRole.SUPPORTING,
        origin=EvidenceOrigin.ACQUISITION,
        source_adapter_families=("INSTITUTIONAL_SOURCE_ADAPTER",),
    )
    resolver = ClaimEvidenceEligibilityResolver()
    assert resolver._match_requirements(record, (requirement,), claim_type=ClaimType.RISK) == ()
    assert record == before, "A failed mapping decision must not mutate canonical evidence."


def test_exact_raw_support_mapping_works_only_with_proven_test_environment():
    from copy import deepcopy

    record = {
        "canonical_evidence_id": "canonical-iec-risk-snapshot-001",
        "evidence_type": "INSTITUTIONAL_SOURCE_RECORD",
        "institutional_source_record_type": "RISK_SNAPSHOT",
        "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
        "institutional_source_system_id": "ttl-iec-wave16-sample-risk-api",
        "source_schema_version": "sample-risk-v1",
        "institutional_source_environment": "TEST",
        "institutional_source_scope": {"portfolio_ids": ["portfolio-1"]},
        "origin": "ACQUISITION",
        "metadata": {"institutional_source_fields": {"portfolio_id": "portfolio-1", "gross_exposure": 100.0}},
    }
    before = deepcopy(record)
    requirement = EvidenceRequirement(
        evidence_type="risk_snapshot",
        level=EvidenceRequirementLevel.SUPPORTING,
        role=EvidenceRole.SUPPORTING,
        origin=EvidenceOrigin.ACQUISITION,
        source_adapter_families=("INSTITUTIONAL_SOURCE_ADAPTER",),
    )
    descriptor = describe_source_native_record(record, mapping_rules=DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG.rules)
    assert descriptor["mapping_status"] == "APPROVED"
    assert descriptor["target_semantic_type"] == "RISK_SNAPSHOT"
    assert descriptor["mapping_version"] == "TTL_SYNTHETIC_TEST_SOURCE_RECORDS_V1"
    resolver = ClaimEvidenceEligibilityResolver()
    assert resolver._match_requirements(record, (requirement,), claim_type=ClaimType.RISK) == (requirement,)
    assert record == before, "Mapping and claim matching must leave source evidence byte-for-byte unchanged in memory."

    # The historical object is kept out when its registration-time environment is unproven.
    historical = deepcopy(record)
    historical.pop("institutional_source_environment")
    historical_descriptor = describe_source_native_record(
        historical, mapping_rules=DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG.rules
    )
    assert historical_descriptor["mapping_status"] == "MAPPING_CONTRACT_MISMATCH"
    assert historical_descriptor["mapping_reason"] == "SOURCE_ENVIRONMENT_NOT_ALLOWED_OR_MISSING"
    assert resolver._match_requirements(historical, (requirement,), claim_type=ClaimType.RISK) == ()

def test_metric_mapping_validity_bounds_are_date_aware_and_fail_closed(metric):
    today_rule = MappingRule(
        source_adapter_family="institutional_source_adapter",
        source_schema_version="schema-1",
        native_object_kind="SOURCE_METRIC",
        native_key="source_reported_var",
        target_semantic_type="SOURCE_METRIC",
        mapping_version="today-inclusive",
        approved=True,
        quantity_dimension="RATIO",
        valid_from=date.today().isoformat(),
        valid_until=date.today().isoformat(),
    )
    assert resolve_mapping(metric, (today_rule,), object_kind="SOURCE_METRIC")["mapping_status"] == "APPROVED"
    malformed = MappingRule(
        source_adapter_family="institutional_source_adapter",
        source_schema_version="schema-1",
        native_object_kind="SOURCE_METRIC",
        native_key="source_reported_var",
        target_semantic_type="SOURCE_METRIC",
        mapping_version="bad-bound",
        approved=True,
        quantity_dimension="RATIO",
        valid_until="not-an-iso-date",
    )
    assert resolve_mapping(metric, (malformed,), object_kind="SOURCE_METRIC")["mapping_status"] == "UNMAPPED"


def test_mapping_enforces_unit_environment_scope_and_lineage(metric):
    metric.update({
        "source_metric_unit": "ratio",
        "institutional_source_environment": "PRODUCTION",
        "source_metric_input_basis": "daily valuation snapshot",
        "source_metric_producer": "risk-engine",
    })
    rule = MappingRule(
        source_adapter_family="institutional_source_adapter",
        source_schema_version="schema-1",
        native_object_kind="SOURCE_METRIC",
        native_key="source_reported_var",
        target_semantic_type="SOURCE_METRIC",
        mapping_version="fitness-1",
        approved=True,
        quantity_dimension="RATIO",
        unit="ratio",
        methodology_name="historical_var",
        allowed_environments=("PRODUCTION",),
        requires_input_basis=True,
        required_lineage_fields=("source_metric_producer",),
    )
    assert resolve_mapping(metric, (rule,), object_kind="SOURCE_METRIC")["mapping_status"] == "APPROVED"
    metric["source_metric_unit"] = "USD"
    assert resolve_mapping(metric, (rule,), object_kind="SOURCE_METRIC")["mapping_reason"] == "SOURCE_METRIC_UNIT_MISMATCH"
    metric["source_metric_unit"] = "ratio"
    metric["institutional_source_environment"] = "TEST"
    assert resolve_mapping(metric, (rule,), object_kind="SOURCE_METRIC")["mapping_reason"] == "SOURCE_ENVIRONMENT_NOT_ALLOWED_OR_MISSING"
    metric["institutional_source_environment"] = "PRODUCTION"
    metric.pop("source_metric_input_basis")
    assert resolve_mapping(metric, (rule,), object_kind="SOURCE_METRIC")["mapping_reason"] == "SOURCE_METRIC_INPUT_BASIS_MISSING"


def test_tps_keeps_an_unknown_category_visible_as_unconsumed(raw_record):
    adapter = TPSRegistryAdapter()
    context = adapter.build_context(
        scope=PerformanceScope(workspace_id=11, claim_schema_id=5, metadata={"claim_type": "RISK"}),
        registry_context={"evidence": {"NEW_RISK_VENDOR_CLASS_V9": (raw_record,)}},
    )
    assert len(context.unmapped_source_evidence) == 1
    assert context.unmapped_source_evidence[0]["source_class"] == "NEW_RISK_VENDOR_CLASS_V9"
    assert "NEW_RISK_VENDOR_CLASS_V9" in context.metadata["unconsumed_evidence_classes"]


def test_tvs_profiles_source_metric_as_report_not_truth(metric):
    context = build_verification_context(
        scope=VerificationScope(claim_schema_id=9, workspace_id=11, metadata={"claim_type": "RISK"}),
        registry_context={
            "evidence": {"SOURCE_METRIC": (metric,)},
            "eligible_evidence_records": (metric,),
            "metadata": {},
        },
    )
    profile = context.evidence_profile
    assert profile.metadata["v2_source_metric_policy"] == "SOURCE_REPORT_IS_NOT_PROOF_OF_TRUTH; UNMAPPED_METRICS_DO_NOT_GAIN_REQUIREMENT_CREDIT"
    assert profile.metadata["v2_source_metric_inventory"]["total_metrics"] == 1
    assert profile.metadata["v2_source_metric_inventory"]["source_metrics"][0]["mapping_status"] == "UNMAPPED"
    assert profile.metadata["v2_source_metric_inventory"]["source_metrics"][0]["mapping_reason"] == "NO_APPROVED_EXACT_MAPPING"


def test_exact_server_mapping_can_assign_a_canonical_metric_key_without_rewriting_native_identity():
    """Canonical metric identity comes from a reviewed exact mapping, not the provider payload."""
    metric = {
        "canonical_evidence_id": "canonical-gateway-metric-001",
        "evidence_type": "SOURCE_METRIC",
        "source_metric_key": "mcc_gateway_uptime_fraction",
        "source_metric_value": 0.995,
        "source_metric_unit": "ratio",
        "quantity_dimension": "RATIO",
        "metric_definition_id": "mcc.gateway.availability.v1",
        "period_semantics": "WINDOW_AVAILABILITY",
        "source_metric_period_start": "2026-10-01T00:00:00Z",
        "source_metric_period_end": "2026-10-31T23:59:59Z",
        "source_metric_reported_at": "2026-11-01T00:05:00Z",
        "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
        "source_schema_version": "mcc-infrastructure-v1",
        "source_system_id": "meridian-crown-infrastructure-api",
        "source_environment": "PRODUCTION",
        "metadata": {},
    }
    rule = MappingRule(
        source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
        source_schema_version="mcc-infrastructure-v1",
        native_object_kind="SOURCE_METRIC",
        native_key="mcc_gateway_uptime_fraction",
        target_semantic_type="SOURCE_METRIC",
        mapping_version="MCC-GATEWAY-METRIC-CROSSWALK-V1",
        approved=True,
        source_system_id="meridian-crown-infrastructure-api",
        quantity_dimension="RATIO",
        metric_definition_id="mcc.gateway.availability.v1",
        period_semantics="WINDOW_AVAILABILITY",
        allowed_environments=("PRODUCTION",),
        claim_types=("INFRASTRUCTURE",),
        evidence_role="SUPPORTING",
        canonical_metric_key="gateway_availability_ratio",
    )

    descriptor = describe_source_metric(metric, mapping_rules=(rule,))

    assert descriptor["mapping_status"] == "APPROVED"
    assert descriptor["native_key"] == "mcc_gateway_uptime_fraction"
    assert descriptor["canonical_metric_key"] == "gateway_availability_ratio"
    assert descriptor["mapping_fingerprint"] == rule.fingerprint()
    assert descriptor["quantity_dimension"] == "RATIO"


def test_source_payload_cannot_assign_canonical_metric_key_without_server_mapping():
    metric = {
        "canonical_evidence_id": "canonical-untrusted-metric-001",
        "evidence_type": "SOURCE_METRIC",
        "source_metric_key": "mcc_gateway_uptime_fraction",
        "source_metric_value": 0.995,
        "source_metric_unit": "ratio",
        "quantity_dimension": "RATIO",
        "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
        "source_schema_version": "mcc-infrastructure-v1",
        "source_system_id": "meridian-crown-infrastructure-api",
        "source_environment": "PRODUCTION",
        "canonical_metric_key": "gateway_availability_ratio",
        "metadata": {"canonical_source_metric_key": "gateway_availability_ratio"},
    }

    descriptor = describe_source_metric(metric, mapping_rules=())

    assert descriptor["mapping_status"] == "UNMAPPED"
    assert descriptor.get("canonical_metric_key") is None
    assert descriptor["native_key"] == "mcc_gateway_uptime_fraction"


def test_canonical_metric_key_is_part_of_explicit_mapping_fingerprint_but_not_legacy_fingerprint():
    base = dict(
        source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
        source_schema_version="schema-1",
        native_object_kind="SOURCE_METRIC",
        native_key="provider_metric",
        target_semantic_type="SOURCE_METRIC",
        mapping_version="map-v1",
        approved=True,
        source_system_id="provider-1",
        allowed_environments=("PRODUCTION",),
    )
    legacy_a = MappingRule(**base)
    legacy_b = MappingRule(**base, canonical_metric_key=None)
    canonical_a = MappingRule(**base, canonical_metric_key="gateway_availability_ratio")
    canonical_b = MappingRule(**base, canonical_metric_key="connection_availability_ratio")

    assert legacy_a.fingerprint() == legacy_b.fingerprint()
    assert canonical_a.fingerprint() != canonical_b.fingerprint()



def test_source_native_descriptors_preserve_the_complete_server_approved_proof_registry(metric, raw_record):
    from app.services.claim_operations_v2.proof_alternative_registry import (
        PROOF_KIND_RAW_RECORD,
        PROOF_KIND_SOURCE_METRIC,
        ProofAlternative,
        DEFAULT_PROOF_ALTERNATIVE_REGISTRY_VERSION,
    )

    metric_alternative = ProofAlternative(
        alternative_id="risk-metric-proof",
        group_id="risk-metric-proof-group",
        registry_version=DEFAULT_PROOF_ALTERNATIVE_REGISTRY_VERSION,
        claim_type="RISK",
        target_requirement="SOURCE_METRIC",
        proof_kind=PROOF_KIND_SOURCE_METRIC,
        approval_status="APPROVED",
        approval_reference="ADR-RISK-METRIC",
        source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
        source_profile_id="risk-source-profile",
        source_evidence_profile_version=1,
        source_schema_version="schema-1",
        source_adapter_ref="institutional-https-json-v1",
        accepted_metric_keys=("source_reported_var",),
        metadata={
            "claim_family": "RISK_CONTROLS",
            "pillar_refs": ("RISK",),
            "conditional_required": False,
            "requirement_level": "REQUIRED",
            "requirement_role": "PRIMARY",
        },
    )
    metric_payloads = (metric_alternative.to_payload(),)
    metric["metadata"]["proof_alternative_registry_contracts"] = metric_payloads
    metric_descriptor = describe_source_metric(metric)
    assert metric_descriptor["proof_alternative_registry_contracts"] == metric_payloads

    raw_alternative = ProofAlternative(
        alternative_id="risk-raw-proof",
        group_id="risk-raw-proof-group",
        registry_version=DEFAULT_PROOF_ALTERNATIVE_REGISTRY_VERSION,
        claim_type="RISK",
        target_requirement="NATIVE_POSITION_V9",
        proof_kind=PROOF_KIND_RAW_RECORD,
        approval_status="APPROVED",
        approval_reference="ADR-RISK-RAW",
        source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
        source_profile_id="risk-source-profile",
        source_evidence_profile_version=1,
        source_schema_version="schema-1",
        source_adapter_ref="institutional-https-json-v1",
        native_record_types=("NATIVE_POSITION_V9",),
        required_fields=("native_position_id",),
        metadata={
            "claim_family": "RISK_CONTROLS",
            "pillar_refs": ("RISK",),
            "conditional_required": False,
            "requirement_level": "REQUIRED",
            "requirement_role": "PRIMARY",
        },
    )
    raw_payloads = (raw_alternative.to_payload(),)
    raw_record["metadata"]["proof_alternative_registry_contracts"] = raw_payloads
    raw_descriptor = describe_source_native_record(raw_record)
    assert raw_descriptor["proof_alternative_registry_contracts"] == raw_payloads

