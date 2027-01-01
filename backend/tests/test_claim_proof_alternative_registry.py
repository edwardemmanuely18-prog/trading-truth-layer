from __future__ import annotations

import pytest

from app.services.claim_operations_v2.proof_alternative_registry import (
    DEFAULT_PROOF_ALTERNATIVE_REGISTRY_VERSION,
    PROOF_KIND_RAW_AND_SOURCE_METRIC,
    PROOF_KIND_RAW_RECORD,
    PROOF_KIND_SOURCE_METRIC,
    ProofAlternative,
    ProofAlternativeRegistry,
    ProofAlternativeRegistryError,
)
from app.services.claim_operations_v2.claim_materialization import ClaimMaterializationService
from app.services.claim_operations_v2.models import ClaimType
from types import SimpleNamespace


REGISTRY_VERSION = DEFAULT_PROOF_ALTERNATIVE_REGISTRY_VERSION
GROUP_ID = "financial:portfolio-valuation-established"


def _alternative(
    alternative_id: str,
    *,
    proof_kind: str = PROOF_KIND_RAW_RECORD,
    source_profile_id: str | None = None,
    source_schema_version: str | None = None,
    source_adapter_ref: str | None = None,
    native_record_types: tuple[str, ...] = ("PORTFOLIO_VALUATION",),
    required_fields: tuple[str, ...] = ("portfolio_id", "valuation_date", "currency", "value"),
    accepted_metric_keys: tuple[str, ...] = (),
    **overrides,
) -> ProofAlternative:
    values = {
        "alternative_id": alternative_id,
        "group_id": GROUP_ID,
        "registry_version": REGISTRY_VERSION,
        "claim_type": "FINANCIAL",
        "target_requirement": "PORTFOLIO_VALUATION_ESTABLISHED",
        "proof_kind": proof_kind,
        "approval_status": "APPROVED",
        "approval_reference": f"ADR-{alternative_id}",
        "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
        "source_profile_id": source_profile_id or "fixture-source-profile-v1",
        "source_schema_version": source_schema_version or "fixture-schema-v1",
        "source_adapter_ref": source_adapter_ref or "fixture-adapter:v1",
        "source_evidence_profile_version": 1,
        "native_record_types": native_record_types,
        "required_fields": required_fields,
        "accepted_metric_keys": accepted_metric_keys,
        "minimum_coverage_ratio": 0.95,
        "minimum_independent_sources": 1,
        "scope_policy_ref": "FINANCIAL-VALUATION-SCOPE-V1",
        "time_coverage_policy_ref": "FINANCIAL-VALUATION-PERIOD-V1",
        "freshness_policy_ref": "FINANCIAL-VALUATION-FRESHNESS-V1",
        "authority_policy_ref": "FINANCIAL-VALUATION-AUTHORITY-V1",
        "independence_policy_ref": "FINANCIAL-VALUATION-INDEPENDENCE-V1",
    }
    values.update(overrides)
    return ProofAlternative(**values)


def _quality(**overrides):
    values = {
        "independent_source_count": 1,
        "independence_valid": True,
        "observed_source_profile_id": "fixture-source-profile-v1",
        "observed_source_evidence_profile_version": 1,
        "observed_source_schema_version": "fixture-schema-v1",
        "observed_source_adapter_ref": "fixture-adapter:v1",
        "coverage_ratio": 1.0,
        "scope_valid": True,
        "time_coverage_valid": True,
        "freshness_valid": True,
        "provenance_valid": True,
        "authority_valid": True,
        "integrity_valid": True,
    }
    values.update(overrides)
    return values


