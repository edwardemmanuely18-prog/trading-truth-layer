from __future__ import annotations

from dataclasses import replace

import pytest

from app.services.source_native_contract_v2 import MappingRule
from app.services.claim_operations_v2.evidence_eligibility import ClaimEvidenceEligibilityResolver
from app.services.claim_operations_v2.models import (
    CLAIM_EVIDENCE_MATRIX,
    ClaimScope,
    ClaimType,
    EvidenceOrigin,
    EvidenceRequirement,
    EvidenceRequirementLevel,
    EvidenceRequirementProfile,
    EvidenceRole,
    ScopeBoundary,
    ScopeBoundaryType,
    ScopeInclusionMode,
)


DIRECT_CLAIM_TYPES = (
    ClaimType.IDENTITY,
    ClaimType.INFRASTRUCTURE,
    ClaimType.FINANCIAL,
    ClaimType.TRADING,
    ClaimType.RISK,
    ClaimType.GOVERNANCE,
    ClaimType.DUE_DILIGENCE,
    ClaimType.COMPLIANCE,
    ClaimType.INTEGRITY,
    ClaimType.REPUTATION,
    ClaimType.TRANSPARENCY,
)


def _required_acquisition_requirement(claim_type: ClaimType) -> EvidenceRequirement | None:
    requirements = CLAIM_EVIDENCE_MATRIX[claim_type]
    requirement = next((
        requirement
        for requirement in requirements
        if requirement.level == EvidenceRequirementLevel.REQUIRED
        and requirement.origin == EvidenceOrigin.ACQUISITION
        and not requirement.conditional_required
    ), None)
    # These tests exercise an explicit claim obligation, not the static source-class catalog.
    return replace(requirement, lifecycle_enforcement="REQUIRED") if requirement is not None else None


def _explicit_gateway_requirement() -> EvidenceRequirement:
    requirement = next(
        item for item in CLAIM_EVIDENCE_MATRIX[ClaimType.INFRASTRUCTURE]
        if item.evidence_type.upper() == "GATEWAY"
        and item.level == EvidenceRequirementLevel.REQUIRED
    )
    return replace(requirement, lifecycle_enforcement="REQUIRED")


DIRECT_CLAIM_TYPES_WITH_REQUIRED_ACQUISITION = tuple(
    claim_type for claim_type in DIRECT_CLAIM_TYPES
    if _required_acquisition_requirement(claim_type) is not None
)


def _raw_record_for(claim_type: ClaimType, requirement: EvidenceRequirement, *, mapping_role: str = "REQUIRED"):
    schema = f"provider-{claim_type.value.lower()}-v1"
    system = f"provider-{claim_type.value.lower()}"
    native_key = f"native_{claim_type.value.lower()}_required"
    rule = MappingRule(
        source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
        source_schema_version=schema,
        native_object_kind="INSTITUTIONAL_SOURCE_RECORD",
        native_key=native_key,
        target_semantic_type=str(requirement.evidence_type).strip().upper(),
        mapping_version="test-approved-map-v1",
        approved=True,
        source_system_id=system,
        allowed_environments=("PRODUCTION",),
        claim_types=(claim_type.value,),
        evidence_role=mapping_role,
    )
    record = {
        "canonical_evidence_id": f"evidence-{claim_type.value.lower()}-01",
        "evidence_type": "INSTITUTIONAL_SOURCE_RECORD",
        "institutional_source_record_type": native_key,
        "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
        "source_schema_version": schema,
        "source_system_id": system,
        "source_environment": "PRODUCTION",
        "institutional_source_connection_id": "connection-1",
        "origin": "ACQUISITION",
        "observed_at": "2026-10-15T12:00:00Z",
        "metadata": {"institutional_source_fields": {"record_id": "row-01"}},
    }
    return record, rule


