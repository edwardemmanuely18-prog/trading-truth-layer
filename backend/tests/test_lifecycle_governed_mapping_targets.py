from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from app.services.claim_operations_v2.claim_lifecycle_gate import ClaimLifecycleGate
from app.services.claim_operations_v2.evidence_eligibility import ClaimEvidenceEligibilityResolver
from app.services.claim_operations_v2.models import ClaimScope, ClaimType
from app.services.claim_operations_v2.requirement_policy import evaluate_requirement_profile
from app.services.claim_operations_v2.source_metric_intelligence import (
    REQUIREMENT_METRIC_ALTERNATIVE_POLICY_VERSION,
    build_requirement_metric_alternatives,
    build_source_metric_inventory,
)
from app.services.source_native_contract_v2.contract import MappingRule, describe_source_metric, resolve_mapping


CLAIM_SCOPE = ClaimScope(period_start="2026-10-01", period_end="2026-10-31")


def _rule(*, targets=("AUTHENTICATION",), role="REQUIREMENT_ALTERNATIVE"):
    return MappingRule(
        source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
        source_schema_version="firm-schema-v7",
        native_object_kind="SOURCE_METRIC",
        native_key="firm_authn_acceptance_rate_v7",
        target_semantic_type="SOURCE_METRIC",
        mapping_version="firm-map-v7",
        approved=True,
        source_system_id="firm-identity-platform",
        quantity_dimension="PERCENT",
        metric_definition_id="firm-authn-acceptance-def-v3",
        period_semantics="INTERVAL",
        claim_types=("INFRASTRUCTURE",),
        evidence_role=role,
        approved_requirement_targets=targets,
    )


def _metric():
    return {
        "evidence_type": "SOURCE_METRIC",
        "origin": "ACQUISITION",
        "evidence_id": "registry-evidence-1",
        "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
        "source_schema_version": "firm-schema-v7",
        "source_metric_key": "firm_authn_acceptance_rate_v7",
        "source_system_id": "firm-identity-platform",
        "source_metric_definition_id": "firm-authn-acceptance-def-v3",
        "source_metric_value": 0.997,
        "source_metric_unit": "PERCENT",
        "source_metric_quantity_dimension": "PERCENT",
        "source_metric_period_semantics": "INTERVAL",
        "source_metric_period_start": "2026-10-01",
        "source_metric_period_end": "2026-10-31",
        "source_metric_reported_at": "2026-10-31T18:00:00+03:00",
        "source_metric_freshness_status": "CURRENT",
        "source_metric_scope_eligible": True,
        "institutional_source_scope": {"entity_id": "fund-1"},
    }


def _inventory_for(rule):
    metric = _metric()
    descriptor = describe_source_metric(metric, mapping_rules=(rule,))
    assert descriptor["mapping_status"] == "APPROVED"
    record = SimpleNamespace(
        evidence_id="registry-evidence-1",
        eligible=False,
        matched_requirements=(),
        excluded_reasons=(),
        evidence_type="SOURCE_METRIC",
        metadata={
            "source_metric_scope_eligible": True,
            "source_native_metric_descriptor": descriptor,
        },
    )
    eligibility = SimpleNamespace(records=(record,), metadata={"generated_at": "2026-10-31T18:01:00+03:00"})
    return build_source_metric_inventory(eligibility, claim_type="INFRASTRUCTURE")


def _profile(*, mode="GOVERNED_MAPPING", metric_keys=("authentication_success_rate",)):
    requirement = SimpleNamespace(
        evidence_type="authentication",
        level="REQUIRED",
        role="PRIMARY",
        origin="ACQUISITION",
        conditional_required=False,
        source_metric_keys=metric_keys,
        source_metric_alternatives_mode=mode,
        source_adapter_families=("INSTITUTIONAL_SOURCE_ADAPTER",),
        freshness_required=False,
        authority="NOT_REQUIRED",
        reconciliation_required=False,
        min_independent_sources=0,
    )
    return SimpleNamespace(claim_type="INFRASTRUCTURE", requirements=(requirement,)), requirement