def test_one_semantic_requirement_accepts_raw_or_source_metric_proof():
    raw = _alternative(
        "institution-a-raw",
        source_profile_id="institution-a-profile",
        source_schema_version="schema-a-v3",
        source_adapter_ref="adp-a:v2",
    )
    metric = _alternative(
        "institution-b-metric",
        proof_kind=PROOF_KIND_SOURCE_METRIC,
        source_profile_id="institution-b-profile",
        source_schema_version="schema-b-v7",
        source_adapter_ref="adp-b:v1",
        native_record_types=(),
        required_fields=(),
        accepted_metric_keys=("fund_nav_total",),
    )
    registry = ProofAlternativeRegistry(alternatives=(raw, metric))

    decision = registry.evaluate(
        claim_type="FINANCIAL",
        target_requirement="PORTFOLIO_VALUATION_ESTABLISHED",
        observed_metric_keys=("fund_nav_total",),
        observed_source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
        **_quality(
            observed_source_profile_id="institution-b-profile",
            observed_source_schema_version="schema-b-v7",
            observed_source_adapter_ref="adp-b:v1",
        ),
    )

    assert decision.eligible is True
    assert decision.satisfied_alternative_ids == ("institution-b-metric",)
    assert "institution-a-raw" in decision.rejected_alternatives
    assert "SOURCE_PROFILE_MISMATCH" in decision.rejected_alternatives["institution-a-raw"]
    assert registry.requirement_group_count == 1
    assert registry.alternative_count == 2


def test_raw_and_metric_policy_requires_both_components():
    combined = _alternative(
        "institution-d-combined",
        proof_kind=PROOF_KIND_RAW_AND_SOURCE_METRIC,
        native_record_types=("NAV_REPORT",),
        required_fields=("fund_id", "reporting_period", "currency", "nav_value"),
        accepted_metric_keys=("fund_nav_total",),
    )
    registry = ProofAlternativeRegistry(alternatives=(combined,))
    common = dict(
        claim_type="FINANCIAL",
        target_requirement="PORTFOLIO_VALUATION_ESTABLISHED",
        observed_record_types=("NAV_REPORT",),
        observed_fields=("fund_id", "reporting_period", "currency", "nav_value"),
        observed_source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
        **_quality(),
    )

    missing_metric = registry.evaluate(**common)
    complete = registry.evaluate(**{**common, "observed_metric_keys": ("fund_nav_total",)})

    assert missing_metric.eligible is False
    assert missing_metric.rejected_alternatives["institution-d-combined"] == (
        "REQUIRED_SOURCE_METRIC_KEYS_MISSING",
    )
    assert complete.eligible is True
    assert complete.satisfied_alternative_ids == ("institution-d-combined",)


def test_required_quality_controls_fail_closed_even_when_record_shape_matches():
    raw = _alternative("strict-raw")
    registry = ProofAlternativeRegistry(alternatives=(raw,))

    decision = registry.evaluate(
        claim_type="FINANCIAL",
        target_requirement="PORTFOLIO_VALUATION_ESTABLISHED",
        observed_record_types=("PORTFOLIO_VALUATION",),
        observed_fields=("portfolio_id", "valuation_date", "currency", "value"),
        observed_source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
    )

    assert decision.eligible is False
    reasons = decision.rejected_alternatives["strict-raw"]
    assert "SCOPE_NOT_VALIDATED" in reasons
    assert "FRESHNESS_NOT_VALIDATED" in reasons
    assert "PROVENANCE_NOT_VALIDATED" in reasons
    assert "SOURCE_AUTHORITY_NOT_VALIDATED" in reasons
    assert "EVIDENCE_INTEGRITY_NOT_VALIDATED" in reasons


def test_time_coverage_policy_is_mandatory_when_declared():
    raw = _alternative(
        "time-bound-raw",
        time_coverage_policy_ref="VALUATION_PERIOD_V1",
    )
    registry = ProofAlternativeRegistry(alternatives=(raw,))
    common = dict(
        claim_type="FINANCIAL",
        target_requirement="PORTFOLIO_VALUATION_ESTABLISHED",
        observed_record_types=("PORTFOLIO_VALUATION",),
        observed_fields=("portfolio_id", "valuation_date", "currency", "value"),
        observed_source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
        **_quality(),
    )

    missing_time_coverage = registry.evaluate(**{**common, "time_coverage_valid": False})
    valid_time_coverage = registry.evaluate(**{**common, "time_coverage_valid": True})

    assert missing_time_coverage.eligible is False
    assert "TIME_COVERAGE_NOT_VALIDATED" in missing_time_coverage.rejected_alternatives["time-bound-raw"]
    assert valid_time_coverage.eligible is True


