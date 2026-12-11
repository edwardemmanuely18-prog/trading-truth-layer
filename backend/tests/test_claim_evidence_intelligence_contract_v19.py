from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace


def _load_sibling_test_helpers():
    """Load shared fixtures by file path so pytest import mode does not matter."""
    helper_path = Path(__file__).resolve().with_name(
        "test_claim_evidence_intelligence_elite_upgrade.py"
    )
    if not helper_path.is_file():
        raise ImportError(f"Required CEI test helper not found: {helper_path}")

    module_name = "_ttl_cei_v19_elite_upgrade_test_helpers"
    module = sys.modules.get(module_name)
    if module is None:
        spec = importlib.util.spec_from_file_location(module_name, helper_path)
        if spec is None or spec.loader is None:
            raise ImportError(f"Could not load CEI test helper: {helper_path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        try:
            spec.loader.exec_module(module)
        except Exception:
            sys.modules.pop(module_name, None)
            raise
    return module._build, module._profile


_build, _profile = _load_sibling_test_helpers()
from app.services.claim_operations_v2.claim_evidence_intelligence import build_claim_evidence_intelligence
from app.services.claim_operations_v2.claim_evidence_intelligence_lenses import (
    CLAIM_TYPE_ASSESSMENT_LENSES,
    LENS_CONTRACT_VERSION,
    get_claim_type_assessment_lens,
)

EXPECTED_CLAIM_TYPES = {
    "IDENTITY", "INFRASTRUCTURE", "FINANCIAL", "TRADING", "RISK", "GOVERNANCE",
    "DUE_DILIGENCE", "COMPLIANCE", "INTEGRITY", "REPUTATION", "TRANSPARENCY", "TRUST_INTELLIGENCE",
}


def test_profile_lenses_cover_all_twelve_claim_types_and_remain_guidance_only() -> None:
    assert set(CLAIM_TYPE_ASSESSMENT_LENSES) == EXPECTED_CLAIM_TYPES
    for claim_type in sorted(EXPECTED_CLAIM_TYPES):
        lens = get_claim_type_assessment_lens(claim_type)
        assert lens["lens_version"] == LENS_CONTRACT_VERSION
        assert lens["state"] == "PROFILE_GUIDANCE_AVAILABLE"
        assert lens["profile_guidance_only"] is True
        assert lens["assessment_focus"].strip()
        assert lens["assessment_questions"]
        assert lens["evidence_review_axes"]
        assert lens["control_review_axes"]
        assert lens["risk_review_axes"]
        assert lens["change_review_axes"]
        assert "not a finding" in lens["boundary"].lower()


def test_assessment_envelope_and_requirement_contract_are_materialized() -> None:
    payload = _build()
    assessment = payload["assessment_contract"]
    assert payload["schema_version"] == "1.8.0"
    assert assessment["contract_version"] == "1.1.0"
    assert assessment["assessment_target"]["claim_ref"] == "CLAIM:50:V1"
    assert assessment["assessment_target"]["effective_question"]
    assert assessment["intended_reliance"]["state"] == "AUTHORED_RELIANCE_CONTEXT"
    assert assessment["subject_and_scope"]["scope_and_population_are_distinct"] is True
    assert assessment["evidence_contract"]["mapping_and_eligibility_are_distinct"] is True
    assert assessment["evidence_contract"]["acquisition_outcome_not_inferred_from_absence"] is True
    assert len(assessment["evidence_contract"]["requirements"]) == 2
    for requirement in payload["requirement_assessments"]:
        assert requirement["assessment_result"]["outcome"]
        assert requirement["evidence_state_detail"]["boundary"]
        assert requirement["question_to_evidence_map"]["requirement_id"] == requirement["requirement_id"]
        assert requirement["question_to_evidence_map"]["lineage_limit"]
        assert requirement["evidence_disposition"]["contract_version"] == "1.0.0"
        assert requirement["evidence_disposition"]["population_counts_are_sufficiency"] is False
        assert requirement["question_to_evidence_map"]["evidence_disposition"]["requirement_id"] == requirement["requirement_id"]
    lineage_summary = assessment["requirement_lineage_summary"]
    assert lineage_summary["requirement_count"] == len(assessment["evidence_contract"]["requirements"])
    assert lineage_summary["exact_object_lineage_is_not_sufficiency"] is True
    assert assessment["continuous_assurance_contract_version"] == "1.1.0"


def test_material_finding_contract_has_observation_evidence_evaluation_limit_and_next_step() -> None:
    payload = _build()
    finding = payload["findings"][0]
    contract = finding["finding_contract"]
    assert contract["contract_version"] == "1.1.0"
    assert contract["finding_id"] == finding["finding_id"]
    assert contract["observation"]["source_text"]
    assert "lineage_state" in contract["evidence_basis"]
    assert contract["evaluation"]["outcome"]
    assert "uncertainty_state" in contract["limitation_and_uncertainty"]
    assert "supported_by_projection" in contract["consequence"]
    assert contract["next_action"]["status"]
    assert contract["revalidation"]["historical_snapshot_mutated"] is False
    assert contract["lineage"]["source_snapshot_id"] == payload["composite_snapshot_id"]
    assert "requirement_dispositions" in contract["evidence_basis"]
    assert "impact_state_origin" in contract["revalidation"]
    assert "source_finding_ids" in contract["lineage"]


def test_population_count_is_not_invented_and_historical_state_is_preserved() -> None:
    payload = _build()
    assessment = payload["assessment_contract"]
    assert assessment["evaluation_summary"]["source_population"]["registered_objects"] is None
    assert assessment["evaluation_summary"]["source_population"]["population_counts_are_sufficiency"] is False
    assert payload["quality_checks"]["historical_snapshot_mutation"] is False
    for section in payload["sections"].values():
        for item in section.get("items", ()):
            contract = item.get("finding_contract", {})
            assert contract.get("revalidation", {}).get("historical_snapshot_mutated") is False


def _build_structured_section_payload() -> dict:
    profile = _profile()
    intent = SimpleNamespace(
        canonical_question="Does evidence establish identity and account ownership?",
        submitted_question="Does account A belong to entity X?",
        effective_decision_question="Does account A belong to entity X?",
        question_alignment_state="SUBMITTED_QUESTION_ALIGNS_WITH_CANONICAL",
        authoring_contract_status="AVAILABLE",
        purpose="Assess identity and ownership",
        decision_supported="Identity reliance decision",
        business_context=None,
    )
    dimensions = (
        SimpleNamespace(
            dimension="ENTITY_IDENTITY", title="Entity identity", state="SUPPORTED_WITH_LIMITATIONS",
            support_state="SUPPORTED_WITH_LIMITATIONS", evidence_refs=("USER",),
            expected_evidence_refs=("USER", "BROKER"), analytic_refs=(), verification_refs=(),
            limitations=("Broker identity linkage is not represented.",), recommendation="Obtain the broker linkage.",
            decision_impact="MATERIAL", reliance_impact="LIMITED",
        ),
        SimpleNamespace(
            dimension="ACCOUNT_OWNERSHIP", title="Account ownership", state="SUPPORTED_WITH_LIMITATIONS",
            support_state="SUPPORTED_WITH_LIMITATIONS", evidence_refs=("ACCOUNT",),
            expected_evidence_refs=("ACCOUNT", "BROKER"), analytic_refs=(), verification_refs=(),
            limitations=("The ownership link is not established.",), recommendation="Obtain account ownership evidence.",
            decision_impact="MATERIAL", reliance_impact="LIMITED",
        ),
    )
    return build_claim_evidence_intelligence(
        claim_type="IDENTITY", claim_id=501, version_number=1,
        intent=intent, profile=profile, dimensions=dimensions, findings=(),
        strengths=(), limitations=(),
        observed_risks=(
            {"title": "Identity association candidate", "text": "Entity identity should be reassessed because the available text mentions an identity gap.", "potential_consequence": "Potential misattribution requires review."},
        ),
        observed_controls=(
            {"title": "Access review", "text": "An access review record was supplied.", "registry_object_id": "REG-1", "control_assurance": {"design": "EVIDENCED", "operation": "OBSERVED"}},
            {"title": "Unknown access review", "text": "A second access review reference was supplied.", "registry_object_id": "REG-NOT-IN-SCOPE", "control_assurance": {"design": "DECLARED"}},
        ),
        recommendations=(
            {"title": "Review ownership", "text": "Review account ownership evidence.", "requirement_id": "CIL.IDENTITY.ACCOUNT_OWNERSHIP", "action_category": "RESOLVE_DISCREPANCY", "expected_outcome": "A qualifying ownership record is reconciled.", "acceptance_criteria": ["The exact account and entity are identified", "The effective period is covered"], "governed_priority": "HIGH", "responsible_party": "Identity reviewer", "workflow_status": "PROPOSED", "dependency_ids": ["EVIDENCE_ACQUISITION"], "due_at": "2026-11-01T00:00:00Z"},
            "Confirm the next evidence acquisition step.",
            {"title": "Policy priority", "text": "Resolve the material ownership discrepancy.", "requirement_id": "CIL.IDENTITY.ACCOUNT_OWNERSHIP", "priority_factors": {"reliance_significance": "CRITICAL", "uncertainty": "CONFLICTED", "temporal_urgency": "IMMEDIATE", "dependency_impact": "BLOCKING", "resolution_feasibility": "ACTIONABLE"}},
        ),
        revalidation_implications=(
            {"title": "Ownership change impact", "text": "Reassess account ownership when the owner changes.", "affected_requirement_ids": ["CIL.IDENTITY.ACCOUNT_OWNERSHIP"]},
            {"title": "Observed ownership change", "text": "A new ownership record has been reported for review.", "affected_requirement_ids": ["CIL.IDENTITY.ACCOUNT_OWNERSHIP"], "observed_temporal_event_refs": ["EVENT-OWNERSHIP-2"], "baseline_snapshot_id": "SNAPSHOT-OLD", "detected_change_ref": "EVENT-OWNERSHIP-2", "detected_at": "2026-10-23T10:00:00Z", "effective_at": "2026-10-22T00:00:00Z"},
        ),
        relationships=(), evidence=SimpleNamespace(evidence_type_counts={"USER": 1, "ACCOUNT": 1}),
        evidence_posture={"evidence_type_counts": {"USER": 1, "ACCOUNT": 1}},
        verification_posture={"state": "LIMITED", "band": "LIMITED"}, reasoning_posture={"open_conflicts": 0},
        temporal_posture={"current_state": "CURRENT", "revalidation_required": False, "reasons": ()},
        temporal_state=None, trust_contribution={"current_state": "LIMITED"},
        declared_scope={"period_start": "2026-10-01", "period_end": "2026-10-31"},
        observed_scope=SimpleNamespace(
            period_start="2026-10-21T00:00:00Z", period_end="2026-10-21T01:00:00Z",
            registry_evidence_ids=("REG-1",), evidence_types=("USER", "ACCOUNT"),
            generated_at="2026-10-23T10:00:00Z",
        ), generated_at="2026-10-23T10:00:00Z",
    )


def test_text_only_risk_is_candidate_but_structured_control_and_action_fields_are_preserved() -> None:
    payload = _build_structured_section_payload()
    risk = payload["sections"]["observed_risks"]["items"][0]
    assert risk["requirement_ids"] == []
    assert risk["candidate_requirement_ids"] == ["CIL.IDENTITY.ENTITY_IDENTITY"]
    assert risk["requirement_linkage_state"] == "TEXT_MATCH_CANDIDATE_REQUIRES_REVIEW"
    assert risk["potential_consequence"] == "Potential misattribution requires review."
    assert risk["risk_assurance"] == "CANDIDATE_TEXT_ASSOCIATION_REQUIRES_REVIEW"

    control = payload["sections"]["observed_controls"]["items"][0]
    assert control["matched_registry_object_ids"] == ["REG-1"]
    assert control["control_assurance"]["design"] == "EVIDENCED"
    assert control["control_assurance"]["operation"] == "OBSERVED"
    assert control["control_assurance"]["implementation"] == "NOT_DETERMINED_FROM_CURRENT_PROJECTION"
    unresolved_control = next(item for item in payload["sections"]["observed_controls"]["items"] if item["title"] == "Unknown access review")
    assert unresolved_control["matched_registry_object_ids"] == []
    assert unresolved_control["unresolved_object_reference_tokens"] == ["REG-NOT-IN-SCOPE"]
    assert unresolved_control["control_assurance"]["evidence_linkage"] == "NOT_OBJECT_LEVEL_MATCHED"

    impacts = payload["sections"]["revalidation_impact"]["items"]
    impact = next(item for item in impacts if item.get("title") == "Ownership change impact")
    assert impact["requirement_ids"] == ["CIL.IDENTITY.ACCOUNT_OWNERSHIP"]
    assert impact["event_state"] == "NO_OBSERVED_EVENT_REFERENCE_SUPPLIED"
    assert impact["affected_prior_conclusion"]["historical_snapshot_mutated"] is False
    assert impact["finding_contract"]["revalidation"]["impact_state"] == "NOT_EVALUATED"
    observed_impact = next(item for item in impacts if item.get("title") == "Observed ownership change")
    assert observed_impact["finding_contract"]["revalidation"]["impact_state"] == "POTENTIAL_IMPACT"
    assert observed_impact["finding_contract"]["revalidation"]["baseline_snapshot_id"] == "SNAPSHOT-OLD"
    assert observed_impact["finding_contract"]["revalidation"]["historical_snapshot_mutated"] is False

    actions = payload["follow_up_actions"]
    assert len(actions) == 3
    linked = next(item for item in actions if item["title"] == "Review ownership")
    unlinked = next(item for item in actions if item["title"] == "Follow Up Actions")
    governed_priority = next(item for item in actions if item["title"] == "Policy priority")
    assert linked["status"] == "ACTION_LINKED_TO_REQUIREMENT"
    assert linked["finding_contract"]["requirement_linkage_state"] == "EXPLICIT_REQUIREMENT_BINDING"
    assert linked["action_category"] == "RESOLVE_DISCREPANCY"
    assert linked["expected_outcome"] == "A qualifying ownership record is reconciled."
    assert linked["acceptance_criteria"] == ["The exact account and entity are identified", "The effective period is covered"]
    assert linked["governed_priority"] == "HIGH"
    assert linked["responsible_party"] == "Identity reviewer"
    assert linked["workflow_status"] == "PROPOSED"
    assert linked["due_at"] == "2026-11-01T00:00:00Z"
    assert unlinked["status"] == "ACTION_CANDIDATE_REQUIRES_REVIEW"
    assert unlinked["assignment_state"] == "UNASSIGNED_OR_NOT_SUPPLIED"
    assert unlinked["workflow_status_state"] == "NOT_SUPPLIED"
    assert governed_priority["governed_priority"] == "CRITICAL"
    assert governed_priority["priority_policy_version"] == "1.0.0"
    assert governed_priority["priority_state"] == "DERIVED_BY_CEI_ACTION_PRIORITY_POLICY_V1"
    assert governed_priority["priority_factors"]["state"] == "DERIVED_FROM_ALL_REQUIRED_GOVERNED_FACTORS"
    assert unlinked["historical_snapshot_mutated"] is False
    assert linked["action_deduplication_key"].startswith("CILACT-")
    assert linked["deduplication_scope"] == "SAME_CLAIM_REQUIREMENT_CATEGORY_AND_NORMALIZED_ACTION"
    assert linked["action_readiness"]["state"] == "ACTION_REQUIRES_SPECIFICATION"
    assert "SOURCE_FINDING_OR_EXPLICIT_RATIONALE" in linked["action_readiness"]["gaps"]
    assert linked["action_readiness"]["persistent_cross_snapshot_deduplication"] == "NOT_PERFORMED_BY_CEI_PROJECTION"
    assert linked["finding_contract"]["next_action"]["is_lifecycle_authorization"] is False
    assert observed_impact["finding_contract"]["revalidation"]["impact_state_origin"] == "CONSERVATIVE_EVENT_CONTEXT_FALLBACK"
    assert observed_impact["finding_contract"]["revalidation"]["impact_scope_state"] == "AFFECTED_SCOPE_EXPLICITLY_LINKED"
    assert "follow_up_actions" not in payload["sections"]
    assert payload["quality_checks"]["all_follow_up_actions_have_material_finding_contract"] is True
    assert payload["quality_checks"]["all_requirements_have_evidence_disposition_contract"] is True
    assert payload["quality_checks"]["revalidation_impacts_preserve_history"] is True