def _produce_and_gate(rule, *, mode="GOVERNED_MAPPING", metric_keys=("authentication_success_rate",)):
    profile, requirement = _profile(mode=mode, metric_keys=metric_keys)
    initial_status = {
        "AUTHENTICATION": {
            "active_required": True,
            "required_missing": True,
            "availability_state": "NO_ELIGIBLE_EVIDENCE",
        }
    }
    produced = build_requirement_metric_alternatives(
        claim_type="INFRASTRUCTURE",
        requirement_profile=profile,
        requirement_status=initial_status,
        source_metric_inventory=_inventory_for(rule),
        claim_scope=CLAIM_SCOPE,
        missing_required=("AUTHENTICATION",),
    )
    evidence = SimpleNamespace(requirement_status=produced["requirement_status"])
    decisions = evaluate_requirement_profile(profile, activations=evidence.requirement_status)
    gate = ClaimLifecycleGate._resolve_required_metric_alternatives(
        evidence=evidence,
        requirement_profile=profile,
        requirement_decisions=decisions,
        claim_type=ClaimType.INFRASTRUCTURE,
        missing_required=("AUTHENTICATION",),
        missing_count=1,
    )
    return produced, gate


def test_mapping_target_binding_is_normalized_and_fingerprinted():
    rule = _rule(targets=("authentication", " AUTHENTICATION "))
    assert rule.approved_requirement_targets == ("AUTHENTICATION",)
    changed_target = _rule(targets=("CONNECTION",))
    assert changed_target.fingerprint() != rule.fingerprint()


def test_inventory_preserves_target_binding_and_evidence_role():
    inventory = _inventory_for(_rule())
    item = inventory["items"][0]
    assert item["approved_requirement_targets"] == ["AUTHENTICATION"]
    assert item["evidence_role"] == "REQUIREMENT_ALTERNATIVE"
    assert item["eligible_for_claim"] is True


def test_arbitrary_provider_metric_name_can_resolve_target_via_exact_approved_mapping():
    produced, gate = _produce_and_gate(_rule())
    row = produced["requirement_status"]["AUTHENTICATION"]
    assert row["approved_alternative_evidence"]
    candidate = row["approved_alternative_evidence"][0]
    assert candidate["source_metric_key"] == "firm_authn_acceptance_rate_v7"
    assert candidate["authorization_basis"] == "APPROVED_SOURCE_NATIVE_REQUIREMENT_TARGET"
    assert candidate["resolution_policy_version"] == REQUIREMENT_METRIC_ALTERNATIVE_POLICY_VERSION
    assert gate["resolved_requirements"] == {"AUTHENTICATION": "firm_authn_acceptance_rate_v7"}
    assert gate["effective_missing_count"] == 0


def test_metric_without_exact_target_binding_cannot_resolve_even_if_present_and_mapped():
    produced, gate = _produce_and_gate(_rule(targets=()))
    assert produced["requirement_status"]["AUTHENTICATION"]["approved_alternative_evidence"] == []
    assert gate["resolved_count"] == 0
    assert gate["effective_missing_count"] == 1


def test_mapping_target_route_does_not_override_profile_opt_out_or_strict_allowlist():
    produced_disabled, gate_disabled = _produce_and_gate(_rule(), mode="DISABLED", metric_keys=())
    assert produced_disabled["requirement_status"]["AUTHENTICATION"]["approved_alternative_evidence"] == []
    assert gate_disabled["resolved_count"] == 0

    produced_strict, gate_strict = _produce_and_gate(
        _rule(), mode="STRICT_EXPLICIT", metric_keys=("some_other_approved_metric",)
    )
    assert produced_strict["requirement_status"]["AUTHENTICATION"]["approved_alternative_evidence"] == []
    assert gate_strict["resolved_count"] == 0

    produced_strict_allowed, gate_strict_allowed = _produce_and_gate(
        _rule(), mode="STRICT_EXPLICIT", metric_keys=("firm_authn_acceptance_rate_v7",)
    )
    assert produced_strict_allowed["requirement_status"]["AUTHENTICATION"]["approved_alternative_evidence"]
    assert gate_strict_allowed["resolved_requirements"] == {"AUTHENTICATION": "firm_authn_acceptance_rate_v7"}


def test_target_mapping_must_have_eligible_role():
    with pytest.raises(ValueError, match="evidence_role"):
        _rule(targets=("AUTHENTICATION",), role="SUPPORTING")


