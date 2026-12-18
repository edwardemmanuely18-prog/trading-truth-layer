from __future__ import annotations

"""Versioned, read-only contract for one subject's canonical trust-pillar profile.

The contract contains references and governed projections, not source-owned
records. Claim Operations, Evidence Registry, TPS/DAS/TVS, Market Environment,
Temporal Trust and IIS remain authoritative for their respective data.
"""

from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, model_validator


PILLAR_PROFILE_CONTRACT_VERSION = "TTL-SUBJECT-PILLAR-PROFILE-1.0"

SectionAvailabilityState = Literal[
    "AVAILABLE",
    "PARTIAL",
    "PENDING",
    "NOT_ESTABLISHED",
    "NOT_AVAILABLE",
    "NOT_APPLICABLE",
    "RESTRICTED",
    "SOURCE_UNAVAILABLE",
]
PillarProfileSubjectType = Literal["INSTITUTION", "FUND", "STRATEGY", "ACCOUNT"]
PillarProfileRole = Literal["DOMAIN_PILLAR", "CROSS_PILLAR_SYNTHESIS"]
TimelinePhase = Literal["PRE_EVENT", "DURING_EVENT", "POST_EVENT", "UNCLASSIFIED"]


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class CanonicalObjectReference(ContractModel):
    """Workspace-bound reference to an object owned by another TTL domain."""

    workspace_id: int = Field(ge=1)
    owner_domain: str = Field(min_length=2, max_length=96)
    object_type: str = Field(min_length=2, max_length=64)
    canonical_id: str = Field(min_length=1, max_length=512)
    version: str | None = Field(default=None, max_length=128)
    snapshot_id: str | None = Field(default=None, max_length=512)


class SubjectIdentity(ContractModel):
    subject_type: PillarProfileSubjectType
    canonical_reference: CanonicalObjectReference
    label: str = Field(min_length=1, max_length=512)
    lifecycle_state: str | None = Field(default=None, max_length=48)
    subject_version: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def owner_type_matches_subject(self):
        if self.canonical_reference.object_type.upper() != self.subject_type:
            raise ValueError("Canonical subject object_type must match subject_type.")
        return self


class PillarDescriptor(ContractModel):
    pillar_number: int = Field(ge=1, le=12)
    pillar_code: str = Field(min_length=2, max_length=48)
    title: str = Field(min_length=1, max_length=128)
    trust_layer: str = Field(min_length=2, max_length=64)
    purpose: str = Field(min_length=1, max_length=2000)
    institutional_question: str = Field(min_length=1, max_length=2000)
    canonical_examples: tuple[str, ...] = Field(max_length=32)
    default_evidence_types: tuple[str, ...] = Field(max_length=64)
    default_source_engines: tuple[str, ...] = Field(max_length=16)
    role: PillarProfileRole
    synthesis_of_pillars: tuple[int, ...] = Field(default=(), max_length=11)

    @model_validator(mode="after")
    def enforce_canonical_synthesis_role(self):
        if self.pillar_number == 12:
            if self.pillar_code != "TRUST_INTELLIGENCE":
                raise ValueError("Pillar 12 must use the canonical TRUST_INTELLIGENCE code.")
            if self.role != "CROSS_PILLAR_SYNTHESIS":
                raise ValueError("Pillar 12 must be a cross-pillar synthesis.")
            if self.synthesis_of_pillars != tuple(range(1, 12)):
                raise ValueError("Pillar 12 must synthesize canonical pillars 1 through 11.")
        elif self.role != "DOMAIN_PILLAR" or self.synthesis_of_pillars:
            raise ValueError("Pillars 1–11 must remain domain pillars without synthesis ownership.")
        return self


class ClaimVersionReference(ContractModel):
    workspace_id: int = Field(ge=1)
    claim_id: int = Field(ge=1)
    version_number: int = Field(ge=1)
    claim_type: str = Field(min_length=2, max_length=48)
    composite_snapshot_id: str | None = Field(default=None, max_length=512)
    lifecycle: str | None = Field(default=None, max_length=48)
    mapping_basis: str = Field(min_length=2, max_length=128)