def _gateway_metric(*, canonical_key="gateway_availability_ratio", period_start="2026-10-01", period_end="2026-10-31"):
    record = {
        "canonical_evidence_id": "evidence-gateway-metric-01",
        "evidence_type": "SOURCE_METRIC",
        "source_metric_key": "provider_gateway_health_percent",
        "source_metric_value": 0.997,
        "source_metric_unit": "ratio",
        "source_metric_quantity_dimension": "RATIO",
        "source_metric_currency": None,
        "source_metric_period_start": period_start,
        "source_metric_period_end": period_end,
        "source_metric_period_semantics": "FULL_PERIOD_RATIO",
        "source_metric_definition_id": "gateway-availability-definition-v1",
        "source_metric_methodology_name": "gateway-availability-aggregation",
        "source_metric_methodology_version": "v1",
        "source_metric_input_basis": "SOURCE_RECORDS",
        "source_metric_input_evidence_refs": ["raw-gateway-observation-1"],
        "source_metric_scope": {"gateway_id": "gateway-1"},
        "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
        "source_schema_version": "provider-infrastructure-v1",
        "source_system_id": "provider-infrastructure",
        "source_environment": "PRODUCTION",
        "institutional_source_connection_id": "connection-1",
        "origin": "ACQUISITION",
        "freshness_status": "CURRENT",
        "conflict_status": "NONE",
    }
    rule = MappingRule(
        source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
        source_schema_version="provider-infrastructure-v1",
        native_object_kind="SOURCE_METRIC",
        native_key="provider_gateway_health_percent",
        target_semantic_type="SOURCE_METRIC",
        mapping_version="provider-infrastructure-metrics-v1",
        approved=True,
        source_system_id="provider-infrastructure",
        quantity_dimension="RATIO",
        metric_definition_id="gateway-availability-definition-v1",
        methodology_name="gateway-availability-aggregation",
        methodology_version="v1",
        period_semantics="FULL_PERIOD_RATIO",
        allowed_environments=("PRODUCTION",),
        claim_types=("INFRASTRUCTURE",),
        evidence_role="SUPPORTING",
        canonical_metric_key=canonical_key,
    )
    return record, rule


def test_required_acquisition_profiles_allow_governed_iec_route_for_all_direct_claim_types():
    for claim_type in DIRECT_CLAIM_TYPES:
        for requirement in CLAIM_EVIDENCE_MATRIX[claim_type]:
            if requirement.level == EvidenceRequirementLevel.REQUIRED and requirement.origin == EvidenceOrigin.ACQUISITION:
                assert "INSTITUTIONAL_SOURCE_ADAPTER" in requirement.source_adapter_families
    assert ClaimType.TRUST_INTELLIGENCE not in DIRECT_CLAIM_TYPES


@pytest.mark.parametrize("claim_type", DIRECT_CLAIM_TYPES_WITH_REQUIRED_ACQUISITION)
def test_exact_approved_raw_iec_mapping_can_match_canonical_required_semantics_for_each_direct_type(claim_type):
    requirement = _required_acquisition_requirement(claim_type)
    assert requirement is not None
    record, rule = _raw_record_for(claim_type, requirement)
    resolver = ClaimEvidenceEligibilityResolver(source_native_mapping_rules=(rule,))

    # This also proves the requirement's source_metric_keys allow-list, if present,
    # is not applied to raw records mapped to the exact required semantic.
    raw_requirement = replace(requirement, source_metric_keys=("unrelated_metric_key",))
    matches = resolver._match_requirements(
        record,
        (raw_requirement,),
        claim_type=claim_type,
        claim_scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
    )
    assert matches == (raw_requirement,)


def test_raw_iec_mapping_with_supporting_role_cannot_satisfy_required_obligation():
    claim_type = ClaimType.INFRASTRUCTURE
    requirement = _required_acquisition_requirement(claim_type)
    assert requirement is not None
    record, rule = _raw_record_for(claim_type, requirement, mapping_role="SUPPORTING")
    resolver = ClaimEvidenceEligibilityResolver(source_native_mapping_rules=(rule,))
    assert resolver._match_requirements(
        record,
        (requirement,),
        claim_type=claim_type,
        claim_scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
    ) == ()


