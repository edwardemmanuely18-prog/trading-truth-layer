from __future__ import annotations

from types import SimpleNamespace

from app.services.claim_operations_v2.claim_evidence_intelligence import _finding_evidence_basis
from app.services.claim_operations_v2.claim_intelligence_profiles import get_claim_intelligence_profile


def test_semantic_class_tokens_are_not_misclassified_as_unresolved_registry_ids() -> None:
    finding = {
        "evidence_basis": ["IDENTITY_CLAIM", "EVIDENCE_RECORD"],
        "lineage": {"verification_refs": ["TVS-VERIFICATION-REF"]},
    }
    dimension = SimpleNamespace(
        expected_evidence_refs=("IDENTITY_CLAIM", "EVIDENCE_RECORD"),
        observed_evidence_refs=("IDENTITY_CLAIM",),
        eligible_evidence_refs=(),
        excluded_evidence_refs=(),
    )

    result = _finding_evidence_basis(finding, {"REG-001"}, dimension)

    assert result["semantic_evidence_classes"] == ["IDENTITY_CLAIM", "EVIDENCE_RECORD"]
    assert result["expected_evidence_classes"] == ["IDENTITY_CLAIM", "EVIDENCE_RECORD"]
    assert result["observed_evidence_classes"] == ["IDENTITY_CLAIM"]
    assert result["matched_registry_object_ids"] == []
    assert result["unresolved_object_reference_tokens"] == []
    assert result["reference_granularity"] == "SEMANTIC_EVIDENCE_CLASSES_ONLY"
    assert result["qualification"] is None
    assert "not Registry object IDs" in result["reference_note"]


def test_explicit_unresolved_registry_object_reference_is_reported_separately() -> None:
    finding = {"registry_object_ids": ["REG-MISSING-9"], "evidence_basis": ["EVIDENCE_RECORD"]}

    result = _finding_evidence_basis(finding, {"REG-001"}, None)

    assert result["semantic_evidence_classes"] == ["EVIDENCE_RECORD"]
    assert result["unresolved_object_reference_tokens"] == ["REG-MISSING-9"]
    assert result["reference_granularity"] == "EXPLICIT_REGISTRY_OBJECT_REFERENCES_UNRESOLVED"
    assert "REG-MISSING-9" in result["qualification"]


def test_exact_legacy_registry_token_remains_backwards_compatible() -> None:
    result = _finding_evidence_basis({"evidence_basis": ["REG-001"]}, {"REG-001"}, None)

    assert result["matched_registry_object_ids"] == ["REG-001"]
    assert result["reference_granularity"] == "REGISTRY_OBJECT_IDS_MATCHED"
    assert result["qualification"] is None


def test_due_diligence_profile_uses_only_canonical_materialized_cross_pillar_classes() -> None:
    profile = get_claim_intelligence_profile("DUE_DILIGENCE")
    dimensions = {item.key: set(item.evidence_types) for item in profile.contract.decision_dimensions}

    expected_claim_classes = {
        "IDENTITY_CLAIM", "FINANCIAL_CLAIM", "TRADING_CLAIM",
        "RISK_CLAIM", "GOVERNANCE_CLAIM",
    }
    assert expected_claim_classes.issubset(dimensions["CLAIM_COVERAGE"])
    assert expected_claim_classes.issubset(dimensions["DEPENDENCY_REVIEW"])
    assert "CLAIM" not in dimensions["CLAIM_COVERAGE"]
    assert "CLAIM" not in dimensions["DEPENDENCY_REVIEW"]


def test_trust_intelligence_reliance_profile_uses_typed_lower_pillar_classes() -> None:
    profile = get_claim_intelligence_profile("TRUST_INTELLIGENCE")
    dimensions = {item.key: set(item.evidence_types) for item in profile.contract.decision_dimensions}
    expected = {
        "IDENTITY_CLAIM", "INFRASTRUCTURE_CLAIM", "FINANCIAL_CLAIM",
        "TRADING_CLAIM", "RISK_CLAIM", "GOVERNANCE_CLAIM",
        "DUE_DILIGENCE_CLAIM", "TRANSPARENCY_CLAIM", "INTEGRITY_CLAIM",
        "COMPLIANCE_CLAIM", "REPUTATION_CLAIM", "VERIFICATION_RESULT",
    }

    assert dimensions["RELIANCE_CONSISTENCY"] == expected
    assert "TRUST_INTELLIGENCE_CLAIM" not in dimensions["RELIANCE_CONSISTENCY"]


