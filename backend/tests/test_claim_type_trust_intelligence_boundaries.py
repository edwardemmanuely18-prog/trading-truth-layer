from __future__ import annotations

from types import SimpleNamespace

from app.services.claim_operations_v2.claim_intelligence_engine import ClaimIntelligenceEngine
from app.services.claim_operations_v2.claim_intelligence_profiles import (
    PROFILES,
    get_claim_intelligence_profile,
)
from app.services.claim_operations_v2.claim_intelligence_contract import (
    ClaimIntent,
    DecisionDimensionAssessment,
)
from app.services.claim_operations_v2.claim_intelligence_rules import ClaimIntelligenceRules
from app.services.claim_operations_v2.trust_intelligence_claim_engine import (
    TrustIntelligenceClaimEngine,
)


_TPS_TYPES = {"TRADING", "RISK", "FINANCIAL"}


def _state() -> dict[str, object]:
    return {
        "evidence_objects": 56,
        "evidence_classes": 9,
        "evidence_class_coverage_ratio": 0.75,
        "required_evidence_coverage_ratio": 0.8,
        "performance_available": True,
        "trade_count": 250,
        "net_profit": 1200.0,
        "profit_factor": 1.3,
        "execution_count": 140,
        "order_count": 150,
        "order_execution_conversion": 0.93,
        "execution_trade_conversion": 0.56,
        "verification_band": "LIMITED",
        "verification_state": "LIMITED_OR_CONDITIONAL",
        "observed_source_count": 3,
        "eligible_objects": 56,
        "eligible_evidence_type_counts": {"USER": 4, "ACCOUNT_IDENTITY": 12, "OWNERSHIP_RECORD": 2},
        "observed_scope_counts": {"entities": 1, "accounts": 2, "members": 1, "asset_classes": 1, "symbols": 3},
        "source_metric_summary": {
            "source_metric_records": 495,
            "eligible_supporting": 0,
            "unmapped_candidates": 112,
            "mapped_but_excluded": 383,
        },
        "verification_components": {
            "evidence": {"score": 6, "maximum": 30},
            "integrity": {"score": 6, "maximum": 18},
            "governance": {"score": 2.4, "maximum": 12},
        },
        "unresolved_conflicts": 2,
    }


def test_identity_synthesis_never_invents_tps_or_execution_drivers() -> None:
    result = TrustIntelligenceClaimEngine.synthesize_claim(
        claim_type="IDENTITY",
        claim_id=49,
        version_number=1,
        current_state=_state(),
    )

    assert all("TPS trade" not in driver for driver in result.trust_drivers)
    assert all("Execution representation" not in driver for driver in result.trust_drivers)
    assert all("TPS" not in dependency for dependency in result.dependencies)
    assert result.elite_relationships == get_claim_intelligence_profile("IDENTITY").elite_relationships
    assert any("495 source-reported metric" in driver for driver in result.trust_drivers)
    assert any("Evidence 6/30" in driver for driver in result.trust_drivers)
    assert any("members 1" in driver.lower() for driver in result.trust_drivers)
    assert any("Revalidate after material ownership change" in trigger for trigger in result.revalidation_triggers)


def test_tps_performance_is_limited_to_canonical_tps_claim_types() -> None:
    for claim_type in PROFILES:
        if claim_type in _TPS_TYPES or claim_type == "TRUST_INTELLIGENCE":
            continue
        result = TrustIntelligenceClaimEngine.synthesize_claim(
            claim_type=claim_type,
            claim_id=99,
            version_number=1,
            current_state=_state(),
        )
        assert all("TPS trade" not in driver for driver in result.trust_drivers), claim_type
        assert all("Execution representation" not in driver for driver in result.trust_drivers), claim_type
        assert all("TPS" not in dependency for dependency in result.dependencies), claim_type
        assert result.elite_relationships == get_claim_intelligence_profile(claim_type).elite_relationships


def test_trading_synthesis_retains_tps_specific_state() -> None:
    result = TrustIntelligenceClaimEngine.synthesize_claim(
        claim_type="TRADING",
        claim_id=100,
        version_number=1,
        current_state=_state(),
    )

    assert any("TPS trade population = 250" in driver for driver in result.trust_drivers)
    assert any("Execution representation" in driver for driver in result.trust_drivers)
    assert any("TPS claim-specific performance state" == dependency for dependency in result.dependencies)