class ProvenanceRecord(ContractModel):
    workspace_id: int = Field(ge=1)
    owner_domain: str = Field(min_length=2, max_length=96)
    source_system: str | None = Field(default=None, max_length=128)
    record_type: str = Field(min_length=2, max_length=96)
    record_id: str = Field(min_length=1, max_length=512)
    record_version: str | None = Field(default=None, max_length=128)
    snapshot_id: str | None = Field(default=None, max_length=512)
    event_time: str | None = Field(default=None, max_length=128)
    source_published_at: str | None = Field(default=None, max_length=128)
    source_available_at: str | None = Field(default=None, max_length=128)
    observed_at: str | None = Field(default=None, max_length=128)
    acquired_at: str | None = Field(default=None, max_length=128)
    ingested_at: str | None = Field(default=None, max_length=128)
    source_vintage: str | None = Field(default=None, max_length=128)
    temporal_basis: str | None = Field(default=None, max_length=64)
    timezone_state: str | None = Field(default=None, max_length=64)
    methodology_version: str | None = Field(default=None, max_length=128)


class SectionAvailability(ContractModel):
    state: SectionAvailabilityState
    reason: str | None = Field(default=None, max_length=2000)
    as_of: str | None = Field(default=None, max_length=128)
    may_have_more: bool = False


class SectionMetadata(ContractModel):
    availability: SectionAvailability
    owner_domains: tuple[str, ...] = Field(default=(), max_length=16)
    provenance: tuple[ProvenanceRecord, ...] = Field(default=(), max_length=200)
    limitations: tuple[str, ...] = Field(default=(), max_length=100)


SectionDataT = TypeVar("SectionDataT")


class PillarProfileSection(ContractModel, Generic[SectionDataT]):
    metadata: SectionMetadata
    data: SectionDataT | None = None

    @model_validator(mode="after")
    def availability_matches_data(self):
        state = self.metadata.availability.state
        if state in {"AVAILABLE", "PARTIAL"} and self.data is None:
            raise ValueError("AVAILABLE and PARTIAL sections must include their projected data.")
        if state in {
            "PENDING", "NOT_ESTABLISHED", "NOT_AVAILABLE",
            "NOT_APPLICABLE", "RESTRICTED", "SOURCE_UNAVAILABLE",
        } and self.data is not None:
            raise ValueError(f"{state} sections must not carry data.")
        if state == "PARTIAL" and not (
            self.metadata.availability.reason or self.metadata.limitations
        ):
            raise ValueError("PARTIAL sections must disclose a reason or limitation.")
        return self


class ProfileIntroductionData(ContractModel):
    summary: str | None = Field(default=None, max_length=4000)
    scope_description: str | None = Field(default=None, max_length=4000)
    claim_references: tuple[ClaimVersionReference, ...] = Field(default=(), max_length=500)
    event_references: tuple[CanonicalObjectReference, ...] = Field(default=(), max_length=500)


class EvidenceReference(ContractModel):
    evidence_reference: CanonicalObjectReference
    evidence_type: str = Field(min_length=2, max_length=96)
    evidence_version: int = Field(ge=1)
    evidence_hash: str | None = Field(default=None, max_length=128)
    lifecycle: str | None = Field(default=None, max_length=48)
    relationship_role: str | None = Field(default=None, max_length=48)
    source_label: str | None = Field(default=None, max_length=256)
    admissibility_state: str | None = Field(default=None, max_length=64)
    registered_at: str | None = Field(default=None, max_length=128)


class SupportingEvidenceData(ContractModel):
    mode: Literal["CANONICAL_REFERENCES", "DERIVED_REFERENCES_ONLY", "NOT_APPLICABLE"]
    items: tuple[EvidenceReference, ...] = Field(default=(), max_length=1000)
    registered_count: int | None = Field(default=None, ge=0)
    eligible_count: int | None = Field(default=None, ge=0)
    excluded_count: int | None = Field(default=None, ge=0)
    coverage_basis: str | None = Field(default=None, max_length=256)

    @model_validator(mode="after")
    def enforce_evidence_mode(self):
        if self.mode == "NOT_APPLICABLE" and self.items:
            raise ValueError("NOT_APPLICABLE evidence mode cannot contain evidence references.")
        if self.eligible_count is not None and self.registered_count is not None:
            if self.eligible_count > self.registered_count:
                raise ValueError("Eligible evidence count cannot exceed registered evidence count.")
        if self.excluded_count is not None and self.registered_count is not None:
            if self.excluded_count > self.registered_count:
                raise ValueError("Excluded evidence count cannot exceed registered evidence count.")
        return self


