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


def _proof_group(
    group_id: str,
    *,
    target: str = "PORTFOLIO_VALUATION_ESTABLISHED",
    claim_type: str = "FINANCIAL",
    eligible: bool = True,
    satisfied_ids=("source-a",),
    conditional: bool = False,
    required: bool | None = None,
    requirement_level: str = "REQUIRED",
    requirement_role: str = "PRIMARY",
    rejected_alternatives=None,
):
    return {
        "group_id": group_id,
        "target_requirement": target,
        "claim_type": claim_type,
        "registry_version": "TTL-PROOF-ALTERNATIVES-V1",
        "required": (not conditional) if required is None else required,
        "conditional_required": conditional,
        "claim_family": "FINANCIAL",
        "pillar_refs": ("FINANCIAL",),
        "requirement_level": requirement_level,
        "requirement_role": requirement_role,
        "satisfied_alternative_ids": satisfied_ids if eligible else (),
        "rejected_alternatives": rejected_alternatives or (
            {} if eligible else {"source-a": ("SOURCE_SCHEMA_VERSION_MISMATCH",)}
        ),
        "eligible": eligible,
    }


def _proof_resolution(
    groups,
    *,
    conditional=False,
    activation=None,
    missing_count=1,
    missing=("PORTFOLIO_VALUATION_ESTABLISHED",),
    freshness_status="CURRENT",
    conflicts=(),
):
    requirement = SimpleNamespace(
        evidence_type="portfolio_valuation_established",
        level="REQUIRED",
        role="PRIMARY",
        conditional_required=conditional,
        lifecycle_enforcement="REQUIRED",
        origin="REGISTRY_DERIVED",
    )
    profile = SimpleNamespace(requirements=(requirement,))
    activations = {}
    if activation is not None:
        activations["PORTFOLIO_VALUATION_ESTABLISHED"] = activation
    decisions = evaluate_requirement_profile(profile, activations=activations)
    evidence = SimpleNamespace(
        proof_alternative_decisions=groups,
        requirement_status={
            "PORTFOLIO_VALUATION_ESTABLISHED": {
                "availability_state": (
                    "MISSING"
                    if "PORTFOLIO_VALUATION_ESTABLISHED" in {
                        canonical for canonical in (
                            str(value).strip().upper().replace("-", "_").replace(" ", "_")
                            for value in missing
                        )
                    }
                    else "SATISFIED"
                ),
                "required_missing": "PORTFOLIO_VALUATION_ESTABLISHED" in {
                    str(value).strip().upper().replace("-", "_").replace(" ", "_")
                    for value in missing
                },
                "freshness_status": freshness_status,
                "conflicts": conflicts,
            }
        },
        freshness_status=freshness_status,
    )
    return ClaimLifecycleGate._resolve_required_proof_alternatives(
        evidence=evidence,
        requirement_profile=profile,
        requirement_decisions=decisions,
        claim_type=ClaimType.FINANCIAL,
        missing_required=missing,
        missing_count=missing_count,
    )


def test_source_native_proof_group_resolves_only_an_explicit_active_required_claim_requirement():
    result = _proof_resolution({"group-a": _proof_group("group-a")})

    assert result["resolved_group_targets"] == {"group-a": "PORTFOLIO_VALUATION_ESTABLISHED"}
    assert result["resolved_count"] == 1
    assert result["effective_missing_count"] == 0
    assert result["remaining_missing"] == ()


def test_source_native_proof_alternatives_fail_closed_when_no_alternative_is_eligible():
    result = _proof_resolution({
        "group-a": _proof_group(
            "group-a",
            eligible=False,
            rejected_alternatives={
                "source-a": ("SOURCE_SCHEMA_VERSION_MISMATCH",),
                "source-b": ("SOURCE_PROFILE_MISMATCH",),
            },
        )
    })

    assert result["resolved_count"] == 0
    assert result["effective_missing_count"] == 1
    assert result["remaining_missing"] == ("PORTFOLIO_VALUATION_ESTABLISHED",)
    assert any("SOURCE_SCHEMA_VERSION_MISMATCH" in item for item in result["rejected_candidates"])


def test_distinct_mandatory_proof_groups_remain_and_composed_for_same_semantic_target():
    both_satisfied = _proof_resolution(
        {
            "group-a": _proof_group("group-a"),
            "group-b": _proof_group("group-b", satisfied_ids=("source-c",)),
        },
        missing_count=2,
    )
    one_unsatisfied = _proof_resolution(
        {
            "group-a": _proof_group("group-a"),
            "group-b": _proof_group("group-b", eligible=False),
        },
        missing_count=2,
    )

    assert both_satisfied["resolved_count"] == 2
    assert both_satisfied["effective_missing_count"] == 0
    assert one_unsatisfied["resolved_count"] == 0
    assert one_unsatisfied["effective_missing_count"] == 2
    assert one_unsatisfied["remaining_missing"] == ("PORTFOLIO_VALUATION_ESTABLISHED",)


