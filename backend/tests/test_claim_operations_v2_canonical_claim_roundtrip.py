from app.services.claim_operations_v2 import ClaimOperationsEngine, ClaimType
from app.services.claim_operations_v2.claim_service import (
    _canonical_from_json,
    _canonical_to_json,
)
from app.services.claim_operations_v2.models import (
    CanonicalClaim,
    EvidenceRequirementProfile,
)


def test_complete_canonical_trading_claim_round_trip_preserves_both_types():
    engine = ClaimOperationsEngine()

    specification = engine.build_specification(
        workspace_id=1,
        claim_type=ClaimType.TRADING,
        name="Canonical Trading Round Trip",
    )
    original = engine.create_claim(specification).claim

    assert original.specification.claim_type is ClaimType.TRADING
    assert isinstance(
        original.specification.evidence_requirements,
        EvidenceRequirementProfile,
    )
    assert (
        original.specification.evidence_requirements.claim_type
        is ClaimType.TRADING
    )

    payload = _canonical_to_json(original)
    restored = _canonical_from_json(payload)

    assert isinstance(restored, CanonicalClaim)
    assert restored.specification.claim_type is ClaimType.TRADING

    profile = restored.specification.evidence_requirements
    assert isinstance(profile, EvidenceRequirementProfile)
    assert profile.claim_type is ClaimType.TRADING

    assert profile.requirements == (
        original.specification.evidence_requirements.requirements
    )
