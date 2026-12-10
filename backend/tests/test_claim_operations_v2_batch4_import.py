from app.services.claim_operations_v2 import (
    AuthorityType,
    ClaimType,
    ScopeBoundary,
    ScopeBoundaryType,
    ScopeInclusionMode,
    ScopeResolutionStatus,
    ClaimScope,
)


def test_scope_enum_defaults_are_importable():
    boundary = ScopeBoundary(
        boundary_type=ScopeBoundaryType.ACCOUNT,
        values=("account-1",),
        mode=ScopeInclusionMode.INCLUDE,
    )

    assert boundary.mode is ScopeInclusionMode.INCLUDE
    assert boundary.boundary_type is ScopeBoundaryType.ACCOUNT


def test_scope_resolution_enum_is_importable():
    scope = ClaimScope(
        account_ids=("account-1",),
        resolution_status=ScopeResolutionStatus.DEFINED,
    )

    assert scope.resolution_status is ScopeResolutionStatus.DEFINED


def test_authority_enum_is_available_on_canonical_models():
    assert AuthorityType.BANK.value == "BANK"
    assert ClaimType.FINANCIAL.value == "FINANCIAL"
