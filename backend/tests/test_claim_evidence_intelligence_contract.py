from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import pytest

from app.services.claim_operations_v2.claim_evidence_intelligence import (
    EVIDENCE_STATES,
    SECTION_ORDER,
    build_claim_evidence_intelligence,
)
from app.services.claim_operations_v2.claim_intelligence_context import ClaimIntelligenceContextBuilder
from app.services.claim_operations_v2.claim_intelligence_profiles import get_claim_intelligence_profile


CLAIM_TYPES = (
    "IDENTITY", "INFRASTRUCTURE", "FINANCIAL", "TRADING", "RISK",
    "DUE_DILIGENCE", "GOVERNANCE", "TRANSPARENCY", "INTEGRITY",
    "COMPLIANCE", "REPUTATION", "TRUST_INTELLIGENCE",
)


def _intent(canonical: str, submitted: str | None = None, effective: str | None = None, alignment: str = "REQUIRES_PROFILE_ALIGNMENT") -> Any:
    return SimpleNamespace(
        institutional_question=canonical,
        canonical_question=canonical,
        submitted_question=submitted,
        effective_decision_question=effective or submitted or canonical,
        question_alignment_state=alignment,
        purpose="Evaluate the stated claim assertion",
        decision_supported="Claim-specific reliance assessment",
        business_context=None,
    )


def _build(claim_type: str = "IDENTITY", *, submitted: str | None = "Does account A belong to entity X?", temporal_state: Any = None, unmatched_dimension: bool = False) -> dict[str, Any]:
    profile = get_claim_intelligence_profile(claim_type)
    specs = tuple(profile.contract.decision_dimensions)
    all_types = sorted({str(x).upper() for spec in specs for x in spec.evidence_types})
    dimensions = []
    evidence_counts: dict[str, int] = {}
    for spec in specs:
        observed = tuple(str(x).upper() for x in spec.evidence_types[:1])
        for kind in observed:
            evidence_counts[kind] = 1
        dimensions.append(SimpleNamespace(
            dimension=spec.key,
            title=spec.title,
            state="SUPPORTED",
            support_state="SUPPORTED",
            evidence_refs=observed,
            expected_evidence_refs=tuple(str(x).upper() for x in spec.evidence_types),
            analytic_refs=(),
            verification_refs=(),
            limitations=(),
            decision_impact="MATERIAL",
            reliance_impact="NO_ADDITIONAL_LIMITATION",
            recommendation=None,
            generated_at="2026-10-23T06:00:00+03:00",
        ))
    primary_spec = specs[0]
    finding = {
        "finding_type": f"{claim_type}_TEST_FINDING",
        "title": f"{primary_spec.title} observation",
        "observation": f"A test observation for {primary_spec.title} was materialized.",
        "analytical_signal": "TEST_ONLY",
        "evidence_basis": ["REG-001"],
        "analytical_basis": [],
        "reasoning_basis": [],
        "verification_impact": "TEST_ONLY",
        "trust_impact": "TEST_ONLY",
        "revalidation_impact": "REASSESS IF THE SUPPORTING RECORD CHANGES",
        "materiality": "HIGH",
        "status": "MATERIALIZED",
        "decision_dimension": "UNLINKED_CUSTOM_DIMENSION" if unmatched_dimension else primary_spec.key,
        "decision_impact": "MATERIAL",
        "reliance_impact": "BOUNDED",
        "lineage": {"rule_id": f"TEST.{claim_type}.{primary_spec.key}"},
    }
    return build_claim_evidence_intelligence(
        claim_type=claim_type,
        claim_id=49,
        version_number=2,
        intent=_intent(
            f"Canonical {claim_type.lower()} question?",
            submitted=submitted,
            alignment="REQUIRES_PROFILE_ALIGNMENT" if submitted else "CANONICAL_QUESTION_ONLY",
        ),
        profile=profile,
        dimensions=dimensions,
        findings=[finding],
        strengths=["Test support statement"],
        limitations=["Test limitation statement"],
        observed_risks=["Test risk candidate"],
        observed_controls=["Test control candidate"],
        recommendations=["Review the relevant requirement"],
        revalidation_implications=["Assess the affected prior conclusion if inputs change"],
        relationships=[{
            "source": "CLAIM:49",
            "relationship": "DEPENDS_ON",
            "target": "REG:001",
            "basis": "TEST_ONLY",
            "evidence_basis": ["REG-001"],
        }],
        evidence=SimpleNamespace(evidence_type_counts=evidence_counts),
        evidence_posture={"evidence_type_counts": evidence_counts, "state": "TEST"},
        verification_posture={"state": "LIMITED", "band": "LIMITED"},
        reasoning_posture={"open_conflicts": 0, "status": "TEST"},
        temporal_posture={"current_state": "CURRENT", "revalidation_required": False, "reasons": []},
        temporal_state=temporal_state,
        trust_contribution={"current_state": "LIMITED", "limitations": ["test only"]},
        declared_scope={"period_start": "2026-10-01", "period_end": "2026-10-31"},
        observed_scope=SimpleNamespace(
            period_start="2026-10-21T07:00:00+03:00",
            period_end="2026-10-21T07:45:00+03:00",
            registry_evidence_ids=("REG-001",),
            evidence_types=tuple(all_types),
            generated_at="2026-10-23T06:00:00+03:00",
        ),
        generated_at="2026-10-23T06:00:00+03:00",
    )


