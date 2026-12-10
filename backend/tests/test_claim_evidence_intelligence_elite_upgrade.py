from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from app.services.claim_operations_v2.claim_evidence_intelligence import build_claim_evidence_intelligence


def _profile() -> Any:
    dimensions = (
        SimpleNamespace(
            key="ENTITY_IDENTITY", title="Entity identity", intent_terms=("entity", "identity"),
            evidence_types=("USER", "BROKER"), core=True, materiality_weight="HIGH",
            description="Establish entity identity within the declared scope.",
        ),
        SimpleNamespace(
            key="ACCOUNT_OWNERSHIP", title="Account ownership", intent_terms=("account", "ownership"),
            evidence_types=("ACCOUNT", "BROKER"), core=True, materiality_weight="HIGH",
            description="Establish the account-to-entity ownership relationship.",
        ),
    )
    return SimpleNamespace(contract=SimpleNamespace(
        contract_version="5.0-test", decision_dimensions=dimensions,
        analytics_families=(), finding_signals=(), revalidation_triggers=("OWNER_CHANGE",),
        relationship_families=("ENTITY_ACCOUNT",),
    ))


def _build(*, alignment: str = "ALIGNED", verification_band: str = "LIMITED") -> dict[str, Any]:
    profile = _profile()
    intent = SimpleNamespace(
        canonical_question="Does evidence establish identity and account ownership?",
        submitted_question="Does account A belong to entity X?",
        effective_decision_question="Does account A belong to entity X?",
        question_alignment_state=alignment,
        authoring_contract_status="AVAILABLE",
        purpose="Assess identity and ownership", decision_supported="Identity reliance decision", business_context=None,
    )
    dimensions = (
        SimpleNamespace(dimension="ENTITY_IDENTITY", title="Entity identity", state="SUPPORTED", support_state="SUPPORTED",
                        evidence_refs=("USER",), expected_evidence_refs=("USER", "BROKER"), analytic_refs=(), verification_refs=(),
                        limitations=(), recommendation=None, decision_impact="MATERIAL", reliance_impact="BOUNDED"),
        SimpleNamespace(dimension="ACCOUNT_OWNERSHIP", title="Account ownership", state="SUPPORTED_WITH_LIMITATIONS", support_state="SUPPORTED_WITH_LIMITATIONS",
                        evidence_refs=("ACCOUNT",), expected_evidence_refs=("ACCOUNT", "BROKER"), analytic_refs=(), verification_refs=(),
                        limitations=("Broker ownership link is not represented in the mapped population.",),
                        recommendation="Obtain qualifying broker-to-account evidence.", decision_impact="MATERIAL", reliance_impact="LIMITED"),
    )
    return build_claim_evidence_intelligence(
        claim_type="IDENTITY", claim_id=50, version_number=1,
        intent=intent, profile=profile, dimensions=dimensions,
        findings=({
            "finding_type": "IDENTITY_OWNERSHIP_LIMITATION", "title": "Account ownership", "observation": "The mapped population contains account evidence but no broker relationship record.",
            "evidence_basis": ["REG-1"], "decision_dimension": "ACCOUNT_OWNERSHIP", "materiality": "HIGH",
            "status": "MATERIALIZED", "recommendation": "Obtain qualifying broker-to-account evidence.",
            "lineage": {"rule_id": "TEST.IDENTITY.ACCOUNT_OWNERSHIP"},
        },),
        strengths=(), limitations=(), observed_risks=(), observed_controls=(), recommendations=(),
        revalidation_implications=(), relationships=(
            {"source": "ENTITY-X", "relationship": "OWNS", "target": "ACCOUNT-A", "basis": "TEST", "evidence_basis": ["REG-1"]},
            {"source": "ENTITY-X", "relationship": "OWNS", "target": "BROKER-A", "basis": "TEST", "evidence_basis": ["UNMATCHED"]},
        ),
        evidence=SimpleNamespace(evidence_type_counts={"USER": 1, "ACCOUNT": 1}),
        evidence_posture={"evidence_type_counts": {"USER": 1, "ACCOUNT": 1}, "state": "TEST"},
        verification_posture={"state": "LIMITED", "band": verification_band},
        reasoning_posture={"open_conflicts": 0},
        temporal_posture={"current_state": "CURRENT", "revalidation_required": False, "reasons": ()},
        temporal_state=None, trust_contribution={"current_state": "LIMITED"},
        declared_scope={"period_start": "2026-10-01", "period_end": "2026-10-31"},
        observed_scope=SimpleNamespace(period_start="2026-10-21T00:00:00Z", period_end="2026-10-21T01:00:00Z",
                                       registry_evidence_ids=("REG-1",), evidence_types=("USER", "ACCOUNT"), generated_at="2026-10-23T10:00:00Z"),
        generated_at="2026-10-23T10:00:00Z",
    )


def test_decision_summary_is_bounded_and_exposes_coverage_reconciliation() -> None:
    payload = _build()
    summary = payload["decision_summary"]
    assert summary["state"] == "LIMITED_RELIANCE"
    assert summary["applicable_requirement_count"] == 2
    assert summary["requirements_with_missing_expected_classes"] == 2
    assert summary["supported_state_coverage_reconciliation_count"] == 1
    assert summary["historical_snapshot_mutation"] is False
    assert "not independently certify the entire claim" in summary["summary"].lower()


def test_identical_root_cause_limitations_are_grouped_but_keep_requirement_lineage() -> None:
    payload = _build()
    items = payload["sections"]["weaknesses_limitations"]["items"]
    shared = [item for item in items if item.get("status") == "GROUPED_SHARED_LIMITATION"]
    assert len(shared) == 1
    assert set(shared[0]["requirement_ids"]) == {"CIL.IDENTITY.ENTITY_IDENTITY", "CIL.IDENTITY.ACCOUNT_OWNERSHIP"}
    assert set(shared[0]["missing_expected_classes"]) == {"BROKER"}
    assert len(shared[0]["affected_requirements"]) == 2


def test_section_contracts_separate_configured_triggers_from_observed_events() -> None:
    payload = _build()
    assert payload["sections"]["revalidation_triggers"]["items"][0]["status"] == "CONFIGURED_NOT_OBSERVED"
    assert payload["revalidation"]["observed_events"] == []
    assert payload["sections"]["relationship_dependencies"]["evidence_backed_edge_count"] == 1
    assert payload["sections"]["relationship_dependencies"]["unresolved_candidate_edge_count"] == 1


def test_pending_alignment_prevents_final_claim_certification_language() -> None:
    payload = _build(alignment="REQUIRES_PROFILE_ALIGNMENT")
    assert payload["decision_summary"]["state"] == "PROVISIONAL_PROFILE_ALIGNMENT_REQUIRED"
    assert "profile alignment" in payload["decision_summary"]["summary"].lower()
    assert payload["quality_checks"]["historical_snapshot_mutation"] is False