def test_conditional_proof_group_is_dormant_until_canonical_policy_activates_it():
    unresolved = _proof_resolution(
        {"group-conditional": _proof_group("group-conditional", conditional=True)},
        conditional=True,
        activation=None,
    )
    inactive = _proof_resolution(
        {"group-conditional": _proof_group("group-conditional", conditional=True)},
        conditional=True,
        activation=False,
    )
    active = _proof_resolution(
        {"group-conditional": _proof_group("group-conditional", conditional=True)},
        conditional=True,
        activation=True,
    )

    assert unresolved["resolved_count"] == 0
    assert inactive["resolved_count"] == 0
    assert active["resolved_count"] == 1
    assert active["effective_missing_count"] == 0


def test_source_native_proof_group_cannot_promote_acquisition_class_into_claim_lifecycle_requirement():
    requirement = SimpleNamespace(
        evidence_type="portfolio_valuation_established",
        level="REQUIRED",
        role="PRIMARY",
        conditional_required=False,
        lifecycle_enforcement="AUTO",
        origin="ACQUISITION",
    )
    profile = SimpleNamespace(requirements=(requirement,))
    decisions = evaluate_requirement_profile(profile, activations={})
    evidence = SimpleNamespace(
        proof_alternative_decisions={"group-a": _proof_group("group-a")},
        requirement_status={
            "PORTFOLIO_VALUATION_ESTABLISHED": {
                "availability_state": "MISSING",
                "required_missing": True,
            }
        },
    )

    result = ClaimLifecycleGate._resolve_required_proof_alternatives(
        evidence=evidence,
        requirement_profile=profile,
        requirement_decisions=decisions,
        claim_type=ClaimType.FINANCIAL,
        missing_required=("PORTFOLIO_VALUATION_ESTABLISHED",),
        missing_count=1,
    )

    assert result["resolved_count"] == 0
    assert result["effective_missing_count"] == 1


@pytest.mark.parametrize(
    ("group_overrides", "freshness", "conflicts"),
    [
        ({"claim_type": "IDENTITY"}, "CURRENT", ()),
        ({"requirement_role": "SUPPORTING"}, "CURRENT", ()),
        ({"requirement_level": "SUPPORTING"}, "CURRENT", ()),
        ({}, "STALE", ()),
        ({}, "EXPIRED", ()),
        ({}, "CURRENT", ("UNRESOLVED_CONFLICT",)),
    ],
)
def test_malformed_mismatched_or_expired_proof_groups_never_receive_lifecycle_credit(
    group_overrides, freshness, conflicts
):
    group = _proof_group("group-a", **group_overrides)
    result = _proof_resolution(
        {"group-a": group},
        freshness_status=freshness,
        conflicts=conflicts,
    )

    assert result["resolved_count"] == 0
    assert result["effective_missing_count"] == 1


def test_proof_group_cannot_resolve_a_requirement_that_is_not_explicitly_missing():
    result = _proof_resolution(
        {"group-a": _proof_group("group-a")},
        missing=(),
        missing_count=0,
    )

    assert result["resolved_count"] == 0
    assert result["effective_missing_count"] == 0
    assert any("not explicitly missing" in item for item in result["rejected_candidates"])


def test_malformed_active_sibling_group_cannot_be_ignored_beside_a_satisfied_group():
    result = _proof_resolution(
        {
            "group-a-valid": _proof_group("group-a-valid"),
            "group-b-wrong-role": _proof_group(
                "group-b-wrong-role",
                requirement_role="SUPPORTING",
            ),
        },
        missing_count=1,
    )

    assert result["resolved_count"] == 0
    assert result["effective_missing_count"] == 1
    assert any("does not uniquely match" in item for item in result["rejected_candidates"])


def test_one_proof_group_cannot_ambiguously_bind_multiple_active_canonical_requirements():
    requirement = SimpleNamespace(
        evidence_type="portfolio_valuation_established",
        level="REQUIRED",
        role="PRIMARY",
        conditional_required=False,
        lifecycle_enforcement="REQUIRED",
        origin="REGISTRY_DERIVED",
    )
    profile = SimpleNamespace(requirements=(requirement, requirement))
    decisions = evaluate_requirement_profile(profile, activations={})
    evidence = SimpleNamespace(
        proof_alternative_decisions={"group-a": _proof_group("group-a")},
        requirement_status={
            "PORTFOLIO_VALUATION_ESTABLISHED": {
                "availability_state": "MISSING",
                "required_missing": True,
            }
        },
    )

    result = ClaimLifecycleGate._resolve_required_proof_alternatives(
        evidence=evidence,
        requirement_profile=profile,
        requirement_decisions=decisions,
        claim_type=ClaimType.FINANCIAL,
        missing_required=("PORTFOLIO_VALUATION_ESTABLISHED",),
        missing_count=1,
    )

    assert result["resolved_count"] == 0
    assert result["effective_missing_count"] == 1
    assert any("matches multiple active canonical obligations" in item for item in result["rejected_candidates"])


