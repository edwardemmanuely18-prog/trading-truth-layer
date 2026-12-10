from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services.claim_operations_v2.claim_lifecycle_gate import ClaimLifecycleGate
from app.services.claim_operations_v2.models import ClaimType
from app.services.claim_operations_v2.requirement_policy import evaluate_requirement_profile
from app.services.claim_operations_v2.source_metric_intelligence import REQUIREMENT_METRIC_ALTERNATIVE_POLICY_VERSION, source_metric_keys_for_claim
from app.services.claim_operations_v2.requirement_metric_alternative_policy import get_requirement_metric_alternative_rule


def _required(evidence_type: str = "authentication", *, metric_keys=(), **overrides):
    values = {
        "evidence_type": evidence_type,
        "level": "REQUIRED",
        "conditional_required": False,
        "source_metric_keys": tuple(metric_keys),
        "freshness_required": True,
        "min_independent_sources": 0,
        "authority": "NOT_REQUIRED",
        "reconciliation_required": False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _candidate(**overrides):
    rule = get_requirement_metric_alternative_rule(
        "INFRASTRUCTURE", "AUTHENTICATION",
        claim_metric_keys=source_metric_keys_for_claim("INFRASTRUCTURE"),
    )
    assert rule is not None
    values = {
        "resolution_policy_version": REQUIREMENT_METRIC_ALTERNATIVE_POLICY_VERSION,
        "alternative_type": "SOURCE_METRIC",
        "claim_type": "INFRASTRUCTURE",
        "target_requirement": "AUTHENTICATION",
        "target_semantic_type": "SOURCE_METRIC",
        "catalog_version": rule["catalog_version"],
        "catalog_rule_id": rule["rule_id"],
        "catalog_rule_fingerprint": rule["catalog_fingerprint"],
        "catalog_target_requirement": rule["target_requirement"],
        "catalog_semantic_relation": rule["semantic_relation"],
        "source_metric_key": "authentication_success_rate",
        "native_key": "provider_auth_ok_pct",
        "mapping_status": "APPROVED",
        "mapping_version": "INFRA-METRIC-MAP-V3",
        "mapping_fingerprint": "sha256:approved-map-fingerprint",
        "mapping_current": True,
        "evidence_id": "registry-metric-123",
        "source_system_id": "provider-alpha",
        "source_schema_version": "provider-schema-v2",
        "metric_definition_id": "auth-success-ratio",
        "quantity_dimension": "PERCENT",
        "source_reported_value": 99.7,
        "scope_eligible": True,
        "period_covered": True,
        "freshness_status": "CURRENT",
    }
    values.update(overrides)
    return values


def _resolve(
    requirement,
    candidate,
    *,
    claim_type=ClaimType.INFRASTRUCTURE,
    target_state="MISSING",
    target_status_extra=None,
):
    profile = SimpleNamespace(requirements=(requirement,))
    target_status = {
        "availability_state": target_state,
        "required_missing": target_state != "SATISFIED",
        "approved_alternative_evidence": [candidate] if candidate else [],
    }
    target_status.update(target_status_extra or {})
    evidence = SimpleNamespace(requirement_status={
        requirement.evidence_type.upper(): target_status,
    })
    decisions = evaluate_requirement_profile(profile, activations=evidence.requirement_status)
    return ClaimLifecycleGate._resolve_required_metric_alternatives(
        evidence=evidence,
        requirement_profile=profile,
        requirement_decisions=decisions,
        claim_type=claim_type,
        missing_required=(requirement.evidence_type.upper(),),
        missing_count=1,
    )


def test_approved_claim_specific_metric_can_resolve_its_explicitly_allowlisted_requirement():
    requirement = _required(metric_keys=("authentication_success_rate",))
    result = _resolve(requirement, _candidate())

    assert result["resolved_requirements"] == {"AUTHENTICATION": "authentication_success_rate"}
    assert result["resolved_count"] == 1
    assert result["effective_missing_count"] == 0
    assert result["remaining_missing"] == ()


def test_metric_name_or_presence_alone_cannot_resolve_required_evidence():
    requirement = _required(metric_keys=("authentication_success_rate",))
    candidate = _candidate(mapping_status="UNMAPPED")
    result = _resolve(requirement, candidate)

    assert result["resolved_count"] == 0
    assert result["effective_missing_count"] == 1
    assert any("mapping is not approved" in item for item in result["rejected_candidates"])


def test_supporting_metric_allowlist_does_not_create_uncatalogued_cross_class_substitution():
    required_account = _required(evidence_type="account", metric_keys=())
    # A separate SOURCE_METRIC support entry is not permission to replace ACCOUNT.
    source_metric_support = _required(
        evidence_type="source_metric",
        level="SUPPORTING",
        metric_keys=("account_count",),
        freshness_required=False,
    )
    profile = SimpleNamespace(requirements=(required_account, source_metric_support))
    candidate = _candidate(
        claim_type="IDENTITY",
        target_requirement="ACCOUNT",
        source_metric_key="account_count",
    )
    evidence = SimpleNamespace(requirement_status={
        "ACCOUNT": {
            "availability_state": "MISSING",
            "required_missing": True,
            "approved_alternative_evidence": [candidate],
        }
    })
    decisions = evaluate_requirement_profile(profile, activations=evidence.requirement_status)
    result = ClaimLifecycleGate._resolve_required_metric_alternatives(
        evidence=evidence,
        requirement_profile=profile,
        requirement_decisions=decisions,
        claim_type=ClaimType.IDENTITY,
        missing_required=("ACCOUNT",),
        missing_count=1,
    )

    assert result["resolved_count"] == 0
    assert result["effective_missing_count"] == 1
    assert any("no effective metric-alternative permission" in item for item in result["rejected_candidates"])


@pytest.mark.parametrize(
    ("overrides", "expected_reason"),
    [
        ({"mapping_current": False}, "not confirmed current"),
        ({"mapping_fingerprint": ""}, "fingerprint is missing"),
        ({"scope_eligible": False}, "scope eligibility"),
        ({"period_covered": False}, "period coverage"),
        ({"source_system_id": ""}, "source system identity"),
        ({"source_reported_value": None}, "metric value is missing"),
        ({"freshness_status": "STALE"}, "freshness/period state is STALE"),
        ({"target_semantic_type": "CONNECTION"}, "semantic type is not SOURCE_METRIC"),
    ],
)
def test_ineligible_or_untraceable_metric_candidate_fails_closed(overrides, expected_reason):
    result = _resolve(
        _required(metric_keys=("authentication_success_rate",)),
        _candidate(**overrides),
    )

    assert result["resolved_count"] == 0
    assert result["effective_missing_count"] == 1
    assert any(expected_reason in item for item in result["rejected_candidates"])


def test_metric_mapping_cannot_be_reused_across_claim_types():
    result = _resolve(
        _required(metric_keys=("authentication_success_rate",)),
        _candidate(),
        claim_type=ClaimType.FINANCIAL,
    )

    assert result["resolved_count"] == 0
    assert any("no effective metric-alternative permission" in item for item in result["rejected_candidates"])


def test_metric_alternative_is_not_applied_when_canonical_requirement_is_not_missing():
    result = _resolve(
        _required(metric_keys=("authentication_success_rate",)),
        _candidate(),
        target_state="SATISFIED",
    )

    assert result["resolved_count"] == 0
    assert any("not explicitly missing" in item for item in result["rejected_candidates"])


def test_metric_key_must_be_explicitly_allowlisted_on_target_requirement():
    result = _resolve(
        _required(metric_keys=("some_other_metric",)),
        _candidate(),
    )

    assert result["resolved_count"] == 0
    assert result["effective_missing_count"] == 1


def test_requirement_level_authority_is_not_bypassed_by_metric_alternative():
    result = _resolve(
        _required(metric_keys=("authentication_success_rate",), authority="REQUIRED"),
        _candidate(),
    )

    assert result["resolved_count"] == 0
    assert any("source-authority basis is not established" in item for item in result["rejected_candidates"])


def test_requirement_level_authority_can_pass_only_with_an_explicit_qualified_basis():
    result = _resolve(
        _required(metric_keys=("authentication_success_rate",), authority="REQUIRED"),
        _candidate(
            source_authority_status="ESTABLISHED",
            source_authority_basis_id="authority-basis-identity-7",
        ),
    )

    assert result["resolved_count"] == 1


def test_metric_alternative_must_preserve_minimum_independent_source_requirement():
    requirement = _required(
        metric_keys=("authentication_success_rate",),
        min_independent_sources=2,
    )
    result = _resolve(
        requirement,
        _candidate(),
        target_status_extra={"independent_source_count": 1},
    )

    assert result["resolved_count"] == 0
    assert any("needs 2" in item for item in result["rejected_candidates"])

    accepted = _resolve(
        requirement,
        _candidate(),
        target_status_extra={"independent_source_count": 2},
    )
    assert accepted["resolved_count"] == 1


def test_legacy_empty_requirement_allowlist_inherits_only_the_exact_catalog_rule():
    result = _resolve(_required(metric_keys=()), _candidate())
    assert result["resolved_requirements"] == {"AUTHENTICATION": "authentication_success_rate"}
    assert result["resolved_count"] == 1


def test_explicit_requirement_opt_out_prevents_catalog_default():
    result = _resolve(
        _required(metric_keys=(), source_metric_alternatives_mode="DISABLED"),
        _candidate(),
    )
    assert result["resolved_count"] == 0
    assert result["effective_missing_count"] == 1
    assert any("EXPLICITLY_DISABLED" in item for item in result["rejected_candidates"])
