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
