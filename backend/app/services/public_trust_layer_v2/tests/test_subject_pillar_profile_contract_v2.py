from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.schemas.subject_pillar_profile_v2 import (
    AnalyticsData,
    CanonicalObjectReference,
    EventTimelineData,
    EventTimelineItem,
    PillarDescriptor,
    PillarProfileSection,
    SectionAvailability,
    SectionMetadata,
    SubjectIdentity,
    SubjectPillarProfileV2,
    SupportingEvidenceData,
)
from app.services.public_trust_layer_v2.domain.pillar_profile_contract import (
    build_canonical_subject_pillar_catalogue,
    get_subject_pillar_descriptor,
)


def _reference(
    *,
    workspace_id=41,
    owner_domain="PTL_SUBJECT_REGISTRY",
    object_type="FUND",
    canonical_id="subject-001",
):
    return CanonicalObjectReference(
        workspace_id=workspace_id,
        owner_domain=owner_domain,
        object_type=object_type,
        canonical_id=canonical_id,
    )


def _metadata(state="PENDING", reason="Source linkage has not yet been materialized."):
    return SectionMetadata(
        availability=SectionAvailability(state=state, reason=reason),
    )


def _profile(*, workspace_id=41, pillar_number=1, analytics=None, evidence=None, market=None):
    descriptor = get_subject_pillar_descriptor(pillar_number)
    subject = SubjectIdentity(
        subject_type="FUND",
        canonical_reference=_reference(workspace_id=workspace_id),
        label="Example fund",
        lifecycle_state="ACTIVE",
        subject_version=2,
    )
    pending = lambda: PillarProfileSection(metadata=_metadata(), data=None)
    return SubjectPillarProfileV2(
        workspace_id=workspace_id,
        subject=subject,
        pillar=descriptor,
        profile_introduction=pending(),
        supporting_evidence=evidence or pending(),
        analytics=analytics or pending(),
        market_conditions=market or pending(),
        event_timeline=pending(),
        relationship_dependencies=pending(),
        iis_cases=pending(),
        generated_at="2026-12-18T09:00:00Z",
    )


def test_catalogue_uses_claim_operations_authority_for_exact_twelve_pillars():
    catalogue = build_canonical_subject_pillar_catalogue()

    assert len(catalogue) == 12
    assert [item.pillar_number for item in catalogue] == list(range(1, 13))
    assert [item.pillar_code for item in catalogue] == [
        "IDENTITY", "INFRASTRUCTURE", "FINANCIAL", "TRADING", "RISK",
        "GOVERNANCE", "DUE_DILIGENCE", "TRANSPARENCY", "INTEGRITY",
        "COMPLIANCE", "REPUTATION", "TRUST_INTELLIGENCE",
    ]


def test_pillar_twelve_is_explicitly_synthesis_of_lower_eleven():
    catalogue = build_canonical_subject_pillar_catalogue()

    assert all(item.role == "DOMAIN_PILLAR" for item in catalogue[:11])
    assert catalogue[11].role == "CROSS_PILLAR_SYNTHESIS"
    assert catalogue[11].synthesis_of_pillars == tuple(range(1, 12))


def test_catalogue_does_not_duplicate_pillar_titles_or_question_definitions():
    from app.services.claim_operations_v2.models import PILLAR_DEFINITIONS

    catalogue = build_canonical_subject_pillar_catalogue()
    authoritative = sorted(PILLAR_DEFINITIONS.values(), key=lambda item: item.number)

    assert [item.title for item in catalogue] == [item.title for item in authoritative]
    assert [item.institutional_question for item in catalogue] == [
        item.institutional_question for item in authoritative
    ]


@pytest.mark.parametrize("bad_number", [0, 13, True, "1", 1.0])
def test_descriptor_lookup_rejects_noncanonical_pillar_numbers(bad_number):
    with pytest.raises(ValueError, match="pillar_number"):
        get_subject_pillar_descriptor(bad_number)


def test_pillar_twelve_descriptor_rejects_domain_pillar_role():
    descriptor = get_subject_pillar_descriptor(12).model_dump()
    descriptor["role"] = "DOMAIN_PILLAR"
    with pytest.raises(ValidationError, match="cross-pillar synthesis"):
        PillarDescriptor.model_validate(descriptor)


