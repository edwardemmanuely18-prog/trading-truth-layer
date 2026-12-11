from app.services.claim_operations_v2.claim_context import resolve_authority_status
from app.services.claim_operations_v2.models import AuthorityModel, AuthorityStatus, AuthorityType


def test_legacy_explicit_required_authority_without_applicability_fails_closed():
    authority = AuthorityModel(
        required_authority_types=(AuthorityType.BANK,),
        status=AuthorityStatus.REQUIRED,
    )
    assert resolve_authority_status(authority) is AuthorityStatus.UNESTABLISHED


def test_legacy_not_required_authority_without_applicability_remains_optional():
    authority = AuthorityModel(status=AuthorityStatus.NOT_REQUIRED)
    assert resolve_authority_status(authority) is AuthorityStatus.NOT_REQUIRED
