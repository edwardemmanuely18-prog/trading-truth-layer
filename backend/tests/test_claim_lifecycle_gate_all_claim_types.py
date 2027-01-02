from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services.claim_operations_v2.claim_lifecycle_gate import ClaimLifecycleGate
from app.services.claim_operations_v2.evidence_taxonomy import canonical_evidence_type
from app.services.claim_operations_v2.models import CLAIM_EVIDENCE_MATRIX, ClaimType
from app.services.claim_operations_v2.requirement_policy import evaluate_requirement_profile
from app.services.claim_operations_v2.proof_alternative_registry import (
    DEFAULT_PROOF_ALTERNATIVE_REGISTRY_VERSION,
    PROOF_KIND_RAW_AND_SOURCE_METRIC,
    PROOF_KIND_RAW_RECORD,
    PROOF_KIND_SOURCE_METRIC,
    ProofAlternative,
    ProofAlternativeRegistry,
)


def _unavailable_status(requirements, *, observed=()):
    observed_types = {canonical_evidence_type(value) for value in observed}
    status = {}
    missing = []
    for requirement in requirements:
        evidence_type = str(getattr(requirement, "evidence_type", "") or "")
        key = canonical_evidence_type(evidence_type)
        is_observed = key in observed_types
        status[key] = {
            "availability_state": "OBSERVED" if is_observed else "UNAVAILABLE",
            "required_missing": not is_observed,
        }
        if not is_observed:
            # Deliberately include SUPPORTING, OPTIONAL and unresolved conditional
            # rows, as the raw eligibility counter can contain those diagnostics.
            missing.append(evidence_type)
    return status, tuple(missing)


@pytest.mark.parametrize("claim_type", tuple(ClaimType), ids=lambda item: item.value)
def test_only_active_canonical_required_requirements_block_each_claim_type(claim_type):
    requirements = tuple(CLAIM_EVIDENCE_MATRIX[claim_type])
    profile = SimpleNamespace(claim_type=claim_type, requirements=requirements)
    decisions = evaluate_requirement_profile(profile, activations={})
    status, raw_missing = _unavailable_status(requirements)
    evidence = SimpleNamespace(
        proof_alternative_decisions={},
        requirement_status=status,
    )

    result = ClaimLifecycleGate._resolve_required_proof_alternatives(
        evidence=evidence,
        requirement_profile=profile,
        requirement_decisions=decisions,
        claim_type=claim_type,
        missing_required=raw_missing,
        # Simulate the inflated raw eligibility count: every absent class was
        # counted, including supporting/optional/unresolved conditional classes.
        missing_count=len(raw_missing),
    )

    expected = {
        canonical_evidence_type(decision.canonical_evidence_type)
        for decision in decisions
        if decision.required is True
        and decision.state in {"REQUIRED", "CONDITION_ACTIVATED"}
    }
    assert set(result["reported_missing"]) == expected
    assert set(result["remaining_missing"]) == expected
    assert result["effective_missing_count"] == len(expected)
    assert result["unidentified_missing_count"] == 0


def test_identity_observed_account_does_not_clear_missing_authentication():
    claim_type = ClaimType.IDENTITY
    requirements = tuple(CLAIM_EVIDENCE_MATRIX[claim_type])
    profile = SimpleNamespace(claim_type=claim_type, requirements=requirements)
    decisions = evaluate_requirement_profile(profile, activations={})
    status, raw_missing = _unavailable_status(requirements, observed=("ACCOUNT",))
    evidence = SimpleNamespace(
        proof_alternative_decisions={},
        requirement_status=status,
    )

    result = ClaimLifecycleGate._resolve_required_proof_alternatives(
        evidence=evidence,
        requirement_profile=profile,
        requirement_decisions=decisions,
        claim_type=claim_type,
        missing_required=raw_missing,
        missing_count=len(raw_missing),
    )

    assert result["reported_missing"] == ("AUTHENTICATION",)
    assert result["remaining_missing"] == ("AUTHENTICATION",)
    assert result["effective_missing_count"] == 1


