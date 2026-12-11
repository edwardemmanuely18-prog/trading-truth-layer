
from app.services.claim_operations_v2 import (
    CLAIM_EVIDENCE_MATRIX,
    DERIVED_EVIDENCE_TYPES,
    ENGINE_EVIDENCE_TYPES,
    ClaimOperationsEngine,
    ClaimOperationsService,
    ClaimScope,
    ClaimType,
    EvidenceOrigin,
)
from app.services.claim_operations_v2.claim_context import (
    ClaimContextBuilder,
    validate_claim_context,
)
from app.services.claim_operations_v2.models import EVIDENCE_CAPABILITIES


def test_claim_service_is_importable():
    service = ClaimOperationsService()
    assert service.engine is not None


def test_all_12_claim_types_have_canonical_matrix_profiles():
    assert len(CLAIM_EVIDENCE_MATRIX) == 12

    for claim_type in ClaimType:
        assert claim_type in CLAIM_EVIDENCE_MATRIX
        assert CLAIM_EVIDENCE_MATRIX[claim_type]


def test_acquisition_requirements_resolve_to_declared_engine_or_adapter_boundaries():
    direct_engines = set(ENGINE_EVIDENCE_TYPES)
    known_engines = direct_engines | {"PROVIDER_REPORTING_ENGINE"}

    vocabulary = {
        evidence_type
        for evidence_types in ENGINE_EVIDENCE_TYPES.values()
        for evidence_type in evidence_types
    }

    for requirements in CLAIM_EVIDENCE_MATRIX.values():
        for item in requirements:
            if item.origin is EvidenceOrigin.ACQUISITION:
                assert item.source_engines or item.source_adapter_families
                assert set(item.source_engines).issubset(known_engines)
                if item.evidence_type not in vocabulary:
                    if (
                        item.evidence_type == "audit_event"
                        and item.conditional_required
                    ):
                        # Source-originated Desktop/Gateway audit events are a
                        # documented conditional acquisition contract, not an
                        # institutional-adapter or Provider Reporting payload.
                        # Application-generated UCS ledger events must not be
                        # counted as satisfying this requirement.
                        assert set(item.source_engines) == {
                            "DESKTOP_TRADING_ENGINE",
                            "GATEWAY_ENGINE",
                        }
                        notes = (item.notes or "").lower()
                        assert "source-originated" in notes
                        assert "application-generated" in notes
                    else:
                        assert (
                            item.source_adapter_families
                            or "PROVIDER_REPORTING_ENGINE" in item.source_engines
                        )
                assert all(
                    str(family).strip()
                    for family in item.source_adapter_families
                )


def test_derived_requirements_use_canonical_non_provider_vocabularies():
    assert "performance_metrics" in DERIVED_EVIDENCE_TYPES
    assert "risk_metrics" in DERIVED_EVIDENCE_TYPES

    for requirements in CLAIM_EVIDENCE_MATRIX.values():
        for item in requirements:
            if item.origin is not EvidenceOrigin.ACQUISITION:
                assert (
                    item.evidence_type
                    in DERIVED_EVIDENCE_TYPES
                )


def test_each_claim_context_exposes_matrix():
    builder = ClaimContextBuilder()

    for claim_type in ClaimType:
        context = builder.build(
            claim_type=claim_type,
            scope=ClaimScope(),
        )

        validate_claim_context(context)

        assert context.claim_type == claim_type
        assert context.evidence_requirements.requirements
        assert (
            context.evidence_requirements.claim_type
            == claim_type
        )


def test_trading_performance_metrics_use_the_tps_capability_contract():
    capability = EVIDENCE_CAPABILITIES["PERFORMANCE_METRICS"]

    assert capability.processing_domain == "TPS"
    assert "TRADING" in capability.downstream_domains
    assert "performance_metrics" in DERIVED_EVIDENCE_TYPES

    requirements = CLAIM_EVIDENCE_MATRIX[ClaimType.TRADING]
    assert not any(
        item.evidence_type == "performance_metrics"
        and item.origin is EvidenceOrigin.ACQUISITION
        for item in requirements
    )


def test_risk_matrix_spans_direct_engines_and_provider_reporting():
    requirements = CLAIM_EVIDENCE_MATRIX[ClaimType.RISK]

    engines = {
        engine
        for item in requirements
        for engine in item.source_engines
    }

    assert engines == {
        "DESKTOP_TRADING_ENGINE",
        "GATEWAY_ENGINE",
        "FINANCIAL_ENGINE",
        "PROVIDER_REPORTING_ENGINE",
    }


def test_claim_engine_builds_profile_from_matrix():
    engine = ClaimOperationsEngine()

    specification = engine.build_specification(
        workspace_id=1,
        claim_type=ClaimType.FINANCIAL,
        name="Financial Claim",
    )

    profile = specification.evidence_requirements

    assert profile is not None
    assert profile.claim_type == ClaimType.FINANCIAL
    assert len(profile.requirements) >= 5
    assert profile.revalidation_required is True
