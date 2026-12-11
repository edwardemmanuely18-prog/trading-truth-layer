from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from app.services.claim_operations_v2.claim_evidence_intelligence import (
    build_claim_evidence_intelligence,
)


def _profile() -> Any:
    dimensions = (
        SimpleNamespace(
            key="ENTITY_IDENTITY",
            title="Entity identity",
            intent_terms=("identity", "entity"),
            evidence_types=("USER", "ACCOUNT", "BROKER"),
            analytics_terms=(),
            analytics_keys=(),
            evidence_capabilities=(),
            core=True,
            requires_analytics=False,
            requires_evidence=True,
            full_support_requires_verification=True,
            materiality_weight="HIGH",
            description="Establish identity of the subject in the declared scope.",
        ),
    )
    return SimpleNamespace(
        contract=SimpleNamespace(
            contract_version="4.4",
            decision_dimensions=dimensions,
            revalidation_triggers=("OWNER_CHANGE", "OWNER_CHANGE", "AUTHORITY_EXPIRES"),
            relationship_families=("ENTITY_ACCOUNT", "ACCOUNT_PROVIDER", "ENTITY_ACCOUNT"),
            analytics_families=(),
            finding_signals=(),
        )
    )


def _build() -> dict[str, Any]:
    profile = _profile()
    intent = SimpleNamespace(
        institutional_question="Does the evidence establish the subject's identity?",
        canonical_question="Does the evidence establish the subject's identity?",
        submitted_question="Does the evidence establish entity identity and broker-account ownership?",
        effective_decision_question="Does the evidence establish entity identity and broker-account ownership?",
        question_alignment_state="REQUIRES_PROFILE_ALIGNMENT",
        authoring_contract_status="AVAILABLE",
        purpose="Assess identity evidence",
        decision_supported="Identity and ownership due diligence",
        business_context=None,
    )
    dimension = SimpleNamespace(
        dimension="ENTITY_IDENTITY",
        title="Entity identity",
        state="SUPPORTED_WITH_LIMITATIONS",
        support_state="SUPPORTED_WITH_LIMITATIONS",
        evidence_refs=("USER", "ACCOUNT"),
        expected_evidence_refs=("USER", "ACCOUNT", "BROKER"),
        analytic_refs=(),
        verification_refs=(),
        limitations=(),
        recommendation="Obtain qualifying broker-to-account evidence or an approved alternative.",
        decision_impact="MATERIAL",
        reliance_impact="LIMITED",
        generated_at="2026-10-23T08:00:00+03:00",
    )
    finding = {
        "finding_type": "IDENTITY_DIMENSION_LIMITED",
        "title": "Entity identity",
        "observation": "User and account evidence classes are present.",
        "evidence_basis": ["REG-1"],
        "analytical_basis": [],
        "reasoning_basis": [],
        "decision_dimension": "ENTITY_IDENTITY",
        "materiality": "HIGH",
        "status": "MATERIALIZED",
        "lineage": {"rule_id": "TEST.IDENTITY.ENTITY_IDENTITY"},
    }
    registry_ids = ("REG-1",)
    return build_claim_evidence_intelligence(
        claim_type="IDENTITY",
        claim_id=50,
        version_number=1,
        intent=intent,
        profile=profile,
        dimensions=(dimension,),
        findings=(finding,),
        strengths=(),
        limitations=(
            "Entity identity: assessment is limited because BROKER is not represented.",
            "Entity identity: assessment is limited because BROKER is not represented.",
            "An independent limitation not linked to a profile requirement.",
        ),
        observed_risks=(),
        observed_controls=(),
        recommendations=(),
        revalidation_implications=(),
        relationships=(
            {"source": "ENTITY-X", "relationship": "OWNS", "target": "ACCOUNT-A", "basis": "TEST", "evidence_basis": ["UNMATCHED-REL-1"]},
            {"source": "ENTITY-X", "relationship": "OWNS", "target": "ACCOUNT-A", "basis": "TEST", "evidence_basis": ["UNMATCHED-REL-1"]},
            {"source": "ENTITY-X", "relationship": "OWNS", "target": "ACCOUNT-A", "basis": "TEST", "evidence_basis": ["REG-1"]},
        ),
        evidence=SimpleNamespace(evidence_type_counts={"USER": 1, "ACCOUNT": 1}),
        evidence_posture={"evidence_type_counts": {"USER": 1, "ACCOUNT": 1}},
        verification_posture={"state": "LIMITED", "band": "LIMITED"},
        reasoning_posture={"open_conflicts": 0},
        temporal_posture={"current_state": "CURRENT", "revalidation_required": False, "reasons": ()},
        temporal_state=None,
        trust_contribution={"current_state": "LIMITED"},
        declared_scope={"period_start": "2026-10-01", "period_end": "2026-10-31"},
        observed_scope=SimpleNamespace(
            period_start="2026-10-21T07:00:00+03:00",
            period_end="2026-10-21T07:45:00+03:00",
            registry_evidence_ids=registry_ids,
            generated_at="2026-10-23T08:00:00+03:00",
        ),
        generated_at="2026-10-23T08:00:00+03:00",
    )