def test_governance_account_is_supporting_context_not_a_standalone_lifecycle_blocker():
    claim_type = ClaimType.GOVERNANCE
    requirements = tuple(CLAIM_EVIDENCE_MATRIX[claim_type])
    profile = SimpleNamespace(claim_type=claim_type, requirements=requirements)
    decisions = evaluate_requirement_profile(profile, activations={})
    status, raw_missing = _unavailable_status(requirements)
    evidence = SimpleNamespace(
        proof_alternative_decisions={},
        requirement_status=status,
    )

    result = ClaimLifecycleGate._resolve_required_proof_alternatives(
        evidence=evidence,
        requirement_profile=profile,
        requirement_decisions=decisions,
        claim_type=claim_type,
        missing_required=raw_missing,
        missing_count=len(raw_missing),
    )

    assert "ACCOUNT" not in result["reported_missing"]
    assert "ACCOUNT" not in result["remaining_missing"]
    # The source-originated audit_event condition is unresolved until there is
    # explicit activation; missing account context must not activate it by itself.
    assert "AUDIT_EVENT" not in result["reported_missing"]
    assert result["effective_missing_count"] == 0

def _account_proof_group(claim_type, *, proof_claim_type=None):
    proof_owner = proof_claim_type or claim_type
    return {
        "target_requirement": "ACCOUNT",
        "claim_type": proof_owner.value,
        "requirement_level": "REQUIRED",
        "requirement_role": "PRIMARY",
        "conditional_required": False,
        "required": True,
        "registry_version": "TTL-PROOF-ALTERNATIVES-V1",
        "claim_family": proof_owner.value,
        "pillar_refs": [proof_owner.value],
        "eligible": True,
        "satisfied_alternative_ids": [f"{claim_type.value.lower()}-account-proof"],
    }


@pytest.mark.parametrize("claim_type", (ClaimType.IDENTITY, ClaimType.COMPLIANCE))
def test_approved_account_proof_satisfies_account_only_and_never_authentication(claim_type):
    requirements = tuple(CLAIM_EVIDENCE_MATRIX[claim_type])
    profile = SimpleNamespace(claim_type=claim_type, requirements=requirements)
    decisions = evaluate_requirement_profile(profile, activations={})
    status, raw_missing = _unavailable_status(requirements)
    evidence = SimpleNamespace(
        proof_alternative_decisions={
            f"{claim_type.value.lower()}-account": _account_proof_group(claim_type),
        },
        requirement_status=status,
    )

    result = ClaimLifecycleGate._resolve_required_proof_alternatives(
        evidence=evidence,
        requirement_profile=profile,
        requirement_decisions=decisions,
        claim_type=claim_type,
        missing_required=raw_missing,
        missing_count=len(raw_missing),
    )

    assert "ACCOUNT" in result["reported_missing"]
    assert "ACCOUNT" not in result["remaining_missing"]
    assert "AUTHENTICATION" in result["remaining_missing"]
    assert result["resolved_targets"] == ("ACCOUNT",)
    assert result["resolved_count"] == 1
    assert result["effective_missing_count"] == len(result["reported_missing"]) - 1


@pytest.mark.parametrize(
    "claim_type",
    tuple(item for item in ClaimType if item not in {ClaimType.IDENTITY, ClaimType.COMPLIANCE}),
    ids=lambda item: item.value,
)
def test_account_proof_cannot_be_reused_for_a_different_claim_type(claim_type):
    requirements = tuple(CLAIM_EVIDENCE_MATRIX[claim_type])
    profile = SimpleNamespace(claim_type=claim_type, requirements=requirements)
    decisions = evaluate_requirement_profile(profile, activations={})
    status, raw_missing = _unavailable_status(requirements)
    evidence = SimpleNamespace(
        proof_alternative_decisions={
            "foreign-account-proof": _account_proof_group(claim_type),
        },
        requirement_status=status,
    )

    result = ClaimLifecycleGate._resolve_required_proof_alternatives(
        evidence=evidence,
        requirement_profile=profile,
        requirement_decisions=decisions,
        claim_type=claim_type,
        missing_required=raw_missing,
        missing_count=len(raw_missing),
    )

    assert "ACCOUNT" not in result["resolved_targets"]
    assert result["resolved_count"] == 0


