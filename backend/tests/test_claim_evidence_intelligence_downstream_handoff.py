from __future__ import annotations

from typing import Any
from types import SimpleNamespace

import pytest

from app.services.claim_operations_v2.claim_evidence_intelligence import (
    merge_downstream_claim_finding_candidates,
)
from app.services.claim_operations_v2.downstream_materialization import (
    DownstreamMaterializationService,
)
from app.services.claim_operations_v2.claim_intelligence_engine import ClaimIntelligenceEngine


def _base_cei() -> dict[str, Any]:
    section_keys = (
        "key_findings", "strengths", "evidence_timeline", "weaknesses_limitations",
        "observed_controls", "observed_risks", "trust_drivers", "revalidation_impact",
        "revalidation_triggers", "relationship_dependencies",
    )
    empty_explanations = {
        "observed_controls": "No control observation met the current evidence-linkage threshold.",
        "observed_risks": "No adverse signal met the current evidence and classification threshold.",
        "strengths": "No requirement met the current support gate.",
        "trust_drivers": "No dimension-level driver met the current evidence, verification and conflict guards.",
    }
    return {
        "schema_version": "1.8.0",
        "composite_snapshot_id": "SNAPSHOT-57-V1",
        "materialized_at": "2026-11-02T19:30:00Z",
        "claim": {"claim_ref": "CLAIM:57:V1", "claim_id": 57, "version_number": 1, "claim_type": "TRANSPARENCY"},
        "questions": {
            "canonical_question_ref": "CLAIM:57:V1:QUESTION:CANONICAL",
            "submitted_question_ref": None,
            "effective_decision_question_ref": "CLAIM:57:V1:QUESTION:EFFECTIVE",
        },
        "requirement_assessments": [
            {"requirement_id": "CIL.TRANSPARENCY.TRACEABILITY", "dimension_key": "TRACEABILITY", "title": "Evidence traceability", "assessment_state": "SUPPORTED_WITH_LIMITATIONS"}
        ],
        "sections": {
            key: {
                "section_key": key,
                "title": key,
                "state": "NO_QUALIFYING_ITEMS",
                "item_count": 0,
                "items": [],
                "empty_state_explanation": empty_explanations.get(key),
                "summary": {"item_count": 0, "status_counts": {}},
            }
            for key in section_keys
        },
        "quality_checks": {},
    }


def test_downstream_risk_and_control_outputs_are_visible_only_as_review_candidates() -> None:
    base = _base_cei()
    merged = merge_downstream_claim_finding_candidates(
        base,
        observed_risks=("An unresolved source conflict was identified.",),
        observed_controls=("Traceability and disclosure-supporting records are present in the claim scope.",),
    )

    risk = merged["sections"]["observed_risks"]["items"][0]
    assert risk["status"] == "RISK_SIGNAL_LINEAGE_REVIEW_REQUIRED"
    assert risk["requirement_ids"] == []
    assert risk["matched_registry_object_ids"] == []
    assert risk["risk_assurance"] == "UNVERIFIED_NARRATIVE_SIGNAL"
    assert risk["finding_contract"]["evidence_basis"]["matched_registry_object_ids"] == []

    control = merged["sections"]["observed_controls"]["items"][0]
    assert control["status"] == "CONTROL_EVIDENCE_LINKAGE_REVIEW_REQUIRED"
    assert control["requirement_ids"] == []
    assert control["matched_registry_object_ids"] == []
    assert control["control_assurance"]["design"] == "NOT_DETERMINED_FROM_CURRENT_PROJECTION"
    assert control["control_assurance"]["effectiveness"] == "NOT_DETERMINED_FROM_CURRENT_PROJECTION"

    assert merged["sections"]["observed_risks"]["item_count"] == 1
    assert merged["sections"]["observed_controls"]["item_count"] == 1
    assert merged["sections"]["observed_risks"]["empty_state_explanation"] is None
    assert merged["sections"]["observed_controls"]["empty_state_explanation"] is None
    assert merged["sections"]["strengths"]["item_count"] == 0
    assert merged["sections"]["trust_drivers"]["item_count"] == 0
    assert merged["quality_checks"]["downstream_candidates_are_not_proven_events_or_controls"] is True
    assert merged["quality_checks"]["all_section_items_have_material_finding_contract"] is True
    assert merged["quality_checks"]["section_item_count_contract_mismatches"] == 0
    assert base["sections"]["observed_risks"]["item_count"] == 0


def test_downstream_candidate_merge_is_idempotent_and_does_not_duplicate_existing_cil_items() -> None:
    base = _base_cei()
    text = "An unresolved source conflict was identified."
    once = merge_downstream_claim_finding_candidates(base, observed_risks=(text,))
    twice = merge_downstream_claim_finding_candidates(once, observed_risks=(text, text))
    items = twice["sections"]["observed_risks"]["items"]
    assert len(items) == 1
    assert twice["sections"]["observed_risks"]["item_count"] == 1


def test_downstream_service_refreshes_cei_after_claim_findings_are_materialized(monkeypatch: pytest.MonkeyPatch) -> None:
    base = _base_cei()
    composed = {
        "claim_evidence_intelligence": base,
        "observed_risks": (),
        "observed_controls": (),
        "strengths": (),
    }
    monkeypatch.setattr(ClaimIntelligenceEngine, "compose", staticmethod(lambda **kwargs: dict(composed)))

    service = DownstreamMaterializationService()
    final_findings = SimpleNamespace(
        observed_risks=("A downstream risk candidate requires reconciliation.",),
        observed_controls=("Traceability support records are present.",),
    )
    service._findings = lambda **kwargs: final_findings  # type: ignore[method-assign]
    # Keep the mocks aligned with the production domain-state contracts:
    # these four methods return typed states exposing materialization_status.
    materialized_domain = SimpleNamespace(materialization_status="MATERIALIZED")
    service._governance = lambda **kwargs: materialized_domain  # type: ignore[method-assign]
    service._relationships = lambda **kwargs: materialized_domain  # type: ignore[method-assign]
    service._public_trust = lambda **kwargs: materialized_domain  # type: ignore[method-assign]
    service._governance_history = lambda **kwargs: materialized_domain  # type: ignore[method-assign]
    service._trust_intelligence = lambda **kwargs: {}  # type: ignore[method-assign]

    result = service.materialize(
        claim={},
        evidence=object(),
        performance=object(),
        verification=object(),
        analytics=object(),
        observed_scope=object(),
        governance_metadata={},
        snapshot_id="SNAPSHOT-57-V1",
        generated_at="2026-11-02T19:30:00Z",
    )

    cei = result.claim_intelligence["claim_evidence_intelligence"]
    assert cei["sections"]["observed_risks"]["item_count"] == 1
    assert cei["sections"]["observed_controls"]["item_count"] == 1
    assert result.claim_intelligence["observed_risks"] == final_findings.observed_risks
    assert result.claim_intelligence["observed_controls"] == final_findings.observed_controls
    assert cei["sections"]["trust_drivers"]["item_count"] == 0