def test_all_12_claim_profiles_emit_same_nine_sections_and_link_question() -> None:
    for claim_type in CLAIM_TYPES:
        payload = _build(claim_type)
        assert tuple(payload["sections"].keys()) == tuple(key for key, _ in SECTION_ORDER)
        assert payload["questions"]["canonical_question"] == f"Canonical {claim_type.lower()} question?"
        assert payload["questions"]["submitted_question"] == "Does account A belong to entity X?"
        assert payload["questions"]["alignment_state"] == "REQUIRES_PROFILE_ALIGNMENT"
        assert payload["findings"]
        finding = payload["findings"][0]
        assert finding["claim_ref"] == "CLAIM:49:V2"
        assert finding["effective_question_ref"] in finding["question_refs"]
        assert finding["requirement_ids"]
        assert finding["evidence_basis_detail"]["matched_registry_object_ids"] == ["REG-001"]
        assert payload["quality_checks"]["all_findings_link_to_effective_question"] is True
        assert payload["quality_checks"]["all_findings_link_to_claim_version"] is True
        assert payload["quality_checks"]["all_section_items_link_to_effective_question"] is True
        for section in payload["sections"].values():
            for item in section["items"]:
                assert payload["questions"]["effective_decision_question_ref"] in item.get("question_refs", [])


def test_declared_and_observed_periods_are_kept_separate() -> None:
    payload = _build()
    assert payload["scope"]["declared_period"]["start"] == "2026-10-01"
    assert payload["scope"]["declared_period"]["end"] == "2026-10-31"
    assert payload["scope"]["observed_evidence_period"]["start"] == "2026-10-21T07:00:00+03:00"
    assert payload["scope"]["observed_evidence_period"]["end"] == "2026-10-21T07:45:00+03:00"
    assert payload["scope"]["scope_semantics"] == "DECLARED_SCOPE_AND_OBSERVED_EVIDENCE_SCOPE_ARE_DISTINCT"


def test_temporal_configuration_is_not_misrepresented_as_an_observed_event() -> None:
    payload = _build(temporal_state={"revalidation_reasons": ["ENTITY_CHANGE"], "current_state": "REVALIDATION_REQUIRED"})
    assert payload["revalidation"]["observed_events"] == []
    assert all(x["status"] == "CONFIGURED_NOT_OBSERVED" for x in payload["revalidation"]["configured_triggers"])


def test_only_explicit_temporal_event_records_are_rendered_as_observed() -> None:
    payload = _build(temporal_state={"observed_events": [{"event_id": "EV-1", "event_type": "SOURCE_CHANGED", "occurred_at": "2026-10-22T10:00:00Z"}]})
    assert len(payload["revalidation"]["observed_events"]) == 1
    assert payload["revalidation"]["observed_events"][0]["event_id"] == "EV-1"
    assert payload["revalidation"]["observed_events"][0]["status"] == "OBSERVED_EVENT_EXPLICITLY_SUPPLIED"


def test_unmatched_finding_is_qualified_not_silently_linked_to_a_requirement() -> None:
    payload = _build(unmatched_dimension=True)
    record = payload["findings"][0]
    assert record["requirement_linkage_state"] == "REQUIREMENT_LINKAGE_REQUIRED"
    assert record["requirement_ids"] == []
    assert record["question_refs"]
    assert record["claim_ref"] == "CLAIM:49:V2"
    assert record["five_part_reasoning"]["evaluation_against_claim"]["dimension_state"] == "NOT_LINKED"
    assert "explicit requirement linkage" in record["five_part_reasoning"]["limitation_and_uncertainty"]["traceability_note"]