def test_pillar_twelve_descriptor_requires_all_lower_pillars():
    descriptor = get_subject_pillar_descriptor(12).model_dump()
    descriptor["synthesis_of_pillars"] = (1, 2, 3)
    with pytest.raises(ValidationError, match="pillars 1 through 11"):
        PillarDescriptor.model_validate(descriptor)


def test_section_contract_requires_data_when_available():
    with pytest.raises(ValidationError, match="must include their projected data"):
        PillarProfileSection(
            metadata=SectionMetadata(
                availability=SectionAvailability(state="AVAILABLE")
            ),
            data=None,
        )


def test_section_contract_rejects_data_when_restricted():
    with pytest.raises(ValidationError, match="must not carry data"):
        PillarProfileSection(
            metadata=SectionMetadata(
                availability=SectionAvailability(state="RESTRICTED", reason="Case access denied."),
            ),
            data={"cases": []},
        )


def test_profile_requires_subject_reference_to_match_workspace():
    profile = _profile(workspace_id=41)
    payload = profile.model_dump()
    payload["subject"]["canonical_reference"]["workspace_id"] = 42

    with pytest.raises(ValidationError, match="Subject canonical reference"):
        SubjectPillarProfileV2.model_validate(payload)


def test_profile_rejects_cross_workspace_claim_evidence_and_event_references():
    from app.schemas.subject_pillar_profile_v2 import (
        ClaimVersionReference,
        EventTimelineData,
        EvidenceReference,
        ProfileIntroductionData,
    )

    claim_section = PillarProfileSection(
        metadata=SectionMetadata(
            availability=SectionAvailability(state="AVAILABLE"),
        ),
        data=ProfileIntroductionData(
            claim_references=(
                ClaimVersionReference(
                    workspace_id=42,
                    claim_id=101,
                    version_number=3,
                    claim_type="TRADING",
                    mapping_basis="EXACT_SUBJECT_SCOPE",
                ),
            ),
        ),
    )
    base = _profile()
    payload = base.model_dump()
    payload["profile_introduction"] = claim_section.model_dump()

    with pytest.raises(ValidationError, match="claim reference must belong"):
        SubjectPillarProfileV2.model_validate(payload)


def test_event_timeline_enforces_pre_during_post_and_unclassified_buckets():
    source = _reference(
        owner_domain="CLAIM_OPERATIONS",
        object_type="TIMELINE_EVENT",
        canonical_id="event-source-001",
    )
    item = EventTimelineItem(
        source_reference=source,
        event_type="TRADE_EXECUTION",
        title="Execution recorded",
        occurrence_status="OBSERVED",
        phase="DURING_EVENT",
        temporal_basis="EVENT_TIME",
        occurred_at="2026-12-18T08:00:00Z",
    )

    timeline = EventTimelineData(during_event=(item,))
    assert len(timeline.during_event) == 1

    with pytest.raises(ValidationError, match="wrong temporal phase"):
        EventTimelineData(pre_event=(item,))


def test_profile_rejects_cross_workspace_timeline_event_source_reference():
    from app.schemas.subject_pillar_profile_v2 import ProfileIntroductionData

    item = EventTimelineItem(
        source_reference=_reference(
            workspace_id=42,
            owner_domain="CLAIM_OPERATIONS",
            object_type="TIMELINE_EVENT",
            canonical_id="event-source-002",
        ),
        event_type="TRADE_EXECUTION",
        title="Execution recorded",
        occurrence_status="OBSERVED",
        phase="UNCLASSIFIED",
        temporal_basis="UNRESOLVED",
    )
    base = _profile()
    timeline = EventTimelineData(unclassified=(item,))
    payload = base.model_dump()
    payload["event_timeline"] = PillarProfileSection(
        metadata=SectionMetadata(
            availability=SectionAvailability(state="AVAILABLE"),
        ),
        data=timeline,
    ).model_dump()

    with pytest.raises(ValidationError, match="canonical object reference must belong"):
        SubjectPillarProfileV2.model_validate(payload)


