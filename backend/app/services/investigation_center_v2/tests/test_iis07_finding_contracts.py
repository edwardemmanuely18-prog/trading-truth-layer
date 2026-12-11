from __future__ import annotations

import pytest

from app.services.investigation_center_v2.contracts.findings import (
    FINDING_OUTCOMES,
    FindingContractError,
    normalize_conclusion,
    normalize_finding,
)
from app.services.investigation_center_v2.domain.findings import (
    FindingLifecycleConflict,
    validate_conclusion_revision,
    validate_finding_revision,
    validate_record_transition,
)


def materiality(scope_id: str = "scope-v3", scope_number: int = 3) -> dict:
    return {
        "assessment_id": "mat-001",
        "assessment_version": 1,
        "assessment": "MATERIAL",
        "scope_version_id": scope_id,
        "scope_version_number": scope_number,
        "reason_codes": ["DECISION_IMPACT"],
        "rationale": "The issue may affect a decision within the approved investigation scope.",
        "policy_code": "IIS_MATERIALITY",
        "policy_version": "1.0",
        "assessed_at": "2026-11-10T12:30:00+03:00",
    }


def evidence_relationship(kind: str = "SUPPORTS", canonical_id: str = "ev-001") -> dict:
    return {
        "relationship_type": kind,
        "canonical_reference": {
            "domain": "EVIDENCE_REGISTRY",
            "object_type": "EVIDENCE_RECORD",
            "canonical_id": canonical_id,
            "version": "4",
            "snapshot_id": "registry-snapshot-4",
        },
        "rationale": "The exact registered evidence version is relevant to this finding.",
    }


def base_finding(**overrides) -> dict:
    payload = {
        "finding_id": "finding-001",
        "finding_version": 1,
        "investigation_id": "iis-case-001",
        "scope_version_id": "scope-v3",
        "scope_version_number": 3,
        "finding_type": "CONTROL_DEFICIENCY",
        "title": "Incomplete control evidence",
        "statement": "The available records do not demonstrate that the required control operated for the full period.",
        "subject_reference": {"type": "FUND", "id": "fund-001"},
        "scope_statement": "Assessment is limited to the approved fund and review period.",
        "criteria": ["The control must operate throughout the approved review period."],
        "epistemic_support": "OBSERVED",
        "evidence_condition": "PARTIAL",
        "outcome": "PARTIALLY_ESTABLISHED",
        "workflow_status": "DRAFT",
        "materiality_assessment": materiality(),
        "evidence_relationships": [evidence_relationship()],
        "limitations": ["A portion of the source period remains unavailable."],
        "unresolved_matters": ["The missing period requires further source confirmation."],
        "idempotency_key": "finding-create-001",
    }
    payload.update(overrides)
    return payload


def base_conclusion(**overrides) -> dict:
    payload = {
        "conclusion_id": "conclusion-001",
        "conclusion_version": 1,
        "investigation_id": "iis-case-001",
        "scope_version_id": "scope-v3",
        "scope_version_number": 3,
        "title": "Investigation conclusion",
        "statement": "The investigation partially established the control deficiency within the approved scope.",
        "conclusion_basis": "The conclusion weighs the approved finding versions, exact evidence lineage and recorded limitations.",
        "finding_references": [{"finding_id": "finding-001", "finding_version": 1}],
        "outcome": "PARTIALLY_ESTABLISHED",
        "workflow_status": "DRAFT",
        "materiality_assessment": materiality("scope-v3", 3),
        "limitations": ["The unavailable source period remains outside this conclusion."],
        "unresolved_matters": ["Additional evidence may change the assessment."],
        "idempotency_key": "conclusion-create-001",
    }
    payload.update(overrides)
    return payload


def test_finding_preserves_distinct_workflow_outcome_support_evidence_and_materiality():
    item = normalize_finding(base_finding())
    assert item["workflow_status"] == "DRAFT"
    assert item["outcome"] == "PARTIALLY_ESTABLISHED"
    assert item["epistemic_support"] == "OBSERVED"
    assert item["evidence_condition"] == "PARTIAL"
    assert item["materiality_assessment"]["assessment"] == "MATERIAL"
    assert item["materiality_assessment"]["assessed_at"] == "2026-11-10T09:30:00Z"