def test_material_finding_contract_preserves_requirement_dispositions_and_scoped_outcome() -> None:
    from app.services.claim_operations_v2.claim_evidence_intelligence import _material_finding_contract

    requirement_id = "CIL.DUE_DILIGENCE.CLAIM_COVERAGE"
    disposition = {
        "contract_version": "1.0.0",
        "requirement_id": requirement_id,
        "expected_classes": ["IDENTITY_CLAIM", "EVIDENCE_RECORD"],
        "observed_classes": ["IDENTITY_CLAIM"],
        "eligible_classes": [],
        "not_represented_classes": ["EVIDENCE_RECORD"],
        "observed_not_eligible_classes": [],
        "eligibility_unknown_classes": ["IDENTITY_CLAIM"],
        "conflicted_classes": [],
        "stale_classes": [],
        "insufficient_classes": [],
        "mapping_state": "MAPPED_PARTIALLY",
        "eligibility_state": "NOT_ESTABLISHED",
        "acquisition_state": "NOT_EXPOSED_BY_CURRENT_PROJECTION",
        "source_basis": "UPSTREAM_EVIDENCE_COVERAGE_CLASS_DETAILS",
        "population_counts_are_sufficiency": False,
    }
    requirement = {
        "requirement_id": requirement_id,
        "title": "Claim coverage",
        "applicability_state": "APPLICABLE",
        "assessment_state": "NOT_SUPPORTED",
        "evidence_disposition": disposition,
        "interpretation": {"interpretation_state": "REQUIREMENT_NOT_ESTABLISHED"},
    }
    basis = _finding_evidence_basis(
        {"evidence_basis": ["IDENTITY_CLAIM", "EVIDENCE_RECORD"]},
        {"REG-001"},
        SimpleNamespace(observed_evidence_refs=("IDENTITY_CLAIM",)),
    )
    item = {
        "finding_id": "CILF-TEST",
        "title": "Claim coverage: not supported",
        "observation": "Claim coverage is not established by the current assessment.",
        "status": "NOT_SUPPORTED",
        "requirement_ids": [requirement_id],
        "evidence_basis_detail": basis,
    }

    result = _material_finding_contract(
        item,
        claim_ref="CLAIM:56:V1",
        effective_question_ref="CLAIM:56:V1:QUESTION:EFFECTIVE",
        claim_type="DUE_DILIGENCE",
        version_number=1,
        snapshot_id="SNAP-56-1",
        section_key="key_findings",
        requirement_by_id={requirement_id: requirement},
        generated_at="2026-11-01T12:00:00+03:00",
    )

    assert result["evaluation"]["outcome"] == "NOT_ESTABLISHED"
    assert result["evidence_basis"]["lineage_state"] == "SEMANTIC_EVIDENCE_CLASS_LINEAGE_ONLY"
    assert result["evidence_basis"]["qualification"] is None
    assert result["evidence_basis"]["requirement_dispositions"][0]["disposition"] == disposition