def test_catalogued_metric_key_can_satisfy_only_its_exact_infrastructure_requirement():
    requirement = _explicit_gateway_requirement()
    record, rule = _gateway_metric()
    resolver = ClaimEvidenceEligibilityResolver(source_native_mapping_rules=(rule,))
    matches = resolver._match_requirements(
        record,
        (requirement,),
        claim_type=ClaimType.INFRASTRUCTURE,
        claim_scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
    )
    assert matches == (requirement,)


def test_generic_uptime_cannot_substitute_for_gateway_availability():
    requirement = _explicit_gateway_requirement()
    record, rule = _gateway_metric(canonical_key="uptime_ratio")
    resolver = ClaimEvidenceEligibilityResolver(source_native_mapping_rules=(rule,))
    assert resolver._match_requirements(
        record,
        (requirement,),
        claim_type=ClaimType.INFRASTRUCTURE,
        claim_scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
    ) == ()


def test_point_in_time_ratio_cannot_cover_full_month_requirement():
    requirement = _explicit_gateway_requirement()
    record, rule = _gateway_metric(
        period_start="2026-10-21T04:28:00Z",
        period_end="2026-10-21T04:28:00Z",
    )
    resolver = ClaimEvidenceEligibilityResolver(source_native_mapping_rules=(rule,))
    assert resolver._match_requirements(
        record,
        (requirement,),
        claim_type=ClaimType.INFRASTRUCTURE,
        claim_scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
    ) == ()


def test_unmapped_raw_iec_object_does_not_match_by_native_name_alone():
    claim_type = ClaimType.INFRASTRUCTURE
    requirement = _required_acquisition_requirement(claim_type)
    record, _rule = _raw_record_for(claim_type, requirement)
    resolver = ClaimEvidenceEligibilityResolver(source_native_mapping_rules=())
    assert resolver._match_requirements(
        record,
        (requirement,),
        claim_type=claim_type,
        claim_scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
    ) == ()


def test_resolve_counts_exact_governed_raw_iec_evidence_toward_requirement_coverage():
    """End-to-end proof that the new IEC route affects canonical coverage, not only matching."""
    claim_type = ClaimType.INFRASTRUCTURE
    requirement = _required_acquisition_requirement(claim_type)
    assert requirement is not None
    record, rule = _raw_record_for(claim_type, requirement)
    record["evidence_period_start"] = "2026-10-01T00:00:00Z"
    record["evidence_period_end"] = "2026-10-31T23:59:59Z"
    resolver = ClaimEvidenceEligibilityResolver(
        evidence_matrix={claim_type: (requirement,)},
        source_native_mapping_rules=(rule,),
    )

    result = resolver.resolve(
        claim_type=claim_type,
        scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
        registry_context={
            "evidence": {"INSTITUTIONAL_SOURCE_RECORD": (record,)},
            "metadata": {"registry_snapshot_id": "test-snapshot-01"},
        },
    )

    assert result.counts["registered"] == 1
    assert result.counts["mapped"] == 1
    assert result.counts["eligible"] == 1
    assert result.counts["missing_required_requirements"] == 0
    assert result.counts["eligible_required_requirements"] == 1
    assert result.metadata["coverage"]["required_evidence_coverage_ratio"] == 1.0


def _explicit_iec_scope():
    return ClaimScope(
        period_start="2026-10-01",
        period_end="2026-10-31",
        boundaries=(ScopeBoundary(
            boundary_type=ScopeBoundaryType.INSTITUTIONAL_SOURCE_CONNECTION,
            values=("connection-1",),
            mode=ScopeInclusionMode.INCLUDE,
            required=True,
        ),),
    )


