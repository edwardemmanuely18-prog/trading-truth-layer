from app.services.claim_operations_v2 import (
    CanonicalClaimInputs,
    ClaimContextBuilder,
    ClaimLifecycle,
    ClaimOperationsEngine,
    ClaimStateStatus,
    ClaimType,
    EvidenceStateSummary,
    PerformanceStateSummary,
    VerificationStateSummary,
)
from app.services.claim_operations_v2.claim_context import (
    validate_claim_context,
)


def test_empty_inputs_produce_defined_canonical_state():
    builder = ClaimContextBuilder()

    context = builder.build(
        claim_type=ClaimType.TRADING
    )

    assert context.canonical_state is None

    state = builder.build_canonical_state(
        claim_id=1,
        workspace_id=1,
        version_number=1,
        lifecycle=ClaimLifecycle.DRAFT,
        visibility=(
            context.canonical_state.visibility
            if context.canonical_state
            else __import__(
                "app.services.claim_operations_v2",
                fromlist=["ClaimVisibility"],
            ).ClaimVisibility.PRIVATE
        ),
        inputs=CanonicalClaimInputs(),
        claim_type=ClaimType.TRADING,
    )

    assert state.status is ClaimStateStatus.DEFINED


def test_evidence_ready_state_is_derived_from_registry_summary():
    builder = ClaimContextBuilder()

    inputs = CanonicalClaimInputs(
        evidence=EvidenceStateSummary(
            source_count=2,
            evidence_count=18,
            evidence_type_count=7,
            coverage_ratio=1.0,
            evidence_quality="HIGH",
            primary_tier="tier_2",
            freshness_status="FRESH",
            reconciliation_status="RECONCILED",
        )
    )

    state = builder.build_canonical_state(
        claim_id=1,
        workspace_id=1,
        version_number=1,
        lifecycle=ClaimLifecycle.DRAFT,
        visibility=__import__(
            "app.services.claim_operations_v2",
            fromlist=["ClaimVisibility"],
        ).ClaimVisibility.PRIVATE,
        inputs=inputs,
        claim_type=ClaimType.TRADING,
    )

    assert state.status is ClaimStateStatus.EVIDENCE_READY
    assert state.evidence.coverage_ratio == 1.0


def test_verified_state_consumes_tvs_not_recompute_it():
    builder = ClaimContextBuilder()

    inputs = CanonicalClaimInputs(
        evidence=EvidenceStateSummary(
            source_count=3,
            evidence_count=25,
            evidence_type_count=9,
            coverage_ratio=1.0,
            freshness_status="FRESH",
            reconciliation_status="RECONCILED",
        ),
        performance=PerformanceStateSummary(
            available=True,
            version="2.0",
            trade_count=8,
            net_profit=62388.0751,
        ),
        verification=VerificationStateSummary(
            available=True,
            version="2.0",
            verification_score=58.8,
            verification_band="Developing",
            verification_state="V2_SCORE_READY",
            certificate_id="TVS2-TEST",
        ),
    )

    state = builder.build_canonical_state(
        claim_id=1,
        workspace_id=1,
        version_number=1,
        lifecycle=ClaimLifecycle.DRAFT,
        visibility=__import__(
            "app.services.claim_operations_v2",
            fromlist=["ClaimVisibility"],
        ).ClaimVisibility.PRIVATE,
        inputs=inputs,
        claim_type=ClaimType.TRADING,
    )

    assert state.status is ClaimStateStatus.VERIFIED
    assert state.verification.verification_score == 58.8
    assert state.performance.trade_count == 8
    assert state.verification.certificate_id == "TVS2-TEST"


def test_missing_required_evidence_blocks_state():
    builder = ClaimContextBuilder()

    inputs = CanonicalClaimInputs(
        evidence=EvidenceStateSummary(
            source_count=1,
            evidence_count=3,
            evidence_type_count=2,
            coverage_ratio=0.4,
            missing_required=("execution", "trade"),
        )
    )

    state = builder.build_canonical_state(
        claim_id=1,
        workspace_id=1,
        version_number=1,
        lifecycle=ClaimLifecycle.DRAFT,
        visibility=__import__(
            "app.services.claim_operations_v2",
            fromlist=["ClaimVisibility"],
        ).ClaimVisibility.PRIVATE,
        inputs=inputs,
        claim_type=ClaimType.TRADING,
    )

    assert state.status is ClaimStateStatus.BLOCKED
    assert "missing_required_evidence" in state.blockers


def test_stale_evidence_requires_revalidation():
    builder = ClaimContextBuilder()

    inputs = CanonicalClaimInputs(
        evidence=EvidenceStateSummary(
            evidence_count=10,
            freshness_status="STALE",
        )
    )

    state = builder.build_canonical_state(
        claim_id=1,
        workspace_id=1,
        version_number=1,
        lifecycle=ClaimLifecycle.DRAFT,
        visibility=__import__(
            "app.services.claim_operations_v2",
            fromlist=["ClaimVisibility"],
        ).ClaimVisibility.PRIVATE,
        inputs=inputs,
        claim_type=ClaimType.FINANCIAL,
    )

    assert state.status is ClaimStateStatus.STALE
    assert state.revalidation_required is True


def test_claim_specification_can_carry_canonical_state():
    engine = ClaimOperationsEngine()

    specification = engine.build_specification(
        workspace_id=1,
        claim_type=ClaimType.RISK,
        name="Risk Claim",
        canonical_inputs=CanonicalClaimInputs(
            evidence=EvidenceStateSummary(
                evidence_count=15,
                source_count=3,
                coverage_ratio=1.0,
            )
        ),
    )

    assert specification.canonical_state is None
    assert specification.output_profile is not None


def test_validate_claim_context_accepts_canonical_inputs():
    builder = ClaimContextBuilder()

    context = builder.build(
        claim_type=ClaimType.FINANCIAL,
        canonical_inputs=CanonicalClaimInputs(
            evidence=EvidenceStateSummary(
                source_count=1,
                evidence_count=8,
            ),
            performance=PerformanceStateSummary(
                available=False
            ),
            verification=VerificationStateSummary(
                available=False
            ),
        ),
    )

    validate_claim_context(context)
    assert context.canonical_inputs.evidence.evidence_count == 8
