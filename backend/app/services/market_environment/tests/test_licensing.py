from app.services.market_environment.governance.licensing import evaluate_licensing


def test_public_with_terms_is_permitted_subject_to_terms():
    result = evaluate_licensing("PUBLIC_WITH_TERMS", "PUBLIC")
    assert result.permitted is True
    assert result.status == "PUBLIC_ACCESS_SUBJECT_TO_TERMS"
    assert "terms" in result.reason.lower()


def test_proprietary_source_requires_confirmed_entitlement():
    result = evaluate_licensing("PROPRIETARY", "ENTITLEMENT_REQUIRED")
    assert result.permitted is False
    assert result.status == "ENTITLEMENT_REQUIRED"


def test_proprietary_source_allows_explicit_internal_license():
    result = evaluate_licensing("PROPRIETARY", "LICENSED_INTERNAL_USE")
    assert result.permitted is True
    assert result.status == "LICENSED_INTERNAL_USE"