@pytest.mark.parametrize("claim_type", DIRECT_CLAIM_TYPES_WITH_REQUIRED_ACQUISITION)
def test_legacy_saved_profile_without_adapter_allowlist_accepts_only_exact_required_iec_mapping(claim_type):
    """A V4 saved profile must remain usable after IEC adoption without rewriting Plane A."""
    requirement = _required_acquisition_requirement(claim_type)
    assert requirement is not None
    legacy_requirement = replace(requirement, source_adapter_families=())
    record, rule = _raw_record_for(claim_type, legacy_requirement)
    record["institutional_source_connection_id"] = "connection-1"
    resolver = ClaimEvidenceEligibilityResolver(
        evidence_matrix={claim_type: (legacy_requirement,)},
        source_native_mapping_rules=(rule,),
    )

    matches = resolver._match_requirements(
        record,
        (legacy_requirement,),
        claim_type=claim_type,
        claim_scope=_explicit_iec_scope(),
    )
    assert matches == (legacy_requirement,)

    # The same provider-supplied native row cannot match without an explicit
    # claim scope that names the IEC connection.
    assert resolver._match_requirements(
        record,
        (legacy_requirement,),
        claim_type=claim_type,
        claim_scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
    ) == ()


def test_materialized_resolver_uses_saved_requirement_profile_not_a_different_global_matrix():
    claim_type = ClaimType.INFRASTRUCTURE
    requirement = _explicit_gateway_requirement()
    legacy_requirement = replace(requirement, source_adapter_families=())
    record, rule = _raw_record_for(claim_type, legacy_requirement)
    record["institutional_source_connection_id"] = "connection-1"
    profile = EvidenceRequirementProfile(claim_type=claim_type, requirements=(legacy_requirement,))
    resolver = ClaimEvidenceEligibilityResolver(
        evidence_matrix={claim_type: (requirement,)},
        source_native_mapping_rules=(rule,),
    )

    result = resolver.resolve(
        claim_type=claim_type,
        scope=_explicit_iec_scope(),
        requirement_profile=profile,
        registry_context={
            "evidence": {"INSTITUTIONAL_SOURCE_RECORD": (record,)},
            "metadata": {"registry_snapshot_id": "saved-profile-test-01"},
        },
    )

    assert result.metadata["requirement_profile_id"] == "IEC_GOVERNED_SAVED_PROFILE_V1"
    assert result.counts["required_requirements"] == 1
    assert result.counts["mapped_required_requirements"] == 1
    assert result.counts["eligible_required_requirements"] == 1
    assert result.missing_required_requirements == ()


def test_metric_alternative_legacy_empty_adapter_allowlist_works_only_for_explicit_iec_scope():
    requirement = _explicit_gateway_requirement()
    legacy_requirement = replace(requirement, source_adapter_families=())
    record, rule = _gateway_metric()
    record["institutional_source_connection_id"] = "connection-1"
    resolver = ClaimEvidenceEligibilityResolver(source_native_mapping_rules=(rule,))

    assert resolver._match_requirements(
        record,
        (legacy_requirement,),
        claim_type=ClaimType.INFRASTRUCTURE,
        claim_scope=_explicit_iec_scope(),
    ) == (legacy_requirement,)

    assert resolver._match_requirements(
        record,
        (legacy_requirement,),
        claim_type=ClaimType.INFRASTRUCTURE,
        claim_scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
    ) == ()


@pytest.mark.parametrize("claim_type", DIRECT_CLAIM_TYPES)
def test_saved_profile_is_selected_for_all_direct_claim_types_when_iec_scope_is_present(claim_type):
    requirements = tuple(CLAIM_EVIDENCE_MATRIX[claim_type])
    profile = EvidenceRequirementProfile(claim_type=claim_type, requirements=requirements)
    resolver = ClaimEvidenceEligibilityResolver()

    resolved, _rules, profile_id = resolver._requirements_for_claim_scope(
        claim_type=claim_type,
        scope=_explicit_iec_scope(),
        requirement_profile=profile,
    )

    assert {item.evidence_type.upper() for item in resolved} == {
        item.evidence_type.upper() for item in requirements
    }
    assert profile_id in {
        "IEC_GOVERNED_SAVED_PROFILE_V1",
        "IEC_IDENTITY_SCOPED_V1",
        "IEC_IDENTITY_EXACT_MAPPING_REQUIRED_V1",
    }