def test_identity_account_proof_cannot_be_reused_for_compliance_account_requirement():
    claim_type = ClaimType.COMPLIANCE
    requirements = tuple(CLAIM_EVIDENCE_MATRIX[claim_type])
    profile = SimpleNamespace(claim_type=claim_type, requirements=requirements)
    decisions = evaluate_requirement_profile(profile, activations={})
    status, raw_missing = _unavailable_status(requirements)
    evidence = SimpleNamespace(
        proof_alternative_decisions={
            "identity-account-proof": _account_proof_group(
                claim_type,
                proof_claim_type=ClaimType.IDENTITY,
            ),
        },
        requirement_status=status,
    )

    result = ClaimLifecycleGate._resolve_required_proof_alternatives(
        evidence=evidence,
        requirement_profile=profile,
        requirement_decisions=decisions,
        claim_type=claim_type,
        missing_required=raw_missing,
        missing_count=len(raw_missing),
    )

    assert "ACCOUNT" in result["reported_missing"]
    assert "ACCOUNT" in result["remaining_missing"]
    assert "ACCOUNT" not in result["resolved_targets"]
    assert result["resolved_count"] == 0


def _claim_scoped_proof_alternatives(claim_type, requirement, *, group_id):
    target = canonical_evidence_type(requirement.evidence_type)
    role = str(getattr(requirement.role, "value", requirement.role)).upper()
    conditional = bool(requirement.conditional_required)
    record_type = f"{target}_RECORD"
    required_fields = ("account_id", "record_id", "as_of")
    metric_key = f"{target.lower()}_metric"
    source_family = "INSTITUTIONAL_SOURCE_ADAPTER"
    kinds = (
        PROOF_KIND_RAW_RECORD,
        PROOF_KIND_SOURCE_METRIC,
        PROOF_KIND_RAW_AND_SOURCE_METRIC,
    )
    alternatives = []
    fixture_by_id = {}
    for kind in kinds:
        suffix = kind.lower().replace("_", "-")
        alternative_id = f"{claim_type.value.lower()}-{target.lower()}-{suffix}"
        source_profile_id = f"profile-{alternative_id}"
        schema_version = f"schema-{alternative_id}-v1"
        adapter_ref = f"adapter:{alternative_id}:v1"
        native_types = (record_type,) if kind in {
            PROOF_KIND_RAW_RECORD, PROOF_KIND_RAW_AND_SOURCE_METRIC
        } else ()
        fields = required_fields if native_types else ()
        metric_keys = (metric_key,) if kind in {
            PROOF_KIND_SOURCE_METRIC, PROOF_KIND_RAW_AND_SOURCE_METRIC
        } else ()
        alternative = ProofAlternative(
            alternative_id=alternative_id,
            group_id=group_id,
            registry_version=DEFAULT_PROOF_ALTERNATIVE_REGISTRY_VERSION,
            claim_type=claim_type.value,
            target_requirement=target,
            proof_kind=kind,
            approval_status="APPROVED",
            approval_reference=f"ADR-{alternative_id}",
            source_adapter_family=source_family,
            source_profile_id=source_profile_id,
            source_evidence_profile_version=1,
            source_schema_version=schema_version,
            source_adapter_ref=adapter_ref,
            native_record_types=native_types,
            required_fields=fields,
            accepted_metric_keys=metric_keys,
            minimum_coverage_ratio=0.95,
            minimum_independent_sources=1,
            scope_policy_ref="CLAIM-SCOPE-V1",
            time_coverage_policy_ref="CLAIM-TIME-COVERAGE-V1",
            freshness_policy_ref="CLAIM-FRESHNESS-V1",
            authority_policy_ref="CLAIM-AUTHORITY-V1",
            independence_policy_ref="CLAIM-INDEPENDENCE-V1",
            integrity_policy_ref="CLAIM-INTEGRITY-V1",
            metadata={
                "claim_family": claim_type.value,
                "pillar_refs": [claim_type.value],
                "conditional_required": conditional,
                "requirement_level": "REQUIRED",
                "requirement_role": role,
            },
        )
        alternatives.append(alternative)
        fixture_by_id[alternative_id] = {
            "record_types": native_types,
            "fields": fields,
            "metric_keys": metric_keys,
            "source_profile_id": source_profile_id,
            "source_schema_version": schema_version,
            "source_adapter_ref": adapter_ref,
        }
    return tuple(alternatives), fixture_by_id


