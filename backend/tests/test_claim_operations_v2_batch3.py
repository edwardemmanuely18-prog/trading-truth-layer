from app.services.claim_operations_v2 import (
    ClaimLifecycle,
    ClaimOperationsEngine,
    ClaimOperationsService,
    ClaimScope,
    ClaimType,
    EvidenceState,
    SufficiencyOutcome,
)
from app.services.claim_operations_v2.claim_context import (
    ClaimContextBuilder,
    evaluate_evidence_readiness,
    validate_claim_context,
)


def test_all_claim_types_have_establishment_contract():
    builder = ClaimContextBuilder()

    for claim_type in ClaimType:
        context = builder.build(
            claim_type=claim_type,
            scope=ClaimScope(),
        )
        validate_claim_context(context)

        if claim_type is ClaimType.GOVERNANCE:
            # Governance audit_event is conditionally required only when a
            # genuinely source-originated event has verified semantics. It is
            # not an unconditional lifecycle prerequisite.
            conditional = context.evidence_requirements.conditional_required_requirements
            assert any(
                item.evidence_type == "audit_event"
                for item in conditional
            )
            assert context.sufficiency_rules.minimum_required_items == 0
        else:
            assert context.sufficiency_rules.minimum_required_items >= 1
        assert (
            0.0
            < context.sufficiency_rules.minimum_required_coverage_ratio
            <= 1.0
        )
        assert context.verification_method.engine == "TVS_V2"


def test_financial_claim_has_revalidation_and_reconciliation_policy():
    context = ClaimContextBuilder().build(
        claim_type=ClaimType.FINANCIAL
    )

    assert context.sufficiency_rules.require_reconciliation is True
    assert context.freshness_revalidation.change_sensitive is True
    assert context.freshness_revalidation.event_triggers
    assert context.verification_method.required_reconciliations


def test_risk_materiality_is_claim_specific():
    context = ClaimContextBuilder().build(
        claim_type=ClaimType.RISK
    )

    assert (
        "drawdown"
        in context.materiality_context.materiality_basis
    )
    assert (
        context.materiality_context.threshold_policy
        == "CLAIM_SPECIFIC"
    )


def test_complete_evidence_can_be_sufficient():
    context = ClaimContextBuilder().build(
        claim_type=ClaimType.IDENTITY
    )

    result = evaluate_evidence_readiness(
        context,
        evidence_state=EvidenceState.AVAILABLE,
        coverage_ratio=1.0,
        independent_source_count=1,
        authority_established=True,
        reconciled=True,
    )

    assert (
        result["sufficiency"]
        is SufficiencyOutcome.SUFFICIENT
    )
    assert result["blocking_reasons"] == ()


def test_missing_coverage_blocks_establishment():
    context = ClaimContextBuilder().build(
        claim_type=ClaimType.FINANCIAL
    )

    result = evaluate_evidence_readiness(
        context,
        evidence_state=EvidenceState.PARTIAL,
        coverage_ratio=0.75,
        independent_source_count=1,
        authority_established=True,
        reconciled=True,
    )

    assert (
        result["sufficiency"]
        is SufficiencyOutcome.INSUFFICIENT
    )
    assert (
        "required_evidence_coverage_below_threshold"
        in result["blocking_reasons"]
    )


def test_conflict_is_inconclusive_and_blocks_establishment():
    context = ClaimContextBuilder().build(
        claim_type=ClaimType.TRADING
    )

    result = evaluate_evidence_readiness(
        context,
        evidence_state=EvidenceState.CONFLICT,
        coverage_ratio=1.0,
        independent_source_count=2,
        authority_established=True,
        reconciled=False,
        conflicts_present=True,
    )

    assert (
        result["sufficiency"]
        is SufficiencyOutcome.INCONCLUSIVE
    )
    assert (
        "unresolved_evidence_conflict"
        in result["blocking_reasons"]
    )


def test_unknown_required_evidence_is_not_silent_absence():
    context = ClaimContextBuilder().build(
        claim_type=ClaimType.IDENTITY
    )

    result = evaluate_evidence_readiness(
        context,
        evidence_state=EvidenceState.UNKNOWN,
        coverage_ratio=1.0,
        independent_source_count=1,
        authority_established=True,
        reconciled=True,
        unknown_required=True,
    )

    assert (
        result["sufficiency"]
        is SufficiencyOutcome.INCONCLUSIVE
    )


def test_claim_specification_persists_establishment_contract():
    engine = ClaimOperationsEngine()

    specification = engine.build_specification(
        workspace_id=1,
        claim_type=ClaimType.RISK,
        name="Risk Claim",
    )

    assert specification.sufficiency_rules is not None
    assert specification.materiality_context is not None
    assert specification.freshness_revalidation is not None
    assert specification.verification_method is not None


def test_service_boundary_remains_thin():
    service = ClaimOperationsService()
    assert service.engine is not None


def test_lifecycle_remains_unchanged():
    engine = ClaimOperationsEngine()

    specification = engine.build_specification(
        workspace_id=1,
        claim_type=ClaimType.TRADING,
        name="Trading Claim",
    )

    claim = engine.create_claim(
        specification
    ).claim

    verified = engine.transition(
        claim,
        ClaimLifecycle.VERIFIED,
    ).claim

    assert verified.lifecycle.visibility.value == "PRIVATE"