class SourceReportedMetric(ContractModel):
    metric_code: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=256)
    native_value: int | float | str | bool | None
    native_unit: str | None = Field(default=None, max_length=64)
    currency_code: str | None = Field(default=None, max_length=16)
    reporting_source: str = Field(min_length=2, max_length=128)
    source_reference: CanonicalObjectReference
    period_start: str | None = Field(default=None, max_length=128)
    period_end: str | None = Field(default=None, max_length=128)
    reported_at: str | None = Field(default=None, max_length=128)


class TTLComputedMetric(ContractModel):
    metric_code: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=256)
    computed_value: int | float | str | bool | None
    unit: str | None = Field(default=None, max_length=64)
    calculation_owner: str = Field(min_length=2, max_length=128)
    methodology: str = Field(min_length=2, max_length=256)
    methodology_version: str = Field(min_length=1, max_length=128)
    input_references: tuple[CanonicalObjectReference, ...] = Field(min_length=1, max_length=200)
    period_start: str | None = Field(default=None, max_length=128)
    period_end: str | None = Field(default=None, max_length=128)
    computed_at: str | None = Field(default=None, max_length=128)


class AnalyticsData(ContractModel):
    mode: Literal["DOMAIN_ANALYTICS", "TI_SYNTHESIS"]
    source_reported_metrics: tuple[SourceReportedMetric, ...] = Field(default=(), max_length=1000)
    ttl_computed_metrics: tuple[TTLComputedMetric, ...] = Field(default=(), max_length=1000)
    ti_synthesis_state: dict[str, Any] | None = None
    summary: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def enforce_metric_ownership(self):
        if self.mode == "TI_SYNTHESIS":
            if self.source_reported_metrics or self.ttl_computed_metrics:
                raise ValueError(
                    "TI synthesis cannot claim source-reported metrics or independently computed metrics."
                )
            if self.ti_synthesis_state is None:
                raise ValueError("TI synthesis analytics must carry the existing canonical synthesis state.")
        elif self.ti_synthesis_state is not None:
            raise ValueError("Domain analytics cannot carry the pillar-12 Trust Intelligence synthesis state.")
        return self


class MarketObservation(ContractModel):
    series_reference: CanonicalObjectReference
    dimension_code: str = Field(min_length=1, max_length=96)
    dimension_name: str | None = Field(default=None, max_length=256)
    native_value: int | float | str | bool | None
    native_unit: str | None = Field(default=None, max_length=64)
    currency_code: str | None = Field(default=None, max_length=16)
    observation_period: str | None = Field(default=None, max_length=128)
    observation_date: str | None = Field(default=None, max_length=128)
    source_published_at: str | None = Field(default=None, max_length=128)
    source_available_at: str | None = Field(default=None, max_length=128)
    source_vintage: str | None = Field(default=None, max_length=128)
    acquired_at: str | None = Field(default=None, max_length=128)
    ingested_at: str | None = Field(default=None, max_length=128)
    revision_state: str | None = Field(default=None, max_length=64)
    historical_admissibility: str = Field(min_length=2, max_length=64)
    event_phase: TimelinePhase | None = None


class MarketConditionsData(ContractModel):
    context_mode: Literal[
        "DIRECT_CLAIM_SCOPE",
        "LOWER_PILLAR_DERIVED",
        "NOT_EVENT_ALIGNED",
    ]
    observations: tuple[MarketObservation, ...] = Field(default=(), max_length=5000)
    historical_cutoff: str | None = Field(default=None, max_length=128)
    methodology_version: str | None = Field(default=None, max_length=128)


