from __future__ import annotations

from dataclasses import replace

from app.services.claim_operations_v2.models import (
    CLAIM_EVIDENCE_MATRIX,
    CANONICAL_EVIDENCE_CONTRACT_VERSION,
    ClaimScope,
    ClaimType,
    EvidenceOrigin,
    EvidenceRequirementLevel,
    EvidenceRequirementProfile,
    normalize_lifecycle_requirement_profile,
    is_lifecycle_required_requirement,
)
from app.services.claim_operations_v2.evidence_eligibility import ClaimEvidenceEligibilityResolver
from app.services.claim_operations_v2.requirement_policy import (
    REQUIREMENT_POLICY_VERSION,
    evaluate_requirement_profile,
)


def test_static_acquisition_required_levels_are_mapping_targets_not_lifecycle_blockers_for_all_claim_types():
    saw_acquisition_requirement = False
    for claim_type, requirements in CLAIM_EVIDENCE_MATRIX.items():
        for requirement in requirements:
            if requirement.origin == EvidenceOrigin.ACQUISITION and requirement.level == EvidenceRequirementLevel.REQUIRED:
                saw_acquisition_requirement = True
                assert requirement.lifecycle_enforcement == "ELIGIBILITY_ONLY", (claim_type, requirement.evidence_type)
                assert not is_lifecycle_required_requirement(requirement), (claim_type, requirement.evidence_type)
    assert saw_acquisition_requirement


def test_explicit_claim_contract_obligation_remains_lifecycle_required():
    requirement = next(
        item for item in CLAIM_EVIDENCE_MATRIX[ClaimType.INFRASTRUCTURE]
        if item.origin == EvidenceOrigin.ACQUISITION and item.level == EvidenceRequirementLevel.REQUIRED
    )
    explicit = replace(requirement, lifecycle_enforcement="REQUIRED")
    profile = EvidenceRequirementProfile(claim_type=ClaimType.INFRASTRUCTURE, requirements=(explicit,))
    assert profile.required_requirements == (explicit,)
    decision = evaluate_requirement_profile(profile)[0]
    assert decision.required is True
    assert decision.state == "REQUIRED"


def test_legacy_snapshot_normalization_demotes_acquisition_source_classes_but_preserves_derived_obligations():
    acquisition = next(
        item for item in CLAIM_EVIDENCE_MATRIX[ClaimType.INFRASTRUCTURE]
        if item.origin == EvidenceOrigin.ACQUISITION and item.level == EvidenceRequirementLevel.REQUIRED
    )
    derived = next(
        item for item in CLAIM_EVIDENCE_MATRIX[ClaimType.TRUST_INTELLIGENCE]
        if item.origin != EvidenceOrigin.ACQUISITION and item.level == EvidenceRequirementLevel.REQUIRED
    )
    legacy_acquisition = replace(acquisition, lifecycle_enforcement="AUTO")
    legacy_derived = replace(derived, lifecycle_enforcement="AUTO")
    profile = EvidenceRequirementProfile(
        claim_type=ClaimType.INFRASTRUCTURE,
        requirements=(legacy_acquisition, legacy_derived),
        methodology_version="UCS-V2-EVIDENCE-6",
    )
    normalized = normalize_lifecycle_requirement_profile(profile)
    assert normalized is not None
    assert normalized.methodology_version == CANONICAL_EVIDENCE_CONTRACT_VERSION
    assert normalized.requirements[0].lifecycle_enforcement == "ELIGIBILITY_ONLY"
    assert normalized.requirements[1].lifecycle_enforcement == "REQUIRED"
    assert normalized.required_requirements == (normalized.requirements[1],)


def test_absent_hardcoded_infrastructure_source_names_do_not_create_missing_requirements():
    resolver = ClaimEvidenceEligibilityResolver(evidence_matrix={ClaimType.INFRASTRUCTURE: CLAIM_EVIDENCE_MATRIX[ClaimType.INFRASTRUCTURE]})
    result = resolver.resolve(
        claim_type=ClaimType.INFRASTRUCTURE,
        scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
        registry_context={
            "evidence": {},
            "metadata": {"registry_snapshot_id": "empty-registry-test"},
        },
    )
    assert result.missing_required_requirements == ()
    assert result.counts["missing_required_requirements"] == 0
    assert REQUIREMENT_POLICY_VERSION == "TTL-REQUIREMENT-POLICY-V3"


def test_verify_gate_handles_no_missing_requirements_without_alternative_resolution(monkeypatch):
    """A clean evidence state must not read an uninitialized alternatives flag."""
    from types import SimpleNamespace

    from app.services.claim_operations_v2.authority_ontology import AUTHORITY_ONTOLOGY_VERSION
    from app.services.claim_operations_v2.claim_lifecycle_gate import ClaimLifecycleGate
    from app.services.claim_operations_v2.requirement_policy import requirement_profile_summary

    rules = SimpleNamespace(
        minimum_required_coverage_ratio=None,
        block_on_conflict=False,
        block_on_unknown=False,
        block_on_unobservable_required=False,
        block_on_stale_required=False,
        require_reconciliation=False,
        minimum_independent_sources=0,
        allow_partial=False,
        allow_conditional=False,
    )
    evidence = SimpleNamespace(
        missing_required=(),
        missing_required_requirement_count=0,
        matched_required_requirement_count=0,
        required_requirement_count=0,
        requirement_status={},
        required_evidence_coverage_ratio=None,
        coverage_ratio=None,
        conflicts=(),
        freshness_status="",
        reconciliation_status="",
    )
    summary = requirement_profile_summary(None, activations={})
    snapshot = SimpleNamespace(
        evidence=evidence,
        governance_metadata={
            "authority_materialization": {
                "requirement_profile_summary": summary,
                "requirement_policy_version": REQUIREMENT_POLICY_VERSION,
                "authority_ontology_version": AUTHORITY_ONTOLOGY_VERSION,
            }
        },
        normalized_calculation_context={
            "normalization_id": "test-normalization",
            "calculation_run_id": "test-run",
            "status": "READY",
        },
        das_result=object(),
        evidence_reasoning_context=SimpleNamespace(conflicts=()),
        verification=SimpleNamespace(
            available=True,
            certificate_id="test-certificate",
            verification_state="VERIFIED",
        ),
        stale=False,
        revalidation_required=False,
    )
    claim = SimpleNamespace(
        specification=SimpleNamespace(
            identity=SimpleNamespace(version_number=1),
            name="Lifecycle flag regression",
            purpose="Verify clean-state alternatives handling",
            claim_type=ClaimType.INFRASTRUCTURE,
            sufficiency_rules=rules,
            evidence_requirements=None,
            authority_model=SimpleNamespace(applicability="NOT_REQUIRED"),
        )
    )

    # The regression concerns the complete _evaluate_verify path. Keep its
    # reporting side effects out of this test while preserving its real logic.
    monkeypatch.setattr(ClaimLifecycleGate, "_add_check", staticmethod(lambda *args, **kwargs: None))
    gate = ClaimLifecycleGate()
    checks, blockers, warnings, required_actions = [], [], [], []

    gate._evaluate_verify(
        claim=claim,
        snapshot=snapshot,
        checks=checks,
        blockers=blockers,
        warnings=warnings,
        required_actions=required_actions,
    )