def test_due_diligence_projection_scopes_requirement_finding_and_preserves_disposition() -> None:
    from app.services.claim_operations_v2.claim_evidence_intelligence import build_claim_evidence_intelligence

    profile = get_claim_intelligence_profile("DUE_DILIGENCE")
    dimensions = []
    evidence_counts = {}
    for spec in profile.contract.decision_dimensions:
        observed = (str(spec.evidence_types[0]).upper(),) if spec.evidence_types else ()
        for evidence_class in observed:
            evidence_counts[evidence_class] = 1
        dimension_state = "NOT_SUPPORTED" if spec.key == "CLAIM_COVERAGE" else "SUPPORTED"
        dimensions.append(SimpleNamespace(
            dimension=spec.key, title=spec.title, state=dimension_state, support_state=dimension_state,
            evidence_refs=observed, expected_evidence_refs=tuple(str(item).upper() for item in spec.evidence_types),
            observed_evidence_refs=observed, eligible_evidence_refs=(), excluded_evidence_refs=(),
            analytic_refs=(), verification_refs=(), limitations=(), decision_impact="MATERIAL",
            reliance_impact="BOUNDED", recommendation=None, generated_at="2026-11-01T12:00:00+03:00",
        ))
    primary = profile.contract.decision_dimensions[0]
    finding = {
        "finding_type": "DUE_DILIGENCE_TEST",
        "title": "Claim coverage: not supported",
        "observation": "Coverage assessment from fixture.",
        "evidence_basis": ["IDENTITY_CLAIM", "EVIDENCE_RECORD"],
        "analytical_basis": [], "reasoning_basis": [],
        "verification_impact": "TEST", "trust_impact": "TEST", "revalidation_impact": "TEST",
        "materiality": "HIGH", "status": "NOT_SUPPORTED",
        "recommendation": "Review evidence coverage", "decision_dimension": primary.key,
        "decision_impact": "MATERIAL", "reliance_impact": "BOUNDED",
        "lineage": {"rule_id": "TEST.DD", "evidence_refs": ["IDENTITY_CLAIM", "EVIDENCE_RECORD"]},
    }
    unlinked_finding = {
        "finding_type": "UNLINKED_SOURCE_CANDIDATE",
        "title": "Unlinked source finding",
        "observation": "This source item is not mapped to a declared requirement.",
        "evidence_basis": ["EVIDENCE_RECORD"],
        "analytical_basis": [], "reasoning_basis": [],
        "verification_impact": "REVIEW", "trust_impact": "REVIEW", "revalidation_impact": "REVIEW",
        "materiality": "LOW", "status": "REVIEW_REQUIRED",
        "recommendation": "Review and map the source finding",
        "lineage": {"rule_id": "TEST.UNLINKED", "evidence_refs": ["EVIDENCE_RECORD"]},
    }
    intent = SimpleNamespace(
        canonical_question="Does the institution meet the readiness standard?",
        institutional_question="Does the institution meet the readiness standard?",
        submitted_question=None,
        effective_decision_question="Does the institution meet the readiness standard?",
        question_alignment_state="CANONICAL_QUESTION_ONLY", purpose="Due diligence",
        decision_supported="Allocator review", business_context="",
    )
    payload = build_claim_evidence_intelligence(
        claim_type="DUE_DILIGENCE", claim_id=56, version_number=1, intent=intent, profile=profile,
        dimensions=dimensions, findings=[finding, unlinked_finding], strengths=[], limitations=[], observed_risks=[],
        observed_controls=[], recommendations=["Resolve the evidence gap"], revalidation_implications=[],
        relationships=[], evidence=SimpleNamespace(evidence_type_counts=evidence_counts),
        evidence_posture={"evidence_type_counts": evidence_counts},
        verification_posture={"state": "LIMITED", "band": "LIMITED"},
        reasoning_posture={"open_conflicts": 0}, temporal_posture={"current_state": "CURRENT", "revalidation_required": False},
        trust_contribution={"current_state": "LIMITED", "limitations": []},
        declared_scope={"period_start": "2026-11-01", "period_end": "2026-11-01"},
        observed_scope=SimpleNamespace(registry_evidence_ids=("REG-001",), evidence_types=tuple(evidence_counts)),
        generated_at="2026-11-01T12:00:00+03:00", snapshot_id="SNAP-56-1",
    )
    item = payload["sections"]["key_findings"]["items"][0]

    assert payload["schema_version"] == "1.8.0"
    assert item["display_title"] == "Requirement assessment: Claim coverage"
    assert item["finding_scope"] == "SINGLE_PROFILE_REQUIREMENT"
    assert item["evidence_basis_detail"]["reference_granularity"] == "SEMANTIC_EVIDENCE_CLASSES_ONLY"
    assert item["evidence_basis_detail"]["qualification"] is None
    assert item["finding_contract"]["evaluation"]["outcome"] == "NOT_ESTABLISHED"
    assert len(item["finding_contract"]["evidence_basis"]["requirement_dispositions"]) == 1
    unlinked_item = next(
        entry for entry in payload["sections"]["key_findings"]["items"]
        if entry["finding_scope"] == "CLAIM_QUESTION_REVIEW_CANDIDATE"
    )
    assert unlinked_item["display_title"] == "Unlinked source finding"


def test_mixed_resolved_and_unresolved_registry_references_keep_both_states_visible() -> None:
    result = _finding_evidence_basis(
        {"registry_object_ids": ["REG-001", "REG-MISSING-9"]},
        {"REG-001"},
        None,
    )

    assert result["matched_registry_object_ids"] == ["REG-001"]
    assert result["unresolved_object_reference_tokens"] == ["REG-MISSING-9"]
    assert result["reference_granularity"] == "MIXED_RESOLVED_AND_UNRESOLVED_REGISTRY_OBJECT_REFERENCES"
    assert "REG-MISSING-9" in result["qualification"]