def test_requirement_coverage_separates_mapped_from_eligible_for_all_direct_claim_types_with_required_acquisition():
    """Each direct claim type reports semantic mapping and eligibility separately."""
    for claim_type in DIRECT_CLAIM_TYPES_WITH_REQUIRED_ACQUISITION:
        requirement = _required_acquisition_requirement(claim_type)
        assert requirement is not None
        record, rule = _raw_record_for(claim_type, requirement)
        record["evidence_period_start"] = "2026-10-01T00:00:00Z"
        record["evidence_period_end"] = "2026-10-31T23:59:59Z"
        resolver = ClaimEvidenceEligibilityResolver(
            evidence_matrix={claim_type: (requirement,)},
            source_native_mapping_rules=(rule,),
        )
        result = resolver.resolve(
            claim_type=claim_type,
            scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
            registry_context={"evidence": {"INSTITUTIONAL_SOURCE_RECORD": (record,)}, "metadata": {"registry_snapshot_id": f"test-{claim_type.value}"}},
        )
        assert result.counts["mapped_required_requirements"] == 1
        assert result.counts["eligible_required_requirements"] == 1
        assert result.counts["missing_required_requirements"] == 0
        assert result.metadata["coverage"]["requirement_mapping_coverage_ratio"] == 1.0
        assert result.metadata["coverage"]["required_evidence_coverage_ratio"] == 1.0
        assert result.metadata["coverage"]["evidence_class_coverage_ratio"] == 1.0
        assert result.metadata["coverage"]["eligible_evidence_class_coverage_ratio"] == 1.0


def test_mapped_but_out_of_period_source_does_not_count_as_required_evidence_coverage():
    """A governed mapping exists, but out-of-period evidence cannot satisfy the requirement."""
    claim_type = ClaimType.INFRASTRUCTURE
    requirement = _required_acquisition_requirement(claim_type)
    assert requirement is not None
    record, rule = _raw_record_for(claim_type, requirement)
    # Keep source and mapping provenance valid, but place the record outside the claim period.
    # It should be recognized as a mapped representation, yet not satisfy October evidence.
    record["evidence_period_start"] = "2026-11-01T00:00:00Z"
    record["evidence_period_end"] = "2026-11-30T23:59:59Z"
    resolver = ClaimEvidenceEligibilityResolver(
        evidence_matrix={claim_type: (requirement,)},
        source_native_mapping_rules=(rule,),
    )
    result = resolver.resolve(
        claim_type=claim_type,
        scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
        registry_context={"evidence": {"INSTITUTIONAL_SOURCE_RECORD": (record,)}, "metadata": {"registry_snapshot_id": "test-ineligible-environment"}},
    )
    coverage = result.metadata["coverage"]
    assert result.counts["mapped_required_requirements"] == 1
    assert result.counts["eligible_required_requirements"] == 0
    assert result.counts["missing_required_requirements"] == 1
    assert coverage["requirement_mapping_coverage_ratio"] == 1.0
    assert coverage["required_evidence_coverage_ratio"] == 0.0
    assert coverage["evidence_class_coverage_ratio"] == 1.0
    assert coverage["eligible_evidence_class_coverage_ratio"] == 0.0


def test_source_metric_alias_is_counted_against_canonical_requirement_not_registry_class_name():
    """An approved metric alias can establish the canonical class without making SOURCE_METRIC the requirement."""
    claim_type = ClaimType.INFRASTRUCTURE
    requirement = _explicit_gateway_requirement()
    record, rule = _gateway_metric()
    resolver = ClaimEvidenceEligibilityResolver(
        evidence_matrix={claim_type: (requirement,)},
        source_native_mapping_rules=(rule,),
    )
    result = resolver.resolve(
        claim_type=claim_type,
        scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
        registry_context={"evidence": {"SOURCE_METRIC": (record,)}, "metadata": {"registry_snapshot_id": "test-gateway-metric-alias"}},
    )
    coverage = result.metadata["coverage"]
    assert result.counts["eligible_required_requirements"] == 1
    assert result.counts["missing_required_requirements"] == 0
    assert coverage["evidence_class_coverage_ratio"] == 1.0
    assert coverage["eligible_evidence_class_coverage_ratio"] == 1.0
