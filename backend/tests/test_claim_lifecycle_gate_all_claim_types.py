from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services.claim_operations_v2.claim_lifecycle_gate import ClaimLifecycleGate
from app.services.claim_operations_v2.evidence_taxonomy import canonical_evidence_type
from app.services.claim_operations_v2.models import CLAIM_EVIDENCE_MATRIX, ClaimType
from app.services.claim_operations_v2.requirement_policy import evaluate_requirement_profile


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