def test_pillar_twelve_cannot_claim_direct_canonical_evidence_acquisition():
    evidence = PillarProfileSection(
        metadata=SectionMetadata(
            availability=SectionAvailability(state="AVAILABLE"),
        ),
        data=SupportingEvidenceData(
            mode="CANONICAL_REFERENCES",
            items=(),
        ),
    )

    with pytest.raises(ValidationError, match="cannot own direct evidence acquisition"):
        _profile(pillar_number=12, evidence=evidence)


def test_pillar_twelve_requires_ti_synthesis_analytics_without_source_reported_metrics():
    analytics = PillarProfileSection(
        metadata=SectionMetadata(
            availability=SectionAvailability(state="AVAILABLE"),
            owner_domains=("TRUST_INTELLIGENCE",),
        ),
        data=AnalyticsData(
            mode="DOMAIN_ANALYTICS",
            summary="Institutional synthesis.",
        ),
    )

    with pytest.raises(ValidationError, match="existing Trust Intelligence synthesis"):
        _profile(pillar_number=12, analytics=analytics)


def test_pillar_twelve_ti_analytics_rejects_independent_ttl_computation():
    from app.schemas.subject_pillar_profile_v2 import TTLComputedMetric

    computed = TTLComputedMetric(
        metric_code="trust-index",
        label="Trust index",
        computed_value=0.82,
        unit="ratio",
        calculation_owner="TRUST_INTELLIGENCE",
        methodology="Independent score",
        methodology_version="1.0",
        input_references=(_reference(),),
    )
    analytics = PillarProfileSection(
        metadata=SectionMetadata(
            availability=SectionAvailability(state="AVAILABLE"),
        ),
        data=AnalyticsData(
            mode="TI_SYNTHESIS",
            ttl_computed_metrics=(computed,),
            ti_synthesis_state={"current_state": "DEVELOPING"},
        ),
    )

    with pytest.raises(ValidationError, match="cannot claim source-reported metrics or independently computed metrics"):
        _profile(pillar_number=12, analytics=analytics)


def test_lower_pillar_cannot_receive_ti_synthesis_analytics():
    analytics = PillarProfileSection(
        metadata=SectionMetadata(
            availability=SectionAvailability(state="AVAILABLE"),
        ),
        data=AnalyticsData(
            mode="TI_SYNTHESIS",
            ti_synthesis_state={"current_state": "ESTABLISHED"},
        ),
    )

    with pytest.raises(ValidationError, match="Only pillar 12"):
        _profile(pillar_number=1, analytics=analytics)


def test_pillar_twelve_cannot_claim_direct_market_scope():
    from app.schemas.subject_pillar_profile_v2 import MarketConditionsData

    section = PillarProfileSection(
        metadata=SectionMetadata(
            availability=SectionAvailability(state="AVAILABLE"),
        ),
        data=MarketConditionsData(context_mode="DIRECT_CLAIM_SCOPE"),
    )

    with pytest.raises(ValidationError, match="must be derived from lower pillars"):
        _profile(pillar_number=12, market=section)


def test_iis_case_summary_contract_rejects_internal_case_payload_fields():
    from app.schemas.subject_pillar_profile_v2 import IISCaseSummary

    with pytest.raises(ValidationError, match="extra_forbidden"):
        IISCaseSummary.model_validate({
            "case_reference": _reference(
                owner_domain="INVESTIGATION_CENTER",
                object_type="INVESTIGATION",
                canonical_id="iis:case-001",
            ),
            "title": "Authorized case",
            "case_type": "INSTITUTIONAL_REVIEW",
            "status": "IN_REVIEW",
            "classification": "CONFIDENTIAL",
            "access_boundary_json": {"subject_reference": "restricted"},
            "internal_metadata": {"secret": "not allowed"},
        })