def test_requirement_match_accepts_alternative_role_only_for_an_exact_target_binding():
    requirement = _profile()[1]
    metric = _metric()
    resolver = ClaimEvidenceEligibilityResolver(
        evidence_matrix={ClaimType.INFRASTRUCTURE: (requirement,)},
        source_native_mapping_rules=(_rule(role="REQUIREMENT_ALTERNATIVE"),),
    )
    matched = resolver._match_requirements(
        metric, (requirement,), claim_type=ClaimType.INFRASTRUCTURE,
        claim_scope=CLAIM_SCOPE,
        source_native_mapping_rules=(_rule(role="REQUIREMENT_ALTERNATIVE"),),
    )
    assert matched == (requirement,)

    unbound = _rule(targets=(), role="REQUIREMENT_ALTERNATIVE")
    unmatched = resolver._match_requirements(
        metric, (requirement,), claim_type=ClaimType.INFRASTRUCTURE,
        claim_scope=CLAIM_SCOPE, source_native_mapping_rules=(unbound,),
    )
    assert unmatched == ()


def test_evidence_eligibility_honors_the_same_target_binding_policy_as_the_lifecycle_gate():
    rule = _rule()
    metric = _metric()
    mapping = resolve_mapping(metric, (rule,), object_kind="SOURCE_METRIC")
    requirement = SimpleNamespace(
        evidence_type="authentication",
        source_adapter_families=("INSTITUTIONAL_SOURCE_ADAPTER",),
        source_metric_keys=("authentication_success_rate",),
        source_metric_alternatives_mode="GOVERNED_MAPPING",
        freshness_required=False,
        authority="NOT_REQUIRED",
        reconciliation_required=False,
        min_independent_sources=0,
    )
    resolver = ClaimEvidenceEligibilityResolver.__new__(ClaimEvidenceEligibilityResolver)
    matched, reason = resolver._catalogued_source_metric_alternative_matches(
        metric,
        requirement,
        claim_type=ClaimType.INFRASTRUCTURE,
        claim_scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
        source_native_mapping=mapping,
        source_native_mapping_rules=(rule,),
    )
    assert matched is True
    assert reason == "APPROVED_MAPPING_EXPLICITLY_BINDS_METRIC_TO_REQUIRED_TARGET"

    strict_requirement = SimpleNamespace(
        **{**requirement.__dict__, "source_metric_alternatives_mode": "STRICT_EXPLICIT", "source_metric_keys": ("firm_authn_acceptance_rate_v7",)}
    )
    strict_matched, _ = resolver._catalogued_source_metric_alternative_matches(
        metric, strict_requirement, claim_type=ClaimType.INFRASTRUCTURE,
        claim_scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
        source_native_mapping=mapping, source_native_mapping_rules=(rule,),
    )
    assert strict_matched is True

    disabled_requirement = SimpleNamespace(
        **{**requirement.__dict__, "source_metric_alternatives_mode": "DISABLED"}
    )
    blocked, blocked_reason = resolver._catalogued_source_metric_alternative_matches(
        metric,
        disabled_requirement,
        claim_type=ClaimType.INFRASTRUCTURE,
        claim_scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
        source_native_mapping=mapping,
        source_native_mapping_rules=(rule,),
    )
    assert blocked is False
    assert "EXPLICITLY_DISABLED" in blocked_reason


def test_native_key_fallback_keeps_explicit_unmapped_target_diagnostic():
    profile, requirement = _profile(mode="GOVERNED_MAPPING", metric_keys=())
    requirement.evidence_type = "GATEWAY"
    inventory = {
        "items": [{
            "canonical_metric_key": "uptime_ratio",
            "canonical_metric_key_basis": "NATIVE_KEY_FALLBACK_REQUIRES_EXPLICIT_TARGET_ALLOWLIST",
            "mapping_status": "APPROVED",
            "mapping_version": "firm-map-v7",
            "mapping_fingerprint": "sha256:test-fingerprint",
            "mapping_current": True,
            "approved_claim_types": ["INFRASTRUCTURE"],
            "approved_requirement_targets": [],
            "evidence_role": "REQUIREMENT_ALTERNATIVE",
        }]
    }
    output = build_requirement_metric_alternatives(
        claim_type="INFRASTRUCTURE",
        requirement_profile=profile,
        requirement_status={"GATEWAY": {"active_required": True, "required_missing": True}},
        source_metric_inventory=inventory,
        claim_scope=CLAIM_SCOPE,
        missing_required=("GATEWAY",),
    )
    row = output["requirement_status"]["GATEWAY"]
    assert row["approved_alternative_evidence"] == []
    assert any(
        "uptime_ratio:NO_EXPLICIT_SERVER_CANONICAL_METRIC_MAPPING_FOR_TARGET:GATEWAY" in reason
        for reason in row["source_metric_alternative_resolution"]["rejected_candidates"]
    )