def test_question_evaluation_explains_class_gaps_and_pending_profile_alignment() -> None:
    payload = _build()
    question = payload["questions"]
    assert question["effective_question_state"] == "PROVISIONAL_PENDING_PROFILE_ALIGNMENT"
    assert "not be represented as a complete evaluation" in question["evaluation_boundary"]
    evaluation = payload["findings"][0]["claim_question_evaluation"]
    assert "2 of 3 expected evidence classes" in evaluation
    assert "BROKER" in evaluation
    assert "TVS verification band is LIMITED" in evaluation
    assert "profile-dimension assessment" in evaluation


def test_relationship_candidates_are_counted_but_not_rendered_as_established_edges() -> None:
    payload = _build()
    section = payload["sections"]["relationship_dependencies"]
    assert section["unresolved_candidate_edge_count"] == 1
    items = section["items"]
    candidate = [item for item in items if item.get("relationship_evidence_state") == "NOT_ESTABLISHED_BY_OBJECT_LEVEL_LINEAGE"]
    assert candidate == []
    configured = [item for item in items if item.get("status") == "CONFIGURED_NOT_OBSERVED"]
    assert len(configured) == 2
    observed = [item for item in items if item.get("relationship_evidence_state") == "OBJECT_LEVEL_EVIDENCE_LINKED"]
    assert len(observed) == 1
    assert all(item.get("title") and item.get("question_refs") for item in items)


def test_profile_relationship_families_and_revalidation_triggers_are_deduplicated() -> None:
    payload = _build()
    assert len(payload["relationship_dependencies"]["configured_profile_families"]) == 2
    assert len(payload["revalidation"]["configured_triggers"]) == 2
    assert all(item["status"] == "CONFIGURED_NOT_OBSERVED" for item in payload["revalidation"]["configured_triggers"])


def test_limitation_for_same_requirement_is_not_duplicated_from_legacy_narrative() -> None:
    payload = _build()
    items = payload["sections"]["weaknesses_limitations"]["items"]
    linked = [item for item in items if "CIL.IDENTITY.ENTITY_IDENTITY" in item.get("requirement_ids", [])]
    assert len(linked) == 1
    assert "2 of 3 expected evidence classes" in linked[0]["text"]
    assert any("independent limitation" in item.get("text", "") for item in items)


def test_trust_drivers_require_both_non_limited_verification_and_object_lineage() -> None:
    payload = _build()
    assert payload["sections"]["trust_drivers"]["items"] == []
    assert payload["quality_checks"]["trust_drivers_have_object_level_lineage"] is True
    assert payload["quality_checks"]["unmatched_relationship_candidates_rendered_as_established"] is False