def test_verify_missing_labels_only_include_active_canonical_required_requirements():
    requirements = (
        SimpleNamespace(
            evidence_type="account",
            level="REQUIRED",
            role="PRIMARY",
            conditional_required=False,
            lifecycle_enforcement="REQUIRED",
            origin="REGISTRY_DERIVED",
        ),
        SimpleNamespace(
            evidence_type="authentication",
            level="REQUIRED",
            role="PRIMARY",
            conditional_required=False,
            lifecycle_enforcement="REQUIRED",
            origin="REGISTRY_DERIVED",
        ),
        SimpleNamespace(
            evidence_type="account_identity",
            level="SUPPORTING",
            role="SUPPORTING",
            conditional_required=False,
            lifecycle_enforcement="NON_BLOCKING",
            origin="ACQUISITION",
        ),
        SimpleNamespace(
            evidence_type="activity",
            level="OPTIONAL",
            role="CORROBORATING",
            conditional_required=False,
            lifecycle_enforcement="NON_BLOCKING",
            origin="ACQUISITION",
        ),
        SimpleNamespace(
            evidence_type="broker",
            level="SUPPORTING",
            role="SUPPORTING",
            conditional_required=False,
            lifecycle_enforcement="NON_BLOCKING",
            origin="ACQUISITION",
        ),
        SimpleNamespace(
            evidence_type="custody_holding",
            level="SUPPORTING",
            role="CORROBORATING",
            conditional_required=False,
            lifecycle_enforcement="NON_BLOCKING",
            origin="ACQUISITION",
        ),
        SimpleNamespace(
            evidence_type="legal_entity",
            level="SUPPORTING",
            role="SUPPORTING",
            conditional_required=False,
            lifecycle_enforcement="NON_BLOCKING",
            origin="ACQUISITION",
        ),
        SimpleNamespace(
            evidence_type="ownership_record",
            level="SUPPORTING",
            role="SUPPORTING",
            conditional_required=False,
            lifecycle_enforcement="NON_BLOCKING",
            origin="ACQUISITION",
        ),
        SimpleNamespace(
            evidence_type="source_metric",
            level="SUPPORTING",
            role="SUPPORTING",
            conditional_required=False,
            lifecycle_enforcement="NON_BLOCKING",
            origin="ACQUISITION",
        ),
    )
    profile = SimpleNamespace(requirements=requirements)
    decisions = evaluate_requirement_profile(profile, activations={})
    unavailable = {
        evidence_type: {
            "availability_state": "UNAVAILABLE",
            "required_missing": False,
        }
        for evidence_type in (
            "ACCOUNT_IDENTITY",
            "ACTIVITY",
            "BROKER",
            "CUSTODY_HOLDING",
            "LEGAL_ENTITY",
            "OWNERSHIP_RECORD",
            "SOURCE_METRIC",
        )
    }
    unavailable.update(
        {
            "ACCOUNT": {
                "availability_state": "OBSERVED",
                "required_missing": False,
            },
            "AUTHENTICATION": {
                "availability_state": "UNAVAILABLE",
                "required_missing": True,
            },
        }
    )
    evidence = SimpleNamespace(
        proof_alternative_decisions={},
        requirement_status=unavailable,
    )

    result = ClaimLifecycleGate._resolve_required_proof_alternatives(
        evidence=evidence,
        requirement_profile=profile,
        requirement_decisions=decisions,
        claim_type=ClaimType.IDENTITY,
        missing_required=(
            "AUTHENTICATION",
            "ACCOUNT_IDENTITY",
            "ACTIVITY",
            "BROKER",
            "CUSTODY_HOLDING",
            "LEGAL_ENTITY",
            "OWNERSHIP_RECORD",
            "SOURCE_METRIC",
        ),
        missing_count=8,
    )

    assert result["reported_missing"] == ("AUTHENTICATION",)
    assert result["remaining_missing"] == ("AUTHENTICATION",)
    assert result["effective_missing_count"] == 1
    assert result["unidentified_missing_count"] == 0


def test_verify_does_not_promote_an_auto_acquisition_requirement_from_unavailable_status():
    requirement = SimpleNamespace(
        evidence_type="authentication",
        level="REQUIRED",
        role="PRIMARY",
        conditional_required=False,
        lifecycle_enforcement="AUTO",
        origin="ACQUISITION",
    )
    profile = SimpleNamespace(requirements=(requirement,))
    decisions = evaluate_requirement_profile(profile, activations={})
    evidence = SimpleNamespace(
        proof_alternative_decisions={},
        requirement_status={
            "AUTHENTICATION": {
                "availability_state": "UNAVAILABLE",
                "required_missing": True,
            }
        },
    )

    result = ClaimLifecycleGate._resolve_required_proof_alternatives(
        evidence=evidence,
        requirement_profile=profile,
        requirement_decisions=decisions,
        claim_type=ClaimType.IDENTITY,
        missing_required=("AUTHENTICATION",),
        missing_count=1,
    )

    assert result["reported_missing"] == ()
    assert result["remaining_missing"] == ()
    assert result["effective_missing_count"] == 0
    assert result["unidentified_missing_count"] == 0

