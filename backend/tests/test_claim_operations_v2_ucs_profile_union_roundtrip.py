import types
from typing import get_origin, get_type_hints

from app.services.claim_operations_v2.claim_service import (
    _canonical_to_json,
    _json_to_type,
)
from app.services.claim_operations_v2.models import (
    ClaimSpecification,
    ClaimType,
    EvidenceRequirementProfile,
)


def test_actual_ucs_profile_round_trip_preserves_trading_claim_type():
    profile = EvidenceRequirementProfile(
        claim_type=ClaimType.TRADING,
        requirements=(),
    )

    payload = _canonical_to_json(profile)
    annotation = get_type_hints(ClaimSpecification)["evidence_requirements"]

    assert get_origin(annotation) is types.UnionType

    restored = _json_to_type(payload, annotation)

    assert isinstance(restored, EvidenceRequirementProfile)
    assert restored.claim_type is ClaimType.TRADING
    assert restored.requirements == ()


def test_actual_ucs_optional_profile_preserves_none():
    annotation = get_type_hints(ClaimSpecification)["evidence_requirements"]

    restored = _json_to_type(None, annotation)

    assert restored is None
