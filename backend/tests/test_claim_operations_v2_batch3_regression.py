from app.services.claim_operations_v2 import (
    ClaimContextBuilder,
    ClaimType,
)


def test_evidence_requirement_profile_exposes_minimum_independent_sources():
    profile = (
        ClaimContextBuilder()
        .build(claim_type=ClaimType.IDENTITY)
        .evidence_requirements
    )

    expected_minimum = max(
        (
            item.min_independent_sources
            for item in profile.required_requirements
        ),
        default=0,
    )
    assert profile.minimum_independent_sources == expected_minimum
    assert profile.required_evidence_types == ("authentication", "account")


def test_operational_claims_activate_their_declared_required_acquisition_classes():
    from app.services.claim_operations_v2 import ClaimType

    expected = {
        ClaimType.INFRASTRUCTURE: {"gateway", "session", "authentication", "connection"},
        ClaimType.FINANCIAL: {"cash_balance", "settlement_confirmation", "custody_holding"},
        ClaimType.TRADING: {"order", "execution", "position", "trade"},
        ClaimType.RISK: {"position", "margin", "equity"},
        ClaimType.COMPLIANCE: {"account", "authentication"},
    }
    builder = ClaimContextBuilder()
    for claim_type, expected_types in expected.items():
        profile = builder.build(claim_type=claim_type).evidence_requirements
        assert expected_types.issubset(set(profile.required_evidence_types)), claim_type.value