def test_source_profile_schema_and_adapter_are_individually_enforced():
    raw = _alternative(
        "source-qualified-raw",
        source_profile_id="profile-expected",
        source_schema_version="schema-v4",
        source_adapter_ref="adapter-v3",
    )
    registry = ProofAlternativeRegistry(alternatives=(raw,))
    decision = registry.evaluate(
        claim_type="FINANCIAL",
        target_requirement="PORTFOLIO_VALUATION_ESTABLISHED",
        observed_record_types=("PORTFOLIO_VALUATION",),
        observed_fields=("portfolio_id", "valuation_date", "currency", "value"),
        observed_source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
        **_quality(
            observed_source_profile_id="profile-expected",
            observed_source_schema_version="schema-v5",
            observed_source_adapter_ref="adapter-v3",
        ),
    )

    assert decision.eligible is False
    assert decision.rejected_alternatives["source-qualified-raw"] == (
        "SOURCE_SCHEMA_VERSION_MISMATCH",
    )



def test_multiple_source_requirement_requires_validated_independence():
    strict = _alternative(
        "multi-source-raw",
        minimum_independent_sources=2,
    )
    registry = ProofAlternativeRegistry(alternatives=(strict,))
    decision = registry.evaluate(
        claim_type="FINANCIAL",
        target_requirement="PORTFOLIO_VALUATION_ESTABLISHED",
        observed_record_types=("PORTFOLIO_VALUATION",),
        observed_fields=("portfolio_id", "valuation_date", "currency", "value"),
        observed_source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
        **_quality(independent_source_count=2, independence_valid=False),
    )
    assert decision.eligible is False
    assert decision.rejected_alternatives["multi-source-raw"] == (
        "INDEPENDENCE_NOT_VALIDATED",
    )


def test_source_qualified_registry_rejects_duplicate_proof_contracts():
    first = _alternative("first", source_profile_id="same-profile")
    duplicate = _alternative("duplicate", source_profile_id="same-profile")
    with pytest.raises(ProofAlternativeRegistryError, match="duplicate source-qualified proof contract"):
        ProofAlternativeRegistry(alternatives=(first, duplicate))


def test_same_source_can_have_two_distinct_approved_proof_shapes():
    raw = _alternative(
        "raw-shape",
        source_profile_id="institution-profile",
        native_record_types=("PORTFOLIO_VALUATION",),
    )
    metric = _alternative(
        "metric-shape",
        proof_kind=PROOF_KIND_SOURCE_METRIC,
        source_profile_id="institution-profile",
        native_record_types=(),
        required_fields=(),
        accepted_metric_keys=("fund_nav_total",),
    )
    registry = ProofAlternativeRegistry(alternatives=(raw, metric))
    assert registry.alternative_count == 2


def test_unapproved_or_mixed_group_versions_fail_closed():
    with pytest.raises(ProofAlternativeRegistryError, match="only APPROVED"):
        _alternative("draft", approval_status="DRAFT")

    first = _alternative("group-a")
    second = _alternative("group-b", group_id="different-group", source_profile_id="other-profile")
    registry = ProofAlternativeRegistry(alternatives=(first, second))

    assert registry.group_ids_for("FINANCIAL", "PORTFOLIO_VALUATION_ESTABLISHED") == (
        "different-group",
        GROUP_ID,
    )
    with pytest.raises(ProofAlternativeRegistryError, match="group_id is required"):
        registry.alternatives_for("FINANCIAL", "PORTFOLIO_VALUATION_ESTABLISHED")
    assert registry.alternatives_for(
        "FINANCIAL", "PORTFOLIO_VALUATION_ESTABLISHED", group_id=GROUP_ID
    ) == (first,)
    assert registry.alternatives_for(
        "FINANCIAL", "PORTFOLIO_VALUATION_ESTABLISHED", group_id="different-group"
    ) == (second,)