@pytest.mark.parametrize("claim_type", tuple(ClaimType), ids=lambda item: item.value)
def test_stage_two_proof_registry_and_lifecycle_gate_share_claim_scoped_contracts(claim_type):
    requirements = tuple(CLAIM_EVIDENCE_MATRIX[claim_type])
    profile = SimpleNamespace(claim_type=claim_type, requirements=requirements)
    decisions = evaluate_requirement_profile(
        profile,
        # Governance's source-originated audit event is an explicit conditional
        # obligation only when the materialized source semantics activate it.
        activations={"AUDIT_EVENT": True},
    )
    active_acquisition = [
        (requirement, decision)
        for requirement, decision in zip(requirements, decisions)
        if str(getattr(requirement.origin, "value", requirement.origin)).upper() == "ACQUISITION"
        and decision.required is True
        and decision.state in {"REQUIRED", "CONDITION_ACTIVATED"}
    ]

    # Some pillars are intentionally based on Registry/system/cross-pillar facts,
    # not provider account acquisition. They must not acquire a synthetic
    # account-based alternative merely because another claim type has one.
    if not active_acquisition:
        assert claim_type in {
            ClaimType.DUE_DILIGENCE,
            ClaimType.TRANSPARENCY,
            ClaimType.INTEGRITY,
            ClaimType.REPUTATION,
            ClaimType.TRUST_INTELLIGENCE,
        }
        return

    all_alternatives = []
    fixture_by_group = {}
    for index, (requirement, decision) in enumerate(active_acquisition):
        target = canonical_evidence_type(requirement.evidence_type)
        role = str(getattr(requirement.role, "value", requirement.role)).upper()
        group_id = f"{claim_type.value.lower()}:{target.lower()}:{role.lower()}:{index}"
        alternatives, fixtures = _claim_scoped_proof_alternatives(
            claim_type, requirement, group_id=group_id
        )
        all_alternatives.extend(alternatives)
        fixture_by_group[group_id] = {
            "requirement": requirement,
            "decision": decision,
            "alternatives": alternatives,
            "fixtures": fixtures,
            "target": target,
            "role": role,
            "conditional": bool(requirement.conditional_required),
        }

    registry = ProofAlternativeRegistry(alternatives=tuple(all_alternatives))
    proof_group_decisions = {}
    for group_id, context in fixture_by_group.items():
        for alternative in context["alternatives"]:
            fixture = context["fixtures"][alternative.alternative_id]
            decision = registry.evaluate(
                claim_type=claim_type.value,
                target_requirement=context["target"],
                proof_alternative_group_id=group_id,
                observed_record_types=fixture["record_types"],
                observed_fields=fixture["fields"],
                observed_metric_keys=fixture["metric_keys"],
                independent_source_count=1,
                coverage_ratio=1.0,
                independence_valid=True,
                scope_valid=True,
                time_coverage_valid=True,
                freshness_valid=True,
                provenance_valid=True,
                authority_valid=True,
                integrity_valid=True,
                observed_source_profile_id=fixture["source_profile_id"],
                observed_source_evidence_profile_version=1,
                observed_source_schema_version=fixture["source_schema_version"],
                observed_source_adapter_ref=fixture["source_adapter_ref"],
                observed_source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
            )
            assert decision.eligible is True
            assert decision.satisfied_alternative_ids == (alternative.alternative_id,)

            # The same contract must fail closed when source scope or the pinned
            # evidence-profile version is wrong, even if all proof payload fields
            # are otherwise present.
            wrong_scope = registry.evaluate(
                claim_type=claim_type.value,
                target_requirement=context["target"],
                proof_alternative_group_id=group_id,
                observed_record_types=fixture["record_types"],
                observed_fields=fixture["fields"],
                observed_metric_keys=fixture["metric_keys"],
                independent_source_count=1,
                coverage_ratio=1.0,
                independence_valid=True,
                scope_valid=False,
                time_coverage_valid=True,
                freshness_valid=True,
                provenance_valid=True,
                authority_valid=True,
                integrity_valid=True,
                observed_source_profile_id=fixture["source_profile_id"],
                observed_source_evidence_profile_version=1,
                observed_source_schema_version=fixture["source_schema_version"],
                observed_source_adapter_ref=fixture["source_adapter_ref"],
                observed_source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
            )
            assert wrong_scope.eligible is False
            assert "SCOPE_NOT_VALIDATED" in wrong_scope.rejected_alternatives[alternative.alternative_id]

            wrong_profile_version = registry.evaluate(
                claim_type=claim_type.value,
                target_requirement=context["target"],
                proof_alternative_group_id=group_id,
                observed_record_types=fixture["record_types"],
                observed_fields=fixture["fields"],
                observed_metric_keys=fixture["metric_keys"],
                independent_source_count=1,
                coverage_ratio=1.0,
                independence_valid=True,
                scope_valid=True,
                time_coverage_valid=True,
                freshness_valid=True,
                provenance_valid=True,
                authority_valid=True,
                integrity_valid=True,
                observed_source_profile_id=fixture["source_profile_id"],
                observed_source_evidence_profile_version=2,
                observed_source_schema_version=fixture["source_schema_version"],
                observed_source_adapter_ref=fixture["source_adapter_ref"],
                observed_source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
            )
            assert wrong_profile_version.eligible is False
            assert (
                "SOURCE_EVIDENCE_PROFILE_VERSION_MISMATCH"
                in wrong_profile_version.rejected_alternatives[alternative.alternative_id]
            )

            proof_group_decisions[group_id] = {
                "target_requirement": context["target"],
                "claim_type": claim_type.value,
                "requirement_level": "REQUIRED",
                "requirement_role": context["role"],
                "conditional_required": context["conditional"],
                "required": False if context["conditional"] else True,
                "registry_version": registry.registry_version,
                "claim_family": claim_type.value,
                "pillar_refs": [claim_type.value],
                "eligible": decision.eligible,
                "satisfied_alternative_ids": list(decision.satisfied_alternative_ids),
                "rejected_alternatives": dict(decision.rejected_alternatives),
            }

    status = {
        context["target"]: {
            "availability_state": "UNAVAILABLE",
            "required_missing": True,
        }
        for context in fixture_by_group.values()
    }
    evidence = SimpleNamespace(
        proof_alternative_decisions=proof_group_decisions,
        requirement_status=status,
    )
    missing = tuple(context["target"] for context in fixture_by_group.values())
    lifecycle = ClaimLifecycleGate._resolve_required_proof_alternatives(
        evidence=evidence,
        requirement_profile=profile,
        requirement_decisions=decisions,
        claim_type=claim_type,
        missing_required=missing,
        missing_count=len(missing),
    )

    assert set(lifecycle["resolved_group_targets"]) == set(fixture_by_group)
    assert lifecycle["resolved_count"] == len(fixture_by_group)
    for group_id, context in fixture_by_group.items():
        assert lifecycle["resolved_group_targets"][group_id] == context["target"]