class EventTimelineItem(ContractModel):
    event_reference: CanonicalObjectReference | None = None
    source_reference: CanonicalObjectReference
    event_type: str = Field(min_length=2, max_length=96)
    title: str = Field(min_length=1, max_length=512)
    description: str | None = Field(default=None, max_length=4000)
    occurrence_status: Literal["OBSERVED", "REPORTED", "ASSERTED", "INFERRED", "UNRESOLVED"]
    phase: TimelinePhase
    temporal_basis: Literal[
        "EVENT_TIME", "SOURCE_OBSERVED_TIME", "DATE_ONLY", "INTERVAL", "UNRESOLVED"
    ]
    occurred_at: str | None = Field(default=None, max_length=128)
    source_observed_at: str | None = Field(default=None, max_length=128)
    occurrence_date: str | None = Field(default=None, max_length=32)
    period_start: str | None = Field(default=None, max_length=128)
    period_end: str | None = Field(default=None, max_length=128)
    source_published_at: str | None = Field(default=None, max_length=128)
    source_available_at: str | None = Field(default=None, max_length=128)
    acquired_at: str | None = Field(default=None, max_length=128)
    ingested_at: str | None = Field(default=None, max_length=128)
    source_timezone_state: str | None = Field(default=None, max_length=64)
    period_start_timezone_state: str | None = Field(default=None, max_length=64)
    period_end_timezone_state: str | None = Field(default=None, max_length=64)
    evidence_references: tuple[CanonicalObjectReference, ...] = Field(default=(), max_length=200)
    claim_references: tuple[ClaimVersionReference, ...] = Field(default=(), max_length=200)

    @model_validator(mode="after")
    def enforce_temporal_basis(self):
        if self.temporal_basis == "EVENT_TIME" and not self.occurred_at:
            raise ValueError("EVENT_TIME timeline items require occurred_at.")
        if self.temporal_basis == "SOURCE_OBSERVED_TIME" and not self.source_observed_at:
            raise ValueError("SOURCE_OBSERVED_TIME timeline items require source_observed_at.")
        if self.temporal_basis == "DATE_ONLY" and not self.occurrence_date:
            raise ValueError("DATE_ONLY timeline items require occurrence_date.")
        if self.temporal_basis == "INTERVAL" and not (self.period_start and self.period_end):
            raise ValueError("INTERVAL timeline items require both period_start and period_end.")
        if self.temporal_basis == "UNRESOLVED" and self.phase != "UNCLASSIFIED":
            raise ValueError("UNRESOLVED temporal items must be UNCLASSIFIED.")
        return self


class EventTimelineData(ContractModel):
    pre_event: tuple[EventTimelineItem, ...] = Field(default=(), max_length=2000)
    during_event: tuple[EventTimelineItem, ...] = Field(default=(), max_length=2000)
    post_event: tuple[EventTimelineItem, ...] = Field(default=(), max_length=2000)
    unclassified: tuple[EventTimelineItem, ...] = Field(default=(), max_length=2000)

    @model_validator(mode="after")
    def phase_matches_bucket(self):
        buckets = (
            ("pre_event", self.pre_event, "PRE_EVENT"),
            ("during_event", self.during_event, "DURING_EVENT"),
            ("post_event", self.post_event, "POST_EVENT"),
            ("unclassified", self.unclassified, "UNCLASSIFIED"),
        )
        for bucket_name, items, expected_phase in buckets:
            if any(item.phase != expected_phase for item in items):
                raise ValueError(f"{bucket_name} contains an item with the wrong temporal phase.")
        return self


class RelationshipDependency(ContractModel):
    source_reference: CanonicalObjectReference
    relationship_type: str = Field(min_length=2, max_length=96)
    target_reference: CanonicalObjectReference
    direction: Literal["FORWARD", "REVERSE", "BIDIRECTIONAL"]
    state: str = Field(min_length=2, max_length=64)
    effective_from: str | None = Field(default=None, max_length=128)
    effective_to: str | None = Field(default=None, max_length=128)
    basis: str = Field(min_length=2, max_length=128)
    provenance: tuple[ProvenanceRecord, ...] = Field(default=(), max_length=50)


class RelationshipDependenciesData(ContractModel):
    items: tuple[RelationshipDependency, ...] = Field(default=(), max_length=2000)
    truncated: bool = False
    relationship_scan_basis: str | None = Field(default=None, max_length=256)


class IISCaseSummary(ContractModel):
    case_reference: CanonicalObjectReference
    title: str = Field(min_length=1, max_length=512)
    case_type: str = Field(min_length=2, max_length=96)
    status: str = Field(min_length=2, max_length=64)
    classification: str = Field(min_length=2, max_length=48)
    detected_at: str | None = Field(default=None, max_length=128)
    created_at: str | None = Field(default=None, max_length=128)
    updated_at: str | None = Field(default=None, max_length=128)


class IISCasesData(ContractModel):
    cases: tuple[IISCaseSummary, ...] = Field(default=(), max_length=200)
    candidate_limit: int = Field(ge=1, le=2000)
    may_have_more: bool = False