def test_alternatives_in_one_group_must_share_canonical_requirement_metadata():
    metadata = {
        "claim_family": "FINANCIAL",
        "pillar_refs": ("FINANCIAL",),
        "conditional_required": False,
        "requirement_level": "REQUIRED",
        "requirement_role": "PRIMARY",
    }
    first = _alternative(
        "same-group-primary",
        source_profile_id="source-profile-a",
        metadata=metadata,
    )
    second = _alternative(
        "same-group-supporting",
        source_profile_id="source-profile-b",
        metadata={**metadata, "requirement_role": "SUPPORTING"},
    )

    with pytest.raises(ProofAlternativeRegistryError, match="group-level requirement metadata"):
        ProofAlternativeRegistry(alternatives=(first, second))


def test_worker_rebuild_preserves_mandatory_groups_even_when_one_group_has_no_observation():
    group_metadata = {
        "claim_family": "FINANCIAL",
        "pillar_refs": ("FINANCIAL",),
        "conditional_required": False,
        "requirement_level": "REQUIRED",
        "requirement_role": "PRIMARY",
    }
    observed = _alternative(
        "observed-raw",
        group_id="mandatory-valuation-group-a",
        metadata=group_metadata,
        freshness_policy_ref=None,
        authority_policy_ref=None,
        independence_policy_ref=None,
    )
    absent = _alternative(
        "absent-metric",
        group_id="mandatory-valuation-group-b",
        proof_kind=PROOF_KIND_SOURCE_METRIC,
        source_profile_id="absent-source-profile",
        native_record_types=(),
        required_fields=(),
        accepted_metric_keys=("fund_nav_total",),
        metadata=group_metadata,
        freshness_policy_ref=None,
        authority_policy_ref=None,
        independence_policy_ref=None,
    )
    registry = ProofAlternativeRegistry(alternatives=(observed, absent))
    selected_descriptor = {
        "object_kind": "INSTITUTIONAL_SOURCE_RECORD",
        "native_key": "PORTFOLIO_VALUATION",
        "native_field_names": ("portfolio_id", "valuation_date", "currency", "value"),
        "proof_alternative_group_id": observed.group_id,
        "proof_alternative_id": observed.alternative_id,
        "proof_alternative_contract": observed.to_payload(),
        "proof_alternative_registry_contracts": tuple(
            item.to_payload() for item in registry.alternatives
        ),
        "source_profile_id": observed.source_profile_id,
        "source_evidence_profile_version": observed.source_evidence_profile_version,
        "source_schema_version": observed.source_schema_version,
        "source_adapter_ref": observed.source_adapter_ref,
        "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
        "source_system_id": "source-system-a",
        "source_payload_hash": "a" * 64,
        "proof_integrity_valid": True,
        "proof_authority_valid": True,
    }
    record = SimpleNamespace(
        metadata={
            "source_native_descriptor": selected_descriptor,
            "proof_scope_valid": True,
            "proof_time_coverage_valid": True,
        },
        excluded_reasons=(),
        origin="ACQUISITION",
        source_engine="INSTITUTIONAL_SOURCE_ADAPTER",
    )
    eligibility = SimpleNamespace(records=(record,))
    materializer = object.__new__(ClaimMaterializationService)
    materializer.proof_alternative_registry = None

    reasoning_context = SimpleNamespace(
        independence_context=SimpleNamespace(
            independent_source_anchor_count=1,
            status="VALIDATED",
        ),
        authority_context=SimpleNamespace(authority_bases=()),
    )
    decisions = materializer._evaluate_proof_alternative_evidence(
        claim_type=ClaimType.FINANCIAL,
        eligibility=eligibility,
        evidence_reasoning_context=reasoning_context,
    )

    assert set(decisions) == {observed.group_id, absent.group_id}
    assert decisions[observed.group_id]["eligible"] is True
    assert decisions[observed.group_id]["satisfied_alternative_ids"] == (observed.alternative_id,)
    assert decisions[absent.group_id]["eligible"] is False
    assert decisions[absent.group_id]["satisfied_alternative_ids"] == ()
    assert decisions[absent.group_id]["rejected_alternatives"][absent.alternative_id] == (
        "APPROVED_ALTERNATIVE_EVIDENCE_NOT_OBSERVED",
    )