def test_context_builder_keeps_canonical_submitted_and_effective_questions_distinct() -> None:
    claim = SimpleNamespace(
        specification=SimpleNamespace(
            identity=SimpleNamespace(claim_id=49, version_number=2),
            name="Identity successor",
            institutional_question="Canonical identity question?",
            purpose="Assess identity",
            decision_context="Determine identity and ownership",
            business_context=None,
            scope=SimpleNamespace(period_start="2026-10-01", period_end="2026-10-31"),
            consumers=SimpleNamespace(intended_consumers=(), reliance_class="INSTITUTIONAL", reliance_limitations=(), permitted_use=(), restrictions=()),
            reliability_policy=None,
            materiality_context=None,
        )
    )
    intent, context = ClaimIntelligenceContextBuilder.build(
        claim=claim,
        claim_type="IDENTITY",
        profile=get_claim_intelligence_profile("IDENTITY"),
        evidence=None,
        performance=None,
        analytics=None,
        verification=None,
        evidence_reasoning=None,
        temporal_state=None,
        authoring_contract={"institutional_question": "Does account A belong to legal entity X?"},
        canonical_question="Canonical identity question?",
    )
    assert intent.institutional_question == "Canonical identity question?"
    assert intent.canonical_question == "Canonical identity question?"
    assert intent.canonical_question_source == "GOVERNED_VERSIONED_CLAIM_INTELLIGENCE_PROFILE"
    assert intent.submitted_question == "Does account A belong to legal entity X?"
    assert intent.effective_decision_question == "Does account A belong to legal entity X?"
    assert intent.question_alignment_state == "REQUIRES_PROFILE_ALIGNMENT"
    assert context["question_alignment_state"] == "REQUIRES_PROFILE_ALIGNMENT"


def test_evidence_state_vocabulary_retains_distinct_acquisition_and_mapping_states() -> None:
    expected = {
        "EXPECTED_BUT_NOT_ACQUIRED",
        "ACQUISITION_ATTEMPTED_BUT_FAILED",
        "SOURCE_EXPLICITLY_REPORTED_UNAVAILABLE",
        "ACQUIRED_BUT_NOT_MAPPED",
        "MAPPED_BUT_INELIGIBLE",
        "ACQUIRED_AND_CONFLICTING",
        "ACQUIRED_BUT_INSUFFICIENT",
        "STALE_OR_SUPERSEDED",
    }
    assert expected <= EVIDENCE_STATES


def test_missing_authoring_contract_is_not_reported_as_an_absent_submitted_question() -> None:
    claim = SimpleNamespace(
        specification=SimpleNamespace(
            identity=SimpleNamespace(claim_id=49, version_number=2),
            name="Identity successor",
            institutional_question="Canonical identity question?",
            purpose="Assess identity",
            decision_context="Determine identity and ownership",
            business_context=None,
            scope=SimpleNamespace(period_start="2026-10-01", period_end="2026-10-31"),
            consumers=SimpleNamespace(intended_consumers=(), reliance_class="INSTITUTIONAL", reliance_limitations=(), permitted_use=(), restrictions=()),
            reliability_policy=None,
            materiality_context=None,
        )
    )
    intent, context = ClaimIntelligenceContextBuilder.build(
        claim=claim,
        claim_type="IDENTITY",
        profile=get_claim_intelligence_profile("IDENTITY"),
        evidence=None,
        performance=None,
        analytics=None,
        verification=None,
        evidence_reasoning=None,
        temporal_state=None,
        authoring_contract={"_authoring_contract_read_status": "READ_FAILED"},
        canonical_question="Canonical identity question?",
    )
    assert intent.submitted_question is None
    assert intent.effective_decision_question == "Canonical identity question?"
    assert intent.question_alignment_state == "AUTHORING_CONTRACT_READ_FAILED"
    assert intent.authoring_contract_status == "READ_FAILED"
    assert context["question_alignment_state"] == "AUTHORING_CONTRACT_READ_FAILED"


def test_every_claim_profile_owns_a_distinct_governed_canonical_question() -> None:
    questions = []
    for claim_type in CLAIM_TYPES:
        profile = get_claim_intelligence_profile(claim_type)
        question = profile.contract.canonical_question
        assert question and question.endswith("?")
        assert question == profile.canonical_question
        questions.append(question)
    assert len(set(questions)) == len(CLAIM_TYPES)