def test_canonical_claim_and_evidence_references_preserve_workspace_and_version():
    from app.schemas.subject_pillar_profile_v2 import (
        ClaimVersionReference,
        EvidenceReference,
        ProfileIntroductionData,
        SupportingEvidenceData,
    )

    claim = ClaimVersionReference(
        workspace_id=41,
        claim_id=1001,
        version_number=4,
        claim_type="TRADING",
        composite_snapshot_id="ucs-v2:1001:4:registry",
        mapping_basis="EXACT_SUBJECT_SCOPE",
    )
    evidence = EvidenceReference(
        evidence_reference=_reference(
            owner_domain="EVIDENCE_REGISTRY",
            object_type="CANONICAL_EVIDENCE",
            canonical_id="evidence-001",
        ),
        evidence_type="TRADE_HISTORY",
        evidence_version=2,
        evidence_hash="a" * 64,
    )

    introduction = ProfileIntroductionData(claim_references=(claim,))
    supporting = SupportingEvidenceData(mode="CANONICAL_REFERENCES", items=(evidence,))

    assert introduction.claim_references[0].version_number == 4
    assert supporting.items[0].evidence_version == 2

def test_pillar_twelve_accepts_existing_ti_synthesis_without_raw_metrics():
    analytics = PillarProfileSection(
        metadata=SectionMetadata(
            availability=SectionAvailability(state="AVAILABLE"),
            owner_domains=("TRUST_INTELLIGENCE",),
        ),
        data=AnalyticsData(
            mode="TI_SYNTHESIS",
            ti_synthesis_state={
                "state_id": "ti-state:subject-001",
                "current_state": "DEVELOPING",
                "confidence": "MODERATE",
                "readiness": "CONDITIONAL",
            },
        ),
    )

    profile = _profile(pillar_number=12, analytics=analytics)
    assert profile.analytics.data.mode == "TI_SYNTHESIS"


def test_profile_contract_has_exactly_seven_required_sections():
    profile = _profile()
    assert set(profile.model_fields) >= {
        "profile_introduction",
        "supporting_evidence",
        "analytics",
        "market_conditions",
        "event_timeline",
        "relationship_dependencies",
        "iis_cases",
    }


def test_profile_rejects_cross_workspace_evidence_reference():
    from app.schemas.subject_pillar_profile_v2 import (
        EvidenceReference,
        SupportingEvidenceData,
    )

    item = EvidenceReference(
        evidence_reference=_reference(
            workspace_id=42,
            owner_domain="EVIDENCE_REGISTRY",
            object_type="CANONICAL_EVIDENCE",
            canonical_id="evidence-cross-workspace",
        ),
        evidence_type="TRADE_HISTORY",
        evidence_version=1,
    )
    evidence = PillarProfileSection(
        metadata=SectionMetadata(
            availability=SectionAvailability(state="AVAILABLE"),
        ),
        data=SupportingEvidenceData(
            mode="CANONICAL_REFERENCES",
            items=(item,),
        ),
    )

    with pytest.raises(ValidationError, match="canonical object reference must belong"):
        _profile(evidence=evidence)


def test_profile_rejects_cross_workspace_market_series_reference():
    from app.schemas.subject_pillar_profile_v2 import MarketConditionsData, MarketObservation

    observation = MarketObservation(
        series_reference=_reference(
            workspace_id=42,
            owner_domain="MARKET_ENVIRONMENT",
            object_type="SERIES",
            canonical_id="series-001",
        ),
        dimension_code="VOLATILITY",
        native_value=18.4,
        native_unit="INDEX_POINTS",
        historical_admissibility="ELIGIBLE",
    )
    market = PillarProfileSection(
        metadata=SectionMetadata(
            availability=SectionAvailability(state="AVAILABLE"),
        ),
        data=MarketConditionsData(
            context_mode="LOWER_PILLAR_DERIVED",
            observations=(observation,),
        ),
    )

    with pytest.raises(ValidationError, match="canonical object reference must belong"):
        _profile(market=market)


def test_domain_analytics_reject_ti_synthesis_state():
    analytics = PillarProfileSection(
        metadata=SectionMetadata(
            availability=SectionAvailability(state="AVAILABLE"),
        ),
        data=AnalyticsData(
            mode="DOMAIN_ANALYTICS",
            ti_synthesis_state={"current_state": "ESTABLISHED"},
        ),
    )

    with pytest.raises(ValidationError, match="cannot carry the pillar-12"):
        _profile(pillar_number=1, analytics=analytics)
