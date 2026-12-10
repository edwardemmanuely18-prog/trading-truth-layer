from app.services.claim_operations_v2 import (
    CanonicalClaimInputs,
    ClaimOperationsEngine,
    ClaimType,
    EvidenceStateSummary,
    PerformanceStateSummary,
    VerificationStateSummary,
)


def test_batch6_public_package_exports_canonical_state_inputs():
    inputs = CanonicalClaimInputs(
        evidence=EvidenceStateSummary(evidence_count=1),
        performance=PerformanceStateSummary(available=False),
        verification=VerificationStateSummary(available=False),
    )

    assert inputs.evidence.evidence_count == 1
    assert ClaimOperationsEngine is not None
    assert ClaimType.TRADING.value == "TRADING"