class SubjectPillarProfileV2(ContractModel):
    contract_version: Literal["TTL-SUBJECT-PILLAR-PROFILE-1.0"] = PILLAR_PROFILE_CONTRACT_VERSION
    workspace_id: int = Field(ge=1)
    subject: SubjectIdentity
    pillar: PillarDescriptor
    profile_introduction: PillarProfileSection[ProfileIntroductionData]
    supporting_evidence: PillarProfileSection[SupportingEvidenceData]
    analytics: PillarProfileSection[AnalyticsData]
    market_conditions: PillarProfileSection[MarketConditionsData]
    event_timeline: PillarProfileSection[EventTimelineData]
    relationship_dependencies: PillarProfileSection[RelationshipDependenciesData]
    iis_cases: PillarProfileSection[IISCasesData]
    generated_at: str = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def enforce_workspace_and_synthesis_boundaries(self):
        if self.subject.canonical_reference.workspace_id != self.workspace_id:
            raise ValueError("Subject canonical reference must belong to the profile workspace.")

        def check_reference(reference: CanonicalObjectReference) -> None:
            if reference.workspace_id != self.workspace_id:
                raise ValueError("Every canonical object reference must belong to the profile workspace.")

        def check_claim(reference: ClaimVersionReference) -> None:
            if reference.workspace_id != self.workspace_id:
                raise ValueError("Every claim reference must belong to the profile workspace.")

        for section in (
            self.profile_introduction,
            self.supporting_evidence,
            self.analytics,
            self.market_conditions,
            self.event_timeline,
            self.relationship_dependencies,
            self.iis_cases,
        ):
            for provenance in section.metadata.provenance:
                if provenance.workspace_id != self.workspace_id:
                    raise ValueError("Every provenance record must belong to the profile workspace.")

        intro = self.profile_introduction.data
        if intro:
            for reference in intro.claim_references:
                check_claim(reference)
            for reference in intro.event_references:
                check_reference(reference)

        evidence = self.supporting_evidence.data
        if evidence:
            for item in evidence.items:
                check_reference(item.evidence_reference)

        analytics = self.analytics.data
        if analytics:
            for metric in analytics.source_reported_metrics:
                check_reference(metric.source_reference)
            for metric in analytics.ttl_computed_metrics:
                for reference in metric.input_references:
                    check_reference(reference)

        market = self.market_conditions.data
        if market:
            for observation in market.observations:
                check_reference(observation.series_reference)

        timeline = self.event_timeline.data
        if timeline:
            for item in (
                *timeline.pre_event, *timeline.during_event,
                *timeline.post_event, *timeline.unclassified,
            ):
                if item.event_reference:
                    check_reference(item.event_reference)
                check_reference(item.source_reference)
                for reference in item.evidence_references:
                    check_reference(reference)
                for reference in item.claim_references:
                    check_claim(reference)

        dependencies = self.relationship_dependencies.data
        if dependencies:
            for item in dependencies.items:
                check_reference(item.source_reference)
                check_reference(item.target_reference)
                for provenance in item.provenance:
                    if provenance.workspace_id != self.workspace_id:
                        raise ValueError("Every relationship provenance record must belong to the profile workspace.")

        investigations = self.iis_cases.data
        if investigations:
            for case in investigations.cases:
                check_reference(case.case_reference)

        if self.pillar.pillar_number == 12:
            if evidence and evidence.mode == "CANONICAL_REFERENCES":
                raise ValueError("Pillar 12 may reference derived lower-pillar evidence but cannot own direct evidence acquisition.")
            if analytics and (
                analytics.mode != "TI_SYNTHESIS"
                or analytics.source_reported_metrics
            ):
                raise ValueError("Pillar 12 analytics must be existing Trust Intelligence synthesis, not source-reported or independently computed metrics.")
            if market and market.context_mode == "DIRECT_CLAIM_SCOPE":
                raise ValueError("Pillar 12 market context must be derived from lower pillars, not independently claimed.")
        else:
            if analytics and analytics.mode == "TI_SYNTHESIS":
                raise ValueError("Only pillar 12 may carry Trust Intelligence synthesis analytics.")

        return self


__all__ = [
    "PILLAR_PROFILE_CONTRACT_VERSION",
    "CanonicalObjectReference",
    "SubjectIdentity",
    "PillarDescriptor",
    "ClaimVersionReference",
    "ProvenanceRecord",
    "SectionAvailability",
    "SectionMetadata",
    "PillarProfileSection",
    "ProfileIntroductionData",
    "EvidenceReference",
    "SupportingEvidenceData",
    "SourceReportedMetric",
    "TTLComputedMetric",
    "AnalyticsData",
    "MarketObservation",
    "MarketConditionsData",
    "EventTimelineItem",
    "EventTimelineData",
    "RelationshipDependency",
    "RelationshipDependenciesData",
    "IISCaseSummary",
    "IISCasesData",
    "SubjectPillarProfileV2",
]