def test_all_supported_finding_outcomes_are_exact_and_separate_from_workflow():
    assert FINDING_OUTCOMES == {
        "ESTABLISHED_WITHIN_SCOPE", "PARTIALLY_ESTABLISHED", "NOT_ESTABLISHED",
        "INCONCLUSIVE", "UNABLE_TO_ASSESS",
    }
    for outcome in FINDING_OUTCOMES:
        assert normalize_finding(base_finding(outcome=outcome))["outcome"] == outcome


def test_not_established_is_not_a_verified_or_opposite_claim_verdict():
    item = normalize_finding(base_finding(outcome="NOT_ESTABLISHED"))
    assert item["outcome"] == "NOT_ESTABLISHED"
    assert "verification_status" not in item
    assert "claim_verification_result" not in item


def test_workflow_state_cannot_be_used_as_substantive_outcome():
    with pytest.raises(FindingContractError):
        normalize_finding(base_finding(outcome="APPROVED"))


def test_finding_rejects_unknown_fields_and_raw_evidence_payload():
    with pytest.raises(FindingContractError):
        normalize_finding(base_finding(raw_evidence_payload={"secret": "not permitted"}))


def test_finding_requires_canonical_evidence_lineage_for_review():
    with pytest.raises(FindingContractError):
        normalize_finding(base_finding(workflow_status="UNDER_REVIEW", evidence_relationships=[]))


def test_finding_relationships_preserve_support_contradiction_derivation_and_limitation():
    payload = base_finding(evidence_relationships=[
        evidence_relationship("SUPPORTS", "ev-support"),
        evidence_relationship("CONTRADICTS", "ev-contradict"),
        evidence_relationship("DERIVED_FROM", "calc-001"),
        evidence_relationship("LIMITS", "ev-limiting"),
    ])
    item = normalize_finding(payload)
    assert {entry["relationship_type"] for entry in item["evidence_relationships"]} == {
        "SUPPORTS", "CONTRADICTS", "DERIVED_FROM", "LIMITS",
    }
    assert item["evidence_relationships"][2]["canonical_reference"]["canonical_id"] == "calc-001"


def test_same_canonical_reference_may_have_distinct_relationships_but_exact_duplicates_fail():
    payload = base_finding(evidence_relationships=[
        evidence_relationship("SUPPORTS", "ev-shared"),
        evidence_relationship("LIMITS", "ev-shared"),
    ])
    assert len(normalize_finding(payload)["evidence_relationships"]) == 2
    payload["evidence_relationships"].append(evidence_relationship("SUPPORTS", "ev-shared"))
    with pytest.raises(FindingContractError):
        normalize_finding(payload)


def test_materiality_must_use_the_same_exact_scope_version():
    with pytest.raises(FindingContractError):
        normalize_finding(base_finding(materiality_assessment=materiality("scope-v2", 2)))


def test_materiality_requires_reason_policy_version_and_timezone_aware_time():
    bad = materiality()
    bad.pop("policy_version")
    with pytest.raises(FindingContractError):
        normalize_finding(base_finding(materiality_assessment=bad))
    bad = materiality()
    bad["assessed_at"] = "2026-11-10T12:30:00"
    with pytest.raises(FindingContractError):
        normalize_finding(base_finding(materiality_assessment=bad))


def test_tvs_reference_is_lineage_only_and_requires_exact_version_or_snapshot():
    valid = {
        "domain": "TVS", "object_type": "VERIFICATION_CERTIFICATE",
        "canonical_id": "certificate-001", "version": "2",
    }
    assert normalize_finding(base_finding(claim_verification_reference=valid))["claim_verification_reference"]["domain"] == "TVS"
    invalid = {"domain": "TVS", "object_type": "VERIFICATION_CERTIFICATE", "canonical_id": "certificate-001"}
    with pytest.raises(FindingContractError):
        normalize_finding(base_finding(claim_verification_reference=invalid))
    invalid["version"] = "2"
    invalid["verification_score"] = 98
    with pytest.raises(FindingContractError):
        normalize_finding(base_finding(claim_verification_reference=invalid))


