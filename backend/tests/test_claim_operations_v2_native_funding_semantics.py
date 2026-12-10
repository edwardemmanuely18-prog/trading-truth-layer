from dataclasses import replace

import pytest

from app.services.claim_operations_v2.claim_context import (
    ClaimContextBuilder,
    validate_claim_context,
)
from app.services.claim_operations_v2.models import (
    CLAIM_EVIDENCE_MATRIX,
    ClaimType,
    EvidenceOrigin,
    EvidenceRequirementLevel,
    EvidenceRole,
)


def test_financial_native_deposit_and_withdrawal_requirements_validate():
    requirements = CLAIM_EVIDENCE_MATRIX[ClaimType.FINANCIAL]
    by_type = {requirement.evidence_type: requirement for requirement in requirements}

    for native_type in ("deposit", "withdrawal"):
        requirement = by_type[native_type]
        assert requirement.origin is EvidenceOrigin.ACQUISITION
        assert requirement.level is EvidenceRequirementLevel.SUPPORTING
        assert requirement.role is EvidenceRole.SUPPORTING
        assert requirement.source_engines

    context = ClaimContextBuilder().build(claim_type=ClaimType.FINANCIAL)
    validate_claim_context(context)


def test_native_funding_alias_exception_does_not_apply_to_other_claim_types():
    financial_requirements = CLAIM_EVIDENCE_MATRIX[ClaimType.FINANCIAL]
    native_deposit = next(
        requirement
        for requirement in financial_requirements
        if requirement.evidence_type == "deposit"
    )

    trading_context = ClaimContextBuilder().build(claim_type=ClaimType.TRADING)
    augmented_profile = replace(
        trading_context.evidence_requirements,
        requirements=(
            *trading_context.evidence_requirements.requirements,
            native_deposit,
        ),
    )
    invalid_context = replace(
        trading_context,
        claim_type_profile=replace(
            trading_context.claim_type_profile,
            evidence_requirements=augmented_profile,
        ),
    )

    with pytest.raises(
        ValueError,
        match="Raw/provider evidence alias cannot be a standalone claim requirement",
    ):
        validate_claim_context(invalid_context)