from dataclasses import replace

from app.services.claim_operations_v2 import (
    AuthorityBasis,
    AuthorityStatus,
    AuthorityType,
    ClaimOperationsEngine,
    ClaimScope,
    ClaimType,
    ScopeBoundary,
    ScopeBoundaryType,
    ScopeInclusionMode,
    ScopeResolutionStatus,
)
from app.services.claim_operations_v2.models import AuthorityApplicability
from app.services.claim_operations_v2.claim_context import (
    ClaimContextBuilder,
    resolve_authority_status,
    resolve_scope_status,
    validate_authority_model,
    validate_claim_scope,
)


def test_scope_can_represent_full_institutional_boundary():
    scope = ClaimScope(
        period_start="2025-01-01",
        period_end="2025-12-31",
        entity_ids=("entity-1",),
        account_ids=("account-1",),
        member_ids=("member-1",),
        asset_classes=("FX", "METALS"),
        symbols=("XAUUSD", "EURUSD"),
        strategies=("macro",),
        currencies=("USD",),
        jurisdictions=("TZ",),
        aggregation_level="ACCOUNT",
        source_ids=("mt5-account-1", "ibkr-account-1"),
        boundaries=(
            ScopeBoundary(
                boundary_type=ScopeBoundaryType.ACCOUNT,
                values=("account-1",),
                mode=ScopeInclusionMode.INCLUDE,
            ),
            ScopeBoundary(
                boundary_type=ScopeBoundaryType.SOURCE,
                values=("mt5-account-1",),
                mode=ScopeInclusionMode.INCLUDE,
            ),
        ),
        resolution_status=ScopeResolutionStatus.DEFINED,
    )

    validate_claim_scope(scope)
    assert scope.has_period is True
    assert scope.has_explicit_entity_boundary is True
    assert scope.has_explicit_account_boundary is True
    assert scope.has_explicit_source_boundary is True


def test_scope_status_requires_declared_boundaries():
    scope = ClaimScope(
        account_ids=("account-1",),
        resolution_status=ScopeResolutionStatus.DEFINED,
    )

    status = resolve_scope_status(
        scope,
        required_boundaries=(
            ScopeBoundaryType.ACCOUNT,
            ScopeBoundaryType.PERIOD,
        ),
    )

    assert status is ScopeResolutionStatus.PARTIAL


def test_authority_vector_supports_contract_jurisdiction_and_effective_period():
    authority = (
        ClaimContextBuilder()
        .build(claim_type=ClaimType.FINANCIAL)
        .requested_authority
    )

    # The type template supplies authority vocabulary, but does not make it
    # an unconditional lifecycle gate. A versioned claim-specific policy must
    # explicitly activate the requirement.
    assert authority.status is AuthorityStatus.NOT_REQUIRED
    assert authority.applicability is AuthorityApplicability.CONDITIONAL
    assert authority.required_authority_classes == (
        "CAPITAL",
        "FUNDING",
        "SETTLEMENT",
        "CUSTODY",
    )
    assert not authority.has_authority_basis

    activated_authority = replace(
        authority,
        applicability=AuthorityApplicability.REQUIRED,
    )
    assert resolve_authority_status(activated_authority) is AuthorityStatus.UNESTABLISHED

    authority = authority.__class__(
        required_authority_types=(
            AuthorityType.BANK,
            AuthorityType.CUSTODIAN,
        ),
        independent_authority_required=True,
        effective_period_start="2025-01-01",
        effective_period_end="2025-12-31",
        jurisdiction="TZ",
        contract_id="contract-001",
        scope="cash_and_custody",
        status=AuthorityStatus.REQUIRED,
        authority_bases=(
            AuthorityBasis(
                authority_type=AuthorityType.BANK,
                source_id="bank-001",
                basis="official bank statement",
                contract_id="contract-001",
                jurisdiction="TZ",
                effective_from="2025-01-01",
                effective_to="2025-12-31",
                scope_description="cash",
                independent=True,
            ),
        ),
    )

    validate_authority_model(authority)
    assert resolve_authority_status(authority) is AuthorityStatus.ESTABLISHED


def test_unresolved_independent_authority_is_rejected():
    authority = (
        ClaimContextBuilder()
        .build(claim_type=ClaimType.FINANCIAL)
        .requested_authority
    )

    authority = authority.__class__(
        required_authority_types=(AuthorityType.BANK,),
        independent_authority_required=True,
        status=AuthorityStatus.REQUIRED,
    )

    try:
        validate_authority_model(authority)
    except ValueError as exc:
        assert "Independent authority" in str(exc)
    else:
        raise AssertionError(
            "Expected missing independent authority basis to be rejected."
        )


def test_claim_specification_carries_scope_and_authority():
    engine = ClaimOperationsEngine()

    specification = engine.build_specification(
        workspace_id=1,
        claim_type=ClaimType.FINANCIAL,
        name="Financial Claim",
        scope=ClaimScope(
            account_ids=("account-1",),
            jurisdictions=("TZ",),
            period_start="2025-01-01",
            period_end="2025-12-31",
            resolution_status=ScopeResolutionStatus.DEFINED,
        ),
    )

    assert specification.scope.account_ids == ("account-1",)
    assert specification.scope.jurisdictions == ("TZ",)
    assert specification.scope.period_start == "2025-01-01"
    assert specification.authority_model is not None


def test_invalid_period_scope_is_rejected():
    scope = ClaimScope(
        period_start="2026-01-01",
        period_end="2025-01-01",
    )

    try:
        validate_claim_scope(scope)
    except ValueError as exc:
        assert "period_start" in str(exc)
    else:
        raise AssertionError(
            "Expected invalid period scope to be rejected."
        )