def test_claim_intelligence_drivers_are_status_labeled_from_materialized_basis() -> None:
    unsupported = SimpleNamespace(
        dimension="IDENTITY_CONTINUITY",
        title="Identity continuity",
        description="Reconcile subject and account identity",
        state="NOT_SUPPORTED",
        evidence_refs=(),
        analytic_refs=(),
    )
    no_basis = ClaimIntelligenceEngine._status_labeled_trust_drivers(
        ("identity_continuity",),
        (unsupported,),
        {"open_conflicts": 0},
    )
    assert len(no_basis) == 1
    assert "NOT OBSERVED" in no_basis[0]
    assert "no matching claim-scoped evidence" in no_basis[0]

    supported = SimpleNamespace(
        dimension="IDENTITY_CONTINUITY",
        title="Identity continuity",
        description="Reconcile subject and account identity",
        state="SUPPORTED",
        evidence_refs=("ACCOUNT", "AUTHENTICATION"),
        analytic_refs=("identity_consistency",),
    )
    with_basis = ClaimIntelligenceEngine._status_labeled_trust_drivers(
        ("identity_continuity",),
        (supported,),
        {"open_conflicts": 0},
    )
    assert "SUPPORTED" in with_basis[0]
    assert "ACCOUNT" in with_basis[0]


def test_configured_revalidation_trigger_does_not_claim_event_occurred() -> None:
    configured = ClaimIntelligenceEngine._status_labeled_revalidation_triggers(
        ("ownership_change",),
        {"revalidation_required": False, "current_state": "CURRENT", "reasons": []},
    )
    assert len(configured) == 1
    assert "CONFIGURED CONDITION" in configured[0]
    assert "occurrence is not established" in configured[0]

    required = ClaimIntelligenceEngine._status_labeled_revalidation_triggers(
        ("ownership_change",),
        {"revalidation_required": True, "current_state": "STALE", "reasons": ["identity evidence changed"]},
    )
    assert "REVALIDATION REQUIRED" in required[0]
    assert "identity evidence changed" in required[0]
    assert "trigger event itself is not inferred" in required[0]



def test_nontrading_findings_are_claim_specific_and_missing_support_is_not_an_observed_risk() -> None:
    dimension = DecisionDimensionAssessment(
        dimension="GOVERNANCE_CONTINUITY",
        title="Governance continuity",
        description="Evidence continuity for governance records",
        state="NOT_SUPPORTED",
        support_state="NOT_SUPPORTED",
        decision_impact="MATERIAL",
        reliance_impact="CONSTRAINED",
        materiality="MATERIAL",
        interpretation="Coverage cannot be established from the current snapshot.",
        observation="No claim-scoped board or governance continuity record was observed.",
        evidence_refs=(),
        expected_evidence_refs=("BOARD_RECORD", "APPROVAL"),
        analytic_refs=(),
        limitations=("Board-record coverage not established",),
    )
    intent = ClaimIntent(
        claim_name="Governance continuity test",
        claim_type="GOVERNANCE",
        institutional_question="Who is accountable for governance decisions?",
        purpose="Test claim-specific finding language.",
        decision_supported="Determine whether evidence supports governance continuity.",
        business_context=None,
        intended_consumers=("AUDITORS",),
        reliance_class="NONE",
        reliance_limitations=(),
        permitted_use=(),
        scope={},
        scope_summary="Test scope",
        restrictions=(),
        materiality_level="MATERIAL",
        materiality_dimensions=("GOVERNANCE_CONTINUITY",),
        freshness_policy={},
    )
    profile = SimpleNamespace(
        claim_type="GOVERNANCE",
        contract=SimpleNamespace(contract_version="TEST"),
    )
    result = ClaimIntelligenceRules.build_findings(
        intent=intent,
        dimensions=(dimension,),
        analytical_interpretations=(),
        evidence={"evidence_type_counts": {"BOARD_RECORD": 0, "APPROVAL": 0}},
        performance=None,
        analytics=None,
        verification={"verification_state": "INCONCLUSIVE", "verification_band": "LIMITED"},
        reasoning=None,
        temporal=None,
        profile=profile,
        claim_id=49,
        version_number=1,
        generated_at="2026-10-23T00:00:00Z",
    )
    _findings, _strengths, limitations, risks, _controls, _recommendations, _revalidation, _signals = result

    assert any("Governance evidence limitation — Governance continuity" in item for item in limitations)
    assert any("Expected-class counts: BOARD_RECORD=0, APPROVAL=0" in item for item in limitations)
    assert not any("Observed governance conflict" in item for item in risks)
    assert not any("confirmed operational event" in item for item in risks)
