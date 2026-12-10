from app.services.claim_operations_v2 import (
    ClaimOperationsEngine,
    ClaimType,
    CompositionChapter,
)
from app.services.claim_operations_v2.claim_context import (
    ClaimContextBuilder,
    build_claim_composition,
    build_claim_output_profile,
    validate_claim_context,
)


UNIVERSAL_CHAPTERS = (
    CompositionChapter.CLAIM_IDENTITY,
    CompositionChapter.INSTITUTIONAL_PURPOSE,
    CompositionChapter.EVIDENCE_PROVENANCE,
    CompositionChapter.EVIDENCE_SCOPE,
    CompositionChapter.VERIFICATION,
    CompositionChapter.CLAIM_FINDINGS,
    CompositionChapter.TRUST_INTELLIGENCE,
    CompositionChapter.ANALYTICS,
    CompositionChapter.GOVERNANCE,
    CompositionChapter.RELATIONSHIPS,
    CompositionChapter.PUBLIC_TRUST,
    CompositionChapter.GOVERNANCE_HISTORY,
)


def test_every_claim_type_has_the_12_chapter_universal_composition():
    for claim_type in ClaimType:
        profile = build_claim_output_profile(
            claim_type
        )

        assert profile.layer
        assert profile.pillar_number >= 1
        assert (
            profile.chapter_composition.chapters
            == UNIVERSAL_CHAPTERS
        )


def test_chapter_1_contains_claim_identity_contract():
    composition = build_claim_composition(
        ClaimType.IDENTITY
    )

    fields = composition.fields(
        CompositionChapter.CLAIM_IDENTITY
    )
    keys = {field.key for field in fields}

    assert {
        "claim_name",
        "claim_type",
        "claim_domain",
        "claim_id",
        "version",
        "workspace",
        "lifecycle",
        "visibility",
    }.issubset(keys)


def test_chapter_2_contains_institutional_purpose_contract():
    composition = build_claim_composition(
        ClaimType.RISK
    )

    keys = {
        field.key
        for field in composition.fields(
            CompositionChapter.INSTITUTIONAL_PURPOSE
        )
    }

    assert {
        "institutional_question",
        "purpose",
        "business_context",
        "decision_supported",
        "trust_pillar",
        "consumers",
    }.issubset(keys)


def test_chapters_3_and_4_preserve_provenance_and_scope():
    composition = build_claim_composition(
        ClaimType.TRADING
    )

    provenance_keys = {
        field.key
        for field in composition.fields(
            CompositionChapter.EVIDENCE_PROVENANCE
        )
    }
    scope_keys = {
        field.key
        for field in composition.fields(
            CompositionChapter.EVIDENCE_SCOPE
        )
    }

    assert {
        "evidence_sources",
        "synchronization_jobs",
        "provider_accounts",
        "coverage",
        "evidence_quality",
        "missing_evidence",
        "evidence_confidence",
    }.issubset(provenance_keys)

    assert {
        "included_evidence",
        "excluded_evidence",
        "exclusion_reason",
        "coverage_percent",
        "time_window",
        "symbols",
        "accounts",
        "members",
        "strategies",
        "jurisdictions",
        "currencies",
    }.issubset(scope_keys)


def test_chapter_5_is_tvs_owned():
    composition = build_claim_composition(
        ClaimType.INTEGRITY
    )

    fields = composition.fields(
        CompositionChapter.VERIFICATION
    )

    assert fields
    assert all(
        field.source.value == "TVS"
        for field in fields
    )


def test_chapter_8_is_tps_owned():
    composition = build_claim_composition(
        ClaimType.TRADING
    )

    fields = composition.fields(
        CompositionChapter.ANALYTICS
    )

    assert fields
    assert all(
        field.source.value == "TPS"
        for field in fields
    )


def test_chapter_10_relationships_are_not_claim_calculations():
    composition = build_claim_composition(
        ClaimType.RISK
    )

    keys = {
        field.key
        for field in composition.fields(
            CompositionChapter.RELATIONSHIPS
        )
    }

    assert {
        "supports",
        "consumed_by",
        "depends_on",
        "related_claims",
        "verification_certificate",
        "capital_assessment",
    }.issubset(keys)


def test_chapter_11_public_trust_is_separate_from_lifecycle():
    composition = build_claim_composition(
        ClaimType.COMPLIANCE
    )

    keys = {
        field.key
        for field in composition.fields(
            CompositionChapter.PUBLIC_TRUST
        )
    }

    assert {
        "public_url",
        "verification_url",
        "qr",
        "disclosure",
        "redactions",
        "public_summary",
        "institutional_summary",
    }.issubset(keys)


def test_chapter_12_is_governance_history():
    composition = build_claim_composition(
        ClaimType.GOVERNANCE
    )

    keys = {
        field.key
        for field in composition.fields(
            CompositionChapter.GOVERNANCE_HISTORY
        )
    }

    assert {
        "audit_timeline",
        "disputes",
        "reviews",
        "challenges",
        "approvals",
    }.issubset(keys)


def test_trading_profile_preserves_handoff_outputs():
    profile = build_claim_output_profile(
        ClaimType.TRADING
    )

    assert "Trading Performance" in profile.primary_outputs
    assert "Execution Quality" in profile.primary_outputs
    assert "Position Management" in profile.primary_outputs
    assert "Portfolio Performance" in profile.primary_outputs
    assert "Trade History" in profile.primary_outputs
    assert "Strategy Statistics" in profile.primary_outputs


def test_trust_intelligence_profile_consumes_every_lower_pillar():
    profile = build_claim_output_profile(
        ClaimType.TRUST_INTELLIGENCE
    )

    assert "Identity" in profile.source_domains[0]
    assert "Reputation" in profile.source_domains[0]


def test_claim_context_exposes_composition():
    context = ClaimContextBuilder().build(
        claim_type=ClaimType.FINANCIAL
    )

    validate_claim_context(context)

    assert (
        len(context.output_profile.chapter_composition.chapters)
        == 12
    )


def test_claim_specification_persists_composition():
    engine = ClaimOperationsEngine()

    specification = engine.build_specification(
        workspace_id=1,
        claim_type=ClaimType.RISK,
        name="Risk Claim",
    )

    assert specification.output_profile is not None
    assert (
        len(
            specification.output_profile.chapter_composition.chapters
        )
        == 12
    )