def test_finding_version_chain_requires_immediate_predecessor():
    payload = base_finding(finding_version=2, supersedes_version=1)
    assert normalize_finding(payload)["supersedes_version"] == 1
    with pytest.raises(FindingContractError):
        normalize_finding(base_finding(finding_version=3, supersedes_version=1))


def test_conclusion_links_exact_finding_versions_and_preserves_outcome():
    item = normalize_conclusion(base_conclusion())
    assert item["finding_references"] == [{"finding_id": "finding-001", "finding_version": 1}]
    assert item["outcome"] == "PARTIALLY_ESTABLISHED"
    assert item["workflow_status"] == "DRAFT"


def test_conclusion_requires_at_least_one_unique_exact_finding_version():
    with pytest.raises(FindingContractError):
        normalize_conclusion(base_conclusion(finding_references=[]))
    with pytest.raises(FindingContractError):
        normalize_conclusion(base_conclusion(finding_references=[
            {"finding_id": "finding-001", "finding_version": 1},
            {"finding_id": "finding-001", "finding_version": 1},
        ]))


def test_conclusion_materiality_must_match_conclusion_scope():
    with pytest.raises(FindingContractError):
        normalize_conclusion(base_conclusion(materiality_assessment=materiality("scope-other", 4)))


def test_claim_verification_is_not_a_conclusion_verdict_or_local_state():
    with pytest.raises(FindingContractError):
        normalize_conclusion(base_conclusion(claim_verification_result="VERIFIED"))


def test_finding_and_conclusion_state_transitions_are_governed():
    assert validate_record_transition("DRAFT", "UNDER_REVIEW") == ("DRAFT", "UNDER_REVIEW")
    assert validate_record_transition("UNDER_REVIEW", "DRAFT") == ("UNDER_REVIEW", "DRAFT")
    assert validate_record_transition("UNDER_REVIEW", "APPROVED") == ("UNDER_REVIEW", "APPROVED")
    assert validate_record_transition("APPROVED", "SUPERSEDED") == ("APPROVED", "SUPERSEDED")
    with pytest.raises(FindingLifecycleConflict):
        validate_record_transition("APPROVED", "DRAFT")
    with pytest.raises(FindingLifecycleConflict):
        validate_record_transition("WITHDRAWN", "UNDER_REVIEW")


def test_finding_revision_preserves_identity_case_and_monotonic_version():
    previous = {"finding_id": "finding-001", "finding_version": 1, "investigation_id": "iis-case-001"}
    revised = {"finding_id": "finding-001", "finding_version": 2, "supersedes_version": 1, "investigation_id": "iis-case-001"}
    validate_finding_revision(previous, revised)
    with pytest.raises(FindingLifecycleConflict):
        validate_finding_revision(previous, {**revised, "finding_id": "finding-002"})
    with pytest.raises(FindingLifecycleConflict):
        validate_finding_revision(previous, {**revised, "finding_version": 3})
    with pytest.raises(FindingLifecycleConflict):
        validate_finding_revision(previous, {**revised, "investigation_id": "iis-case-002"})


def test_conclusion_revision_preserves_identity_and_predecessor():
    previous = {"conclusion_id": "conclusion-001", "conclusion_version": 1, "investigation_id": "iis-case-001"}
    revised = {"conclusion_id": "conclusion-001", "conclusion_version": 2, "supersedes_version": 1, "investigation_id": "iis-case-001"}
    validate_conclusion_revision(previous, revised)
    with pytest.raises(FindingLifecycleConflict):
        validate_conclusion_revision(previous, {**revised, "supersedes_version": 0})


def test_idempotency_key_requires_minimum_length():
    with pytest.raises(FindingContractError):
        normalize_finding(base_finding(idempotency_key="short"))
    with pytest.raises(FindingContractError):
        normalize_conclusion(base_conclusion(idempotency_key="short"))
